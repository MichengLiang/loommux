"""门替人按住一台 kernel：连接开着算一处，怎样断开都松手，说得出为什么（:ref:`在场：有人一直踩，就别收`）。

在场簿自己的规矩在 ``tests/keeper/housekeeping/test_presence.py``。
"""

from functools import partial

import anyio
import pytest
from becoming import kernels_become
from hypermorph import PythonClient, Runtime
from starlette.types import Message, Receive, Scope, Send

from loommux.contract.names import PRESENCE_ID
from loommux.door.attendance import attending, until_gone
from loommux.door.mcp import sessions as mcp_sessions
from loommux.keeper.application import _is_kernel
from loommux.keeper.housekeeping.presence import Presence
from loommux.keeper.kernel_object.kernel import Kernel


async def test_a_stream_cut_while_asking_who_it_is_still_counts_right(monkeypatch: pytest.MonkeyPatch) -> None:
    # 认人的那几毫秒里对面断开：这条流没有算开，收尾也不减；不然这个会话从此少算一条，再开流也不按住。
    asked = anyio.Event()
    counts: list[int] = []

    async def never_told(_client: object, _server: object) -> int | None:
        asked.set()
        await anyio.sleep_forever()
        return None

    async def told(_client: object, _server: object) -> int | None:
        return 900

    async def stream(_scope: Scope, _receive: Receive, send: Send) -> None:
        await send({"type": "http.response.start", "status": 200, "headers": [(b"content-type", b"text/event-stream")]})
        counts.append(book.session("k").streams)

    async def receive() -> Message:
        return {"type": "http.disconnect"}

    async def send(_message: Message) -> None: ...

    book = mcp_sessions.Sessions()
    door = mcp_sessions.ObserveSessions(stream, book)
    opening: Scope = {"type": "http", "method": "GET", "headers": [(b"mcp-session-id", b"k")]}
    monkeypatch.setattr(mcp_sessions, "host_at", never_told)
    async with anyio.create_task_group() as tasks:
        tasks.start_soon(door, opening, receive, send)
        with anyio.fail_after(5):
            await asked.wait()
        tasks.cancel_scope.cancel()
    monkeypatch.setattr(mcp_sessions, "host_at", told)
    await door(opening, receive, send)
    assert counts == [1] and book.session("k").streams == 0


async def test_attending_lets_go_however_the_stretch_ends_and_until_gone_says_why() -> None:
    # 按住的人各有各的传输：attend 的连接断开、MCP 门的流合上或换默认都是取消；“走了”在每一种结束里都投
    # （loommux/door/attendance.py）。
    async with Runtime() as runtime, runtime.object_group() as objects, PythonClient.local(runtime) as client:
        presence = objects.open(PRESENCE_ID, Presence(is_kernel=partial(_is_kernel, objects)))
        runtime.attach(runtime.directory(), into=presence._directory)
        book = await client.get(PRESENCE_ID)
        objects.open("7", Kernel(identity="7", cwd="/work", description="测试"))

        async with attending(runtime, "7"):
            await kernels_become(book, lambda kernels: kernels.get("7", {}).get("attendees") == 1)
        await kernels_become(book, lambda kernels: kernels["7"]["attendees"] == 0)

        with anyio.CancelScope() as scope:
            async with attending(runtime, "7"):
                await kernels_become(book, lambda kernels: kernels["7"]["attendees"] == 1)
                scope.cancel()
                await anyio.sleep_forever()
        await kernels_become(book, lambda kernels: kernels["7"]["attendees"] == 0)

        async with anyio.create_task_group() as tasks:
            reasons: list[str] = []

            async def hold() -> None:
                async with attending(runtime, "7"):
                    reasons.append(await until_gone(runtime, "7"))

            tasks.start_soon(hold)
            await kernels_become(book, lambda kernels: kernels["7"]["attendees"] == 1)
            await objects.close("7")
        assert reasons == ["kernel 7 不在了，按住随之结束"]
        await kernels_become(book, lambda kernels: "7" not in kernels)
