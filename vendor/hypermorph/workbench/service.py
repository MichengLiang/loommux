"""工作台的网络资源：监听器、真实地址、启动结果和局部关闭。

服务借用宿主 Runtime。局部服务结束只释放网络；整体宿主关闭先结束 Runtime
的观察，再排空服务。两者通过 RuntimeServer 的 external ownership 区分。
HTTP 依赖只在 Workbench.serve() 进入这里时加载。

服务同源给出检查器页面（``create_app(runtime, inspector=True)``，页面工程在 ``inspector/``）：
HTTP 适配器不放开跨源请求，页面只能由提供对象协议的同一个服务器交出。
应用托在工作台里、自己装配了页面与路由时，开门交入它的装配（``serve(app=…)``），与独立进程里交给 RuntimeServer
的是同一个应用。
"""

from __future__ import annotations

import logging
import socket
from collections.abc import Callable
from dataclasses import dataclass

import anyio
from starlette.types import ASGIApp

from hypermorph.failures import Failure
from hypermorph.http.application import create_app
from hypermorph.http.server import RuntimeServer
from hypermorph.runtime import Runtime

from .bridge import Bridge

logger = logging.getLogger(__name__)


@dataclass
class WorkbenchService:
    """宿主服务句柄；操作通过 Bridge 回到网络任务所属的运行环境。"""

    address: str
    _server: RuntimeServer
    _done: anyio.Event
    _bridge: Bridge | None = None
    _failure: Failure | None = None
    # 调用方经 shutdown() 领取过结果：宿主关闭只接手没人领取的失败，不再交付一次。
    _claimed: bool = False

    @classmethod
    async def start(cls, runtime: Runtime, tasks: anyio.abc.TaskGroup, *, port: int, app: Callable[[Runtime], ASGIApp] | None = None) -> WorkbenchService:
        listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            listener.bind(("127.0.0.1", port))
            listener.listen()
            listener.setblocking(False)
            actual_port = listener.getsockname()[1]
            asgi = create_app(runtime, inspector=True) if app is None else app(runtime)
            server = RuntimeServer(asgi, runtime, port=actual_port, runtime_owner="external")
            # 工作台里 Anycorn 的启动行"Running on … (CTRL + C to quit)"是错话：Ctrl+C 中断的是单元格，服务归宿主，
            # 地址已由 serve() 交给调用方。交给 Logger 实例时 Anycorn 原样使用它，不像 "-" 那样替换全局
            # anycorn.error 的 handler；没人配置 logging 时只有 WARNING 以上落到 stderr，网络真出的错仍看得见。
            server.config.errorlog = logger
            service = cls(server.address, server, anyio.Event())

            async def run(*, task_status: anyio.abc.TaskStatus[None] = anyio.TASK_STATUS_IGNORED) -> None:
                try:
                    await server.serve([listener], task_status=task_status)
                except BaseException as error:
                    service._failure = Failure.of(error)
                finally:
                    service._done.set()

            try:
                await tasks.start(run, name="hypermorph-workbench-server")
            except RuntimeError:
                # serve 在就绪之前结束：run 已经接住它的原因，AnyIO 只报“任务没有报告就绪就结束”。交出那份原因。
                if service._failure is not None:
                    service._failure.deliver()
                raise
            return service
        except BaseException:
            listener.close()
            raise

    async def _stop(self) -> None:
        await self._server.shutdown()
        await self._done.wait()

    async def _shutdown(self) -> None:
        await self._stop()
        if self._failure is not None:
            self._failure.deliver()

    async def _close_with_host(self) -> None:
        """宿主关闭时收束服务；只交付没人经 shutdown() 领取过的失败。"""

        await self._stop()
        if self._failure is not None and not self._claimed:
            self._failure.deliver()

    async def shutdown(self) -> None:
        """局部停止网络，不关闭宿主 Runtime。"""

        assert self._bridge is not None
        try:
            if not self._bridge.closed:
                await self._bridge.call(self._shutdown)
            elif self._failure is not None:
                self._failure.deliver()
        finally:
            self._claimed = True

    async def aclose(self) -> None:
        """局部服务关闭，与 shutdown 使用相同公开结果。"""

        await self.shutdown()
