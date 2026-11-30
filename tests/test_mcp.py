"""MCP 门（docs/explanation/design.rst 的“MCP 那扇门”）：会话记得默认，流开着就替会话按住默认的那一台。

起真实的守护者、kernel 与 HTTP 服务器，用 FastMCP 的客户端连 ``/mcp/``：它与 Claude Code 一样在初始化以后开一条 ``GET`` 流。
"""

import re
import socket
from collections.abc import AsyncIterator, Callable
from contextlib import AsyncExitStack, asynccontextmanager
from pathlib import Path
from typing import Any

import anyio
import pytest
from fastmcp import Client
from fastmcp.client.transports import StreamableHttpTransport
from hypermorph import ObjectHandle, PythonClient, Runtime
from hypermorph.http.server import RuntimeServer

import kernel_wait
from kernel_wait.names import DAEMON_ID, PRESENCE_ID

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


def nobody_stops() -> None:
    pass


@asynccontextmanager
async def _door(tmp_path: Path) -> AsyncIterator[tuple[str, PythonClient]]:
    """守护者与挂着 MCP 门的服务器；交回 MCP 的地址与一个本地客户端。"""

    door = kernel_wait.McpDoor()
    async with (
        Runtime() as runtime,
        kernel_wait.daemon(runtime, nobody_stops, mcp=door),
        PythonClient.local(runtime) as client,
    ):
        listener = socket.create_server(("127.0.0.1", 0))
        listener.setblocking(False)
        port = listener.getsockname()[1]
        app = kernel_wait.create_app(runtime, browser=tmp_path / "unbuilt", mcp=door)
        server = RuntimeServer(app, runtime, port=port, runtime_owner="external")
        async with anyio.create_task_group() as tasks:
            await tasks.start(server.serve, [listener])
            yield f"http://127.0.0.1:{port}/mcp/", client
            await server.shutdown()


def _session(url: str) -> Client[StreamableHttpTransport]:
    return Client(StreamableHttpTransport(url), timeout=60)


async def _call(session: Client[StreamableHttpTransport], tool: str, **arguments: Any) -> tuple[bool, str]:
    """调一个工具，交回有没有被拒与那段文字。"""

    result = await session.call_tool(tool, arguments, raise_on_error=False)
    return result.is_error, "".join(getattr(part, "text", "") for part in result.content)


async def _attendees(client: PythonClient, predicate: Callable[[dict[str, Any]], bool]) -> dict[str, Any]:
    """等到在场簿的 kernels 合 predicate，交回它。"""

    book: ObjectHandle[Any] = await client.get(PRESENCE_ID)
    with anyio.fail_after(10):
        async with book.observe() as states:
            async for state in states:
                kernels = dict(state["kernels"])
                if predicate(kernels):
                    return kernels
    raise AssertionError("在场簿结束了")


def _held(kernels: dict[str, Any], name: str) -> int:
    return kernels.get(name, {}).get("attendees", 0)


