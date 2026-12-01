"""MCP 门：宿主只会说 MCP 的 Agent 管自己手上的 kernel，会话记得默认（``docs/explanation/design.rst`` 的“MCP 那扇门”）。

与命令行同一个思路：每样操作一个工具，``cell``、``look``、``wait`` 调门上路由调的同一组函数，交回同一页。不同只有两样：只投
Agent 手上要用的几样；会话记得默认，此后每次调用省掉它。

门在两处接进宿主，与 Hypermorph 的 ``McpProjection`` 同一个挂法：:meth:`McpDoor.app` 由 ``create_app`` 挂在 ``/mcp``；
:meth:`McpDoor.serving` 由守护者进入，会话管理随它开合。会话管理放在 ASGI 的 lifespan 里时，它的退出排在网络排空之后，开着的
``GET`` 流会让排空一直等下去（Hypermorph 的 ``http/server.py``）；由守护者进入，它在收 kernel 之前结束各个会话，松开它们的按住。

MCP 的包只在 ``door/mcp`` 里导入：命令行的入口与 kernel 的开机都不加载它们（``pyproject.toml`` 的 import-linter 合同守着）。
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import anyio
from hypermorph import Runtime
from starlette.middleware import Middleware
from starlette.responses import PlainTextResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from kernel_wait.door.mcp.sessions import ObserveSessions, Sessions
from kernel_wait.door.mcp.tools import server

__all__ = ["McpDoor"]


class McpDoor:
    """MCP 门：会话的默认、看会话的 ``GET`` 流按住默认的那一台，与几样工具。

    宿主造一个，同一个对象交给两边：``create_app(runtime, mcp=door)`` 把 :meth:`app` 挂在 ``/mcp``，
    ``daemon(…, mcp=door)`` 进入 :meth:`serving`。
    """

    def __init__(self) -> None:
        self._serving: ASGIApp | None = None
        self._sessions = Sessions()

    async def app(self, scope: Scope, receive: Receive, send: Send) -> None:
        """挂在门上的 ASGI 应用；:meth:`serving` 进入期间回答，之外 HTTP 请求得到 503。

        挂载不转发 lifespan，直接当根应用运行时 lifespan 在这里直接完成：会话管理由 :meth:`serving` 持有。
        """

        if scope["type"] == "lifespan":
            await receive()
            await send({"type": "lifespan.startup.complete"})
            await receive()
            await send({"type": "lifespan.shutdown.complete"})
            return
        serving = self._serving
        if serving is None:
            if scope["type"] == "http":
                await PlainTextResponse("kernel-wait 的 MCP 门还没开", status_code=503)(scope, receive, send)
            return
        await serving(scope, receive, send)

    @asynccontextmanager
    async def serving(self, runtime: Runtime) -> AsyncIterator[None]:
        """开始回答 MCP 请求；退出时先结束各个会话与它们的长流，再松开全部按住。

        守护者在打开它的对象之后、收 kernel 之前进入与退出。每次进入是一份新的 MCP 服务：此前的会话都不再认得。
        """

        if self._serving is not None:
            raise RuntimeError("kernel-wait 的 MCP 门已经在服务")
        http = server(self._sessions, runtime).http_app(path="/", middleware=[Middleware(ObserveSessions, sessions=self._sessions)])
        async with anyio.create_task_group() as tasks:
            self._sessions.runtime, self._sessions.tasks = runtime, tasks
            tasks.start_soon(self._sessions.forget_idle, name="kernel-wait MCP sessions")
            try:
                async with http.lifespan(http):
                    self._serving = http
                    try:
                        yield
                    finally:
                        self._serving = None
            finally:
                # 会话管理已经结束了每条流；还在按的（守护者收尾时）在这里一起松开，“走了”都在收 kernel 之前投出。
                tasks.cancel_scope.cancel()
                self._sessions.clear()
