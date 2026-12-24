"""读的人走了，替他等的那次等待随之取消：HTTP 的路由与 MCP 的工具用的是同一处。

人走了，这一页就没有人收。还等下去，跑完的那一格算看过、来信算读过，他回来什么都看不到（:ref:`有话到了：第三个先回来的条件`）。
怎样知道他走了，两扇门各看各的连接：路由看自己的请求，MCP 的工具在会话自己的任务里跑，由 ASGI 那一层告诉它
（:class:`loommux.door.mcp.sessions.ObserveSessions`）。
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable

import anyio
from starlette.types import Receive

from loommux.observer.page import Wakeup


async def disconnected(receive: Receive) -> None:
    """等到这条连接断开。请求体已经读完，此后 ASGI 的 receive 只在断开时交回 ``http.disconnect``。"""

    while (await receive())["type"] != "http.disconnect":
        pass


async def unless_gone(gone: Callable[[], Awaitable[object]], wait: Callable[[], Awaitable[Wakeup]]) -> Wakeup | None:
    """运行 ``wait``；``gone`` 先等到时取消它，交回 None。

    服务器不会因为断开就取消正在做的事，所以让等待与它赛跑。格子已经交出去，取消的只是这次等待。
    """

    woke: Wakeup | None = None
    failure: Exception | None = None
    async with anyio.create_task_group() as tasks:

        async def leave() -> None:
            await gone()
            tasks.cancel_scope.cancel()

        tasks.start_soon(leave)
        try:
            woke = await wait()
        except Exception as error:  # noqa: BLE001 - 交回任务组外面再抛：任务组会把它包进 ExceptionGroup
            failure = error
        finally:
            tasks.cancel_scope.cancel()
    if failure is not None:
        raise failure
    return woke
