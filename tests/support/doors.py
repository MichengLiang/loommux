"""把一个 ASGI 应用挂在本机端口上。

入口自己绑好端口、开始听，再把监听套接字交给 ``RuntimeServer``（docs/explanation/design.rst 的“守护进程的地址”）。
"""

import socket
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import anyio
from hypermorph import Runtime
from hypermorph.http.server import RuntimeServer


@asynccontextmanager
async def serving(runtime: Runtime, app: Any) -> AsyncIterator[str]:
    """挂上 ``app``，交回 ``http://127.0.0.1:<端口>``；离开时关掉服务器。"""

    listener = socket.create_server(("127.0.0.1", 0))
    listener.setblocking(False)
    port = listener.getsockname()[1]
    server = RuntimeServer(app, runtime, port=port, runtime_owner="external")
    async with anyio.create_task_group() as tasks:
        await tasks.start(server.serve, [listener])
        yield f"http://127.0.0.1:{port}"
        await server.shutdown()