async def test_use_then_cell_look_wait_go_to_the_default_and_kernel_names_another(tmp_path: Path) -> None:
    async with _door(tmp_path) as (url, client), _session(url) as session:
        tools = {tool.name: tool for tool in await session.list_tools()}
        assert set(tools) == {"use", "cell", "look", "wait", "interrupt", "restart", "recycle"}
        # 交回那一页的工具声明宿主的结果上限；cell、look 只收一段文字。
        assert tools["cell"].meta is not None and tools["cell"].meta.get("anthropic/maxResultSizeChars") == 200_000
        assert set(tools["cell"].inputSchema["properties"]) == {"source"}
        assert set(tools["wait"].inputSchema["properties"]) == {"kernel", "watches", "timeout", "silence"}

        assert await _call(session, "cell", source="1") == (True, "这个会话还没有默认，格子头也没写 --kernel：先 use")
        refused, listing = await _call(session, "use")
        assert not refused and listing.startswith("默认：还没有"), listing

        refused, said = await _call(session, "use", name="main", create=True, cwd=str(tmp_path))
        assert not refused and said.startswith(f"申请了main（idle，{tmp_path}）"), said
        refused, page = await _call(session, "cell", source="print(1)")
        assert not refused and re.fullmatch(r"In \[1\] · (\d+ ms|\d+\.\d s):", page.splitlines()[0]) and page.splitlines()[1:] == ["1"], (
            page
        )
        refused, page = await _call(session, "look", source="1 + 1")
        assert not refused and page.splitlines()[-1] == "2", page
        refused, page = await _call(session, "wait", timeout=5)
        assert not refused and page.splitlines()[1:] == ["1"], page

        # 申请一个孩子，默认随之换到孩子；往主 kernel 交一格写 --kernel，不换默认。
        refused, said = await _call(session, "use", name="kid", create=True, parent="main")
        assert not refused and said.startswith("申请了main/kid（idle"), said
        refused, page = await _call(session, "cell", source="%%kernel_wait --kernel main\nprint(In[1])")
        assert not refused and page.splitlines()[1:] == ["print(1)"], page
        refused, page = await _call(session, "cell", source="print('kid')")
        assert not refused and re.match(r"In \[1\]", page) and page.splitlines()[1:] == ["kid"], page

        refused, listing = await _call(session, "use")
        assert listing.splitlines()[0] == "默认：main/kid" and "  main  idle  " in listing and "  main/kid  idle  " in listing, listing

        assert await _call(session, "cell", source="%%kernel_wait --kernel nobody\n1") == (True, "没有叫 nobody 的 kernel")
        refused, said = await _call(session, "cell", source="%%kernel_wait --wai 5\n1")
        assert refused and "--wai" in said, said
        assert (await _call(session, "use", name="main", create=True))[0]
        assert await _call(session, "use", name="main", cwd="/") == (True, "cwd 与 parent 只在申请时说：要新申请写 create=true")
        assert await _call(session, "use", name="nobody") == (True, "没有叫 nobody 的 kernel")
        refused, said = await _call(session, "interrupt")
        assert refused and "没有正在执行的格子" in said, said

        # 默认记的是那一生：回收以后同名再开的一台不是它。
        old = await client.get("main/kid")
        assert await _call(session, "recycle") == (False, "main/kid 在回收")
        assert (await kernel_wait.wait(old, lambda _: False, timeout=30)).reason == "ended"
        await (await client.get(DAEMON_ID)).create("kid", parent="main")
        assert await _call(session, "cell", source="1") == (True, "默认的那一台（main/kid）已经不在了，先 use")
        assert not (await _call(session, "use", name="main/kid"))[0]
        refused, page = await _call(session, "cell", source="print('again')")
        assert not refused and page.splitlines()[1:] == ["again"], page


async def test_the_default_is_the_sessions_own_and_the_stream_holds_it(tmp_path: Path) -> None:
    async with _door(tmp_path) as (url, client):
        async with _session(url) as first, _session(url) as second:
            assert not (await _call(first, "use", name="a", create=True, cwd=str(tmp_path)))[0]
            assert not (await _call(first, "use", name="b", create=True, cwd=str(tmp_path)))[0]
            # 两个会话把同一台设成默认：没有什么可限制，各按各的。
            assert not (await _call(second, "use", name="b"))[0]
            await _attendees(client, lambda kernels: _held(kernels, "b") == 2 and _held(kernels, "a") == 0)
            # 换默认：松开旧的、按住新的，什么都不回收。
            assert not (await _call(first, "use", name="a"))[0]
            await _attendees(client, lambda kernels: _held(kernels, "a") == 1 and _held(kernels, "b") == 1)
            # 只看一眼别人的 kernel：写 --kernel，不设默认、不按住。
            refused, page = await _call(second, "look", source="%%kernel_wait --kernel a\n40 + 2")
            assert not refused and page.splitlines()[-1] == "42", page
            await _attendees(client, lambda kernels: _held(kernels, "a") == 1)
        # 会话断开，流随之合上，按住松开；默认的那一台照常在。
        kernels = await _attendees(client, lambda kernels: _held(kernels, "a") == 0 and _held(kernels, "b") == 0)
        assert set(kernels) >= {"a", "b"}


async def test_the_daemon_ends_sessions_and_lets_go_before_it_closes_kernels(tmp_path: Path) -> None:
    # 守护者收尾时会话还连着：会话管理先结束各条流、松开按住，再收 kernel；不挂住，也不在收掉的 kernel 上投“走了”。
    # 客户端在外层：门先关，它后结束（发 DELETE 连不上，只记一条日志）。
    async with AsyncExitStack() as outside:
        with anyio.fail_after(30):
            async with _door(tmp_path) as (url, client):
                session = await outside.enter_async_context(_session(url))
                assert not (await _call(session, "use", name="a", create=True, cwd=str(tmp_path)))[0]
                await _attendees(client, lambda kernels: _held(kernels, "a") == 1)
