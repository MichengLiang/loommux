"""在测试进程里托管守护者：Runtime、守护者与本地客户端，要时连同它前面的门；以及领一台空闲的 kernel。

夹具交回异步上下文的工厂，测试体里写 ``async with``：守护者的任务组在测试体的作用域里，后台任务出错会当场取消这条测试
（:ref:`共用的夹具`）。层级声明在夹具上：守护者领 kernel 经 ``systemd-run`` 起子进程。
"""

from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager, AsyncExitStack, asynccontextmanager
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import Any

import doors
import httpx
import pytest
from becoming import becomes
from hypermorph import ObjectHandle, PythonClient, Runtime
from testguards.tiers import tier

import loommux
from loommux.keeper.daemon_object import Daemon


def nobody_stops() -> None:
    """守护者的停机回调：测试里没有人从守护者这一侧请求停下。"""


async def unasked() -> str:
    """没有托管守护者、只打开 daemon 对象的测试交给它的 ``refresh``：没有人要它换代码。"""

    raise AssertionError("没有人要换代码")


@dataclass(frozen=True)
class Hosted:
    """托管着的守护者：它的 Runtime、守护者对象与一个本地客户端；``cwd`` 是领 kernel 时默认的工作目录，``url`` 是开了的门的地址。"""

    runtime: Runtime
    keeper: Daemon
    client: PythonClient
    cwd: Path
    url: str | None = None

    async def create(self, description: str = "build", cwd: Path | str | None = None, parent: str | None = None) -> str:
        """申请一台，交回它的号；不等它启动好。"""

        return (await self.runtime.submit(self.keeper.create, description, str(cwd or self.cwd), parent)).value

    async def kernel(self, description: str = "build", cwd: Path | str | None = None, parent: str | None = None) -> ObjectHandle[Any]:
        """领一台 kernel，等它空闲，交回句柄；号在句柄上（``handle.descriptor.object_id``），新守护者领的第一台是 ``1``。"""

        handle = await self.client.get(await self.create(description, cwd, parent))
        await becomes(handle, loommux.is_idle)
        return handle

    def http(self, **options: Any) -> httpx.AsyncClient:
        """连着门的 HTTP 客户端：``async with hosted.http() as http``。回环地址直连，不读环境里的代理设置。"""

        assert self.url is not None, "没有开门：daemon(door=True)"
        return httpx.AsyncClient(base_url=self.url, trust_env=False, timeout=30, **options)

    @property
    def mcp(self) -> str:
        """MCP 门的地址（``daemon(mcp=True)``）。"""

        return f"{self.url}/mcp/"


# 下面两个夹具的样子：测试的参数写它们，``async with`` 里交回的是什么，读的人与编辑器都看得到。
type DaemonFactory = Callable[..., AbstractAsyncContextManager[Hosted]]
type KernelFactory = Callable[..., AbstractAsyncContextManager[ObjectHandle[Any]]]


@asynccontextmanager
async def hosted(cwd: Path, *, door: bool = False, mcp: bool = False, **options: Any) -> AsyncIterator[Hosted]:
    """起一个守护者；``options`` 原样交给 :func:`loommux.daemon`（开机文件、看板的间隔……）。

    ``door`` 为真时先开门（``create_app``），把门的地址交给守护者：kernel 里的 ``Kernels`` 要连回它。``mcp`` 为真时也开门，门上另挂着 MCP 门。
    守护者先退、门后关，与 ``loommux serve`` 一样。
    """

    async with Runtime() as runtime, AsyncExitStack() as stack:
        url = None
        if door or mcp:
            options["mcp"] = loommux.McpDoor() if mcp else None
            app = loommux.create_app(runtime, browser=cwd / "unbuilt", mcp=options["mcp"])
            url = options["url"] = await stack.enter_async_context(doors.serving(runtime, app))
        keeper = await stack.enter_async_context(loommux.daemon(runtime, nobody_stops, **options))
        client = await stack.enter_async_context(PythonClient.local(runtime))
        yield Hosted(runtime, keeper, client, cwd, url)


@pytest.fixture
@tier("integration")
def daemon(tmp_path: Path) -> DaemonFactory:
    """起守护者的工厂：``async with daemon(**选项) as hosted``；领的 kernel 默认在这条测试的 ``tmp_path`` 里。"""

    return partial(hosted, tmp_path)


@pytest.fixture
@tier("integration")
def idle_kernel(daemon: DaemonFactory) -> KernelFactory:
    """守护者加一台空闲的 kernel（号 ``1``，描述 ``build``）：``async with idle_kernel(**选项) as build``。"""

    @asynccontextmanager
    async def build(**options: Any) -> AsyncIterator[ObjectHandle[Any]]:
        async with daemon(**options) as hosted:
            yield await hosted.kernel()

    return build
