"""MCP 门（:ref:`MCP 那扇门：管自己的 kernel，会话记得默认`）：会话记得默认，流开着就替会话按住默认的那一台。

起真实的守护者、kernel 与 HTTP 服务器，用 FastMCP 的客户端连 ``/mcp/``：它与 Claude Code 一样在初始化以后开一条 ``GET`` 流。

证明的规格：:ref:`MCP 门 <loommux 规格::MCP 门>`。
"""

import inspect
import os
import platform
import re
import sys
from collections.abc import AsyncIterator, Callable
from contextlib import AsyncExitStack, asynccontextmanager
from pathlib import Path
from typing import Any, cast

import anyio
import doors
import IPython
import pytest
from fastmcp import Client
from fastmcp.client.transports import StreamableHttpTransport
from hypermorph import ObjectHandle, PythonClient, Runtime
from keepers import nobody_stops

import loommux
from loommux.contract.names import DAEMON_ID, PRESENCE_ID
from loommux.door.mcp import tools as mcp_tools
from loommux.door.mcp.sessions import Sessions
from loommux.keeper.kernel import Kernel
from loommux.keeper.presence import Arrived, Left, Presence
from loommux.observer import waiting


@asynccontextmanager
async def _door(daemon: Any, tmp_path: Path) -> AsyncIterator[tuple[str, PythonClient]]:
    """守护者与挂着 MCP 门的服务器；交回 MCP 的地址与一个本地客户端。"""

    door = loommux.McpDoor()
    async with daemon(mcp=door) as hosted:
        app = loommux.create_app(hosted.runtime, browser=tmp_path / "unbuilt", mcp=door)
        async with doors.serving(hosted.runtime, app) as url:
            yield f"{url}/mcp/", hosted.client


def _session(url: str) -> Client[StreamableHttpTransport]:
    return Client(StreamableHttpTransport(url), timeout=60)


async def _call(session: Client[StreamableHttpTransport], tool: str, **arguments: Any) -> tuple[bool, str]:
    """调一个工具，交回有没有被拒与那段文字。"""

    result = await session.call_tool(tool, arguments, raise_on_error=False)
    return result.is_error, "".join(getattr(part, "text", "") for part in result.content)


async def _issued(session: Client[StreamableHttpTransport], **arguments: Any) -> str | None:
    """调 ``use``，交回结果 ``_meta`` 里给程序的号；没有时为 None。"""

    result = await session.call_tool("use", arguments)
    assert result.structured_content is None
    return (result.meta or {}).get(mcp_tools.KERNEL_META)


async def _blocks(session: Client[StreamableHttpTransport], tool: str, **arguments: Any) -> list[Any]:
    """调一个交回那一页的工具，交回它的内容块。"""

    result = await session.call_tool(tool, arguments)
    return list(result.content)


# 先打印、再 display 一张 PNG、再打印：图在两段字中间。
_PICTURE = (
    "import base64, io\nfrom PIL import Image\nfrom IPython.display import display\n"
    "b = io.BytesIO(); Image.new('RGB', (4, 4), 'red').save(b, 'PNG')\npng = base64.b64encode(b.getvalue()).decode()\n"
    "print('before')\ndisplay({'image/png': png, 'text/plain': '<red>'}, raw=True)\nprint('after')"
)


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


async def test_the_words_are_the_shared_text_then_the_doors_own() -> None:
    # 说明一份正文（:ref:`说明：一份正文，各扇门各自读`）：instructions 是包的 docstring，工具描述是同名函数或 Kernel
    # 同名命令的 docstring，MCP 门自己的那几句接在后面。工具表在进程里建，不起服务、不连 kernel。
    async with Client(mcp_tools.server(Sessions(), cast("Runtime", None))) as session:
        instructions = session.initialize_result.instructions if session.initialize_result else None
        described = {tool.name: tool.description or "" for tool in await session.list_tools()}
    assert instructions is not None and instructions.startswith(f"{inspect.getdoc(loommux)}\n\n**经 MCP。**")
    bodies: dict[str, object] = {
        "cell": waiting.cell,
        "look": waiting.look,
        "wait": waiting.wait,
        "interrupt": Kernel.interrupt,
        "restart": Kernel.restart,
        "recycle": Kernel.recycle,
    }
    for name, body in bodies.items():
        assert described[name].startswith(f"{inspect.getdoc(body)}\n\n**经 MCP。**"), name


async def test_use_then_cell_look_wait_go_to_the_default_and_the_header_points_at_another(tmp_path: Path, daemon) -> None:
    async with _door(daemon, tmp_path) as (url, client), _session(url) as session:
        tools = {tool.name: tool for tool in await session.list_tools()}
        assert set(tools) == {"use", "cell", "look", "wait", "interrupt", "restart", "recycle"}
        # 交回那一页的工具声明宿主的结果上限；cell、look 只收一段文字。
        assert tools["cell"].meta is not None and tools["cell"].meta.get("anthropic/maxResultSizeChars") == 200_000
        assert set(tools["cell"].inputSchema["properties"]) == {"source"}
        # use 交回一段话，号另在 _meta：没有 outputSchema，也就没有 structuredContent。
        assert tools["use"].outputSchema is None
        assert set(tools["wait"].inputSchema["properties"]) == {"kernel", "watches", "timeout", "silence"}

        assert await _call(session, "cell", source="1") == (True, "这个会话还没有默认，格子头也没写 --kernel：先 use")
        # 什么都不写只说这个会话自己；还没有默认时说申请的写法。只写了 cwd 是一次没写全的申请，拒收（:ref:`MCP 那扇门：管自己的 kernel，会话记得默认`）。
        apply = 'use(create=true, description="这台 kernel 在做什么，一行")'
        unfinished = f"cwd 与 parent 只在申请时说：申请写 {apply}，再加上它们"
        assert await _call(session, "use") == (False, f"还没有默认：申请一台，{apply}；要开在你的项目里，写上 cwd。")
        assert await _call(session, "use", cwd=str(tmp_path)) == (True, unfinished)
        # 只写描述：可能是漏了 create 的申请，也可能是想改一台的描述，不替它猜，说出两种写法。
        describe = 'use(kernel="7", description="它此后在做什么，一行")（它同时设为这个会话的默认）'
        assert await _call(session, "use", description="main") == (True, f"只写了描述：申请一台新的写 {apply}；改一台的描述写 {describe}")
        # 还没有默认时说的话里没有号，_meta 里也没有。
        assert await _issued(session) is None
        assert await _call(session, "use", create=True, cwd=str(tmp_path)) == (True, f"申请要写这台 kernel 在做什么：{apply}")

        refused, said = await _call(session, "use", create=True, description="main", cwd=str(tmp_path))
        # 换到一台 kernel，说一遍开场白：版本、解释器（守护者的）、此刻的工作目录（:ref:`MCP 那扇门：管自己的 kernel，会话记得默认`）。
        opening = [f"Python {platform.python_version()} · IPython {IPython.__version__}", f"解释器    {sys.executable}"]
        assert not refused and said.splitlines() == [
            "申请了 1：main（idle）。这个会话的 cell、look、wait 不写 --kernel 时交给它。",
            "",
            *opening,
            f"工作目录  {tmp_path}",
        ], said
        refused, page = await _call(session, "cell", source="print(1)")
        assert not refused and re.fullmatch(r"In \[1\] · (\d+ ms|\d+\.\d s):", page.splitlines()[0]) and page.splitlines()[1:] == ["1"], (
            page
        )
        refused, page = await _call(session, "look", source="1 + 1")
        assert not refused and page.splitlines()[-1] == "2", page
        refused, page = await _call(session, "wait", timeout=5)
        assert not refused and page.splitlines()[1:] == ["1"], page

        # 没有图的那一页只有一个文字块；图在字中间时照块交出：字、图（base64 原样）、字（:ref:`取：各扇门各取所需`）。
        assert [block.type for block in await _blocks(session, "cell", source="print(2)")] == ["text"]
        text, picture, after = await _blocks(session, "cell", source=_PICTURE)
        assert text.type == "text" and text.text.splitlines()[1:] == ["before"], text
        assert picture.type == "image" and picture.mimeType == "image/png" and picture.data.startswith("iVBOR"), picture
        assert after.type == "text" and after.text == "after", after
        # 超了上界：整格换成提示语，图也在被换掉的那一格里，只剩一个文字块。
        (notice,) = await _blocks(session, "cell", source=_PICTURE + "\nprint('row\\n' * 9000)")
        assert notice.type == "text" and "1 张图" in notice.text, notice
        # 看一眼把旧格子里的那张图作为最后一个表达式，它作为图片块再交回一次。
        number = int(re.match(r"In \[(\d+)\]", text.text)[1])  # pyright: ignore[reportOptionalSubscript]
        blocks = await _blocks(session, "look", source=f"Outputs.raw({number})[1]")
        assert [block.type for block in blocks] == ["text", "image"] and blocks[1].data == picture.data, blocks

        # 接上一台 %cd 过的：开场白说此刻在哪，以及重启回到哪里。没能启动的一台没有版本那一行。
        assert not (await _call(session, "cell", source="%cd /"))[0]
        refused, said = await _call(session, "use", kernel="1")
        assert not refused and said.splitlines()[2:] == [*opening, f"工作目录  /（开在 {tmp_path}，重启回到那里）"], said
        assert await _call(session, "use", create=True, description="broken", cwd=str(tmp_path / "nowhere")) == (
            True,
            f"工作目录 {tmp_path / 'nowhere'} 不存在",
        )
        locked = tmp_path / "locked"
        locked.mkdir(mode=0o000)
        refused, said = await _call(session, "use", create=True, description="broken", cwd=str(locked))
        assert (
            not refused
            and said.startswith("申请了 2：broken（failed")
            and said.splitlines()[-2:]
            == [
                opening[1],
                f"工作目录  {locked}",
            ]
        ), said
        assert not any(line.startswith("Python ") for line in said.splitlines()), said
        assert not (await _call(session, "use", kernel="1"))[0]
        # 号另放在 _meta 里给程序：申请交回发出的号，接上与问默认交回那一台的号，人话一字不变（:ref:`MCP 那扇门：管自己的 kernel，会话记得默认`）。
        assert await _issued(session, kernel="1") == "1"
        assert await _issued(session) == "1"

        # 接上时写了描述就改它：描述在 use 里读作“这一台此后的描述”（:ref:`MCP 那扇门：管自己的 kernel，会话记得默认`）。
        refused, said = await _call(session, "use", kernel="1", description="改查日志")
        assert not refused and said.startswith("设为默认 1：改查日志（idle）"), said
        # 描述不合被拒：什么都不改，默认也不换。
        refused, said = await _call(session, "use", kernel="2", description="两行\n描述")
        assert refused, said
        assert (await mcp_tools._state(await client.get("2")))["description"] == "broken"
        refused, said = await _call(session, "use")
        assert not refused and said.startswith("默认 1：改查日志（idle）"), said

        # 申请一个孩子，默认随之换到孩子；往主 kernel 交一格写 --kernel，不换默认。
        assert await _issued(session, create=True, description="kid", parent="1") == "1/1"
        refused, said = await _call(session, "use")
        assert not refused and said.startswith("默认 1/1：kid（idle"), said
        refused, page = await _call(session, "cell", source="%%loommux --kernel 1\nprint(In[1])")
        assert not refused and page.splitlines()[1:] == ["print(1)"], page
        refused, page = await _call(session, "cell", source="print('kid')")
        assert not refused and re.match(r"In \[1\]", page) and page.splitlines()[1:] == ["kid"], page

        # 问一句此刻的默认：与换到它时同一段，守护者别的 kernel 不在里面。
        refused, said = await _call(session, "use")
        assert not refused and said.splitlines()[:-1] == [
            "默认 1/1：kid（idle）。这个会话的 cell、look、wait 不写 --kernel 时交给它。",
            "",
            *opening,
        ], said
        assert said.splitlines()[-1].startswith("工作目录  "), said

        # 写的不是号，在格子头上就拒，说出号怎样写；写的是号而没有那一台，才去目录里找。
        refused, said = await _call(session, "cell", source="%%loommux --kernel nobody\n1")
        assert refused and "'nobody' 不是 kernel 的号：kernel 用号寻址，写 7，组里的写 7/2" in said, said
        assert await _call(session, "cell", source="%%loommux --kernel 9\n1") == (True, "没有号为 9 的 kernel")
        refused, said = await _call(session, "cell", source="%%loommux --wai 5\n1")
        assert refused and "--wai" in said, said
        # 号由守护者发：申请时写了号，拒收。
        assert await _call(session, "use", kernel="1", create=True, description="again") == (
            True,
            f"申请时不写 kernel：号由守护者发，交回的第一句就是它。申请写 {apply}",
        )
        assert await _call(session, "use", kernel="1", cwd="/") == (True, unfinished)
        assert await _call(session, "use", kernel="nobody") == (True, "'nobody' 不是 kernel 的号：kernel 用号寻址，写 7，组里的写 7/2")
        assert await _call(session, "use", kernel="9") == (True, "没有号为 9 的 kernel")
        refused, said = await _call(session, "interrupt")
        assert refused and "没有正在执行的格子" in said, said

        # 默认记的是号：回收以后再申请的孩子是 1/2，默认不会落到它上面。
        old = await client.get("1/1")
        assert await _call(session, "recycle") == (False, "1/1 在回收")
        assert (await loommux.wait(old, lambda _: False, timeout=30)).reason == "ended"
        assert await (await client.get(DAEMON_ID)).create("kid", parent="1") == "1/2"
        assert await _call(session, "cell", source="1") == (True, "默认的那一台（1/1）已经不在了，先 use")
        assert await _call(session, "use") == (False, "默认的那一台（1/1）已经不在了，先 use")
        assert not (await _call(session, "use", kernel="1/2"))[0]
        refused, page = await _call(session, "cell", source="print('again')")
        assert not refused and page.splitlines()[1:] == ["again"], page


async def test_what_belongs_in_the_header_is_refused_with_the_line_to_write(tmp_path: Path, daemon) -> None:
    """loommux#036：格子头的说法写成了工具的参数，拒收的话说出该写的那一行；照着写，重交就成。"""

    write = "只收 source：这几样写进第一行的格子头，已经有格子头就并进去："
    async with _door(daemon, tmp_path) as (url, _), _session(url) as session:
        assert not (await _call(session, "use", create=True, description="main", cwd=str(tmp_path)))[0]
        refused, said = await _call(session, "cell", source="print('row ' * 9000)", full_output=True, timeout=30, silence=30)
        assert refused and said == f"cell {write}%%loommux --full-output --wait 30 --silence 30", said
        refused, page = await _call(session, "cell", source=f"{said.removeprefix(f'cell {write}')}\nprint('row ' * 9000)")
        # 被拒的那一次什么都没交：这是第一格；整段交回，没有换成提示语。
        assert not refused and page.startswith("In [1]") and page.count("row ") == 9000, page[:200]

        assert await _call(session, "look", source="1", kernel="1", wait=3) == (True, f"look {write}%%loommux --kernel 1 --wait 3")
        assert await _call(session, "cell", source="1", full_output=False) == (True, "cell 只收 source：这几样说的就是默认，去掉就好")
        refused, said = await _call(session, "look", source="1", watches=["test"])
        assert refused and said.startswith("一眼不认 --watch"), said
        # 混着一个不认识的参数：先说格子头的；只有不认识的，照旧由 schema 拒。
        assert await _call(session, "cell", source="1", odd=1, timeout=5) == (True, f"cell {write}%%loommux --wait 5")
        refused, said = await _call(session, "cell", source="1", odd=1)
        assert refused and "odd" in said and "格子头" not in said, said
        # wait 本来就收这几样。
        assert not (await _call(session, "wait", timeout=5, silence=5))[0]


async def test_the_default_is_the_sessions_own_and_the_stream_holds_it(tmp_path: Path, daemon) -> None:
    async with _door(daemon, tmp_path) as (url, client):
        async with _session(url) as first, _session(url) as second:
            assert not (await _call(first, "use", create=True, description="a", cwd=str(tmp_path)))[0]
            assert not (await _call(first, "use", create=True, description="b", cwd=str(tmp_path)))[0]
            # 两个会话把同一台设成默认：没有什么可限制，各按各的。
            assert not (await _call(second, "use", kernel="2"))[0]
            both = await _attendees(client, lambda kernels: _held(kernels, "2") == 2 and _held(kernels, "1") == 0)
            # 两个会话在同一个进程里（就是跑测试的这个），宿主只记一次。
            assert both["2"]["hosts"] == [os.getpid()] and both["1"]["hosts"] == []
            # 换默认：松开旧的、按住新的，什么都不回收。
            assert not (await _call(first, "use", kernel="1"))[0]
            await _attendees(client, lambda kernels: _held(kernels, "1") == 1 and _held(kernels, "2") == 1)
            # 只看一眼别人的 kernel：写 --kernel，不设默认、不按住。
            refused, page = await _call(second, "look", source="%%loommux --kernel 1\n40 + 2")
            assert not refused and page.splitlines()[-1] == "42", page
            await _attendees(client, lambda kernels: _held(kernels, "1") == 1)
        # 会话断开，流随之合上，按住松开；默认的那一台照常在。
        kernels = await _attendees(client, lambda kernels: _held(kernels, "1") == 0 and _held(kernels, "2") == 0)
        assert set(kernels) >= {"1", "2"} and kernels["1"]["hosts"] == kernels["2"]["hosts"] == []


async def test_a_recycled_default_is_not_held_again_and_a_gone_default_holds_nothing(tmp_path: Path, daemon) -> None:
    door = loommux.McpDoor()
    async with daemon(mcp=door) as hosted:
        app = loommux.create_app(hosted.runtime, browser=tmp_path / "unbuilt", mcp=door)
        async with doors.serving(hosted.runtime, app) as url, _session(f"{url}/mcp/") as session:
            assert not (await _call(session, "use", create=True, description="a", cwd=str(tmp_path)))[0]
            await _attendees(hosted.client, lambda kernels: _held(kernels, "1") == 1)
            old = await hosted.client.get("1")
            await old.recycle()
            assert (await loommux.wait(old, lambda _: False, timeout=30)).reason == "ended"
            # 再申请的是 2。会话的流还开着、默认记的是 1：按住随回收结束，不落到 2 上。
            assert (await hosted.kernel("a")).descriptor.object_id == "2"
            await anyio.wait_all_tasks_blocked()
            assert not (await hosted.runtime.snapshot(PRESENCE_ID)).state["kernels"]

            # 流重开（SDK 断线重连）时门照此刻摆正按住：默认的那一台已经不在，不按；在的才按。
            sessions = Sessions()
            sessions.runtime = hosted.runtime
            async with anyio.create_task_group() as tasks:
                sessions.tasks = tasks
                for key, default in (("gone", "1"), ("current", "2")):
                    entry = sessions.session(key)
                    entry.default, entry.streams = default, 1
                    sessions.settle(entry)
                await anyio.wait_all_tasks_blocked()
                kernels = (await hosted.runtime.snapshot(PRESENCE_ID)).state["kernels"]
                assert set(kernels) == {"2"} and _held(kernels, "2") == 1
                tasks.cancel_scope.cancel()


@pytest.mark.integration
async def test_leaving_the_daemon_lets_go_of_holds_while_the_kernels_are_still_open(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """守护者收尾时 MCP 门先结束会话、松开按住，再收 kernel：在场簿收到“走了”的那一刻，那一台还开着、不在回收。

    服务器在守护者外面，与 ``loommux serve`` 一样：应用先退出，网络后排空，守护者收尾时会话的流还开着。在场簿处理“走了”
    的那一刻，用它自己同步问的 ``_is_kernel`` 读那一台，次序就不取决于观察者赶不赶得上看到中间那一版。
    """

    at_left: list[bool] = []
    receive = Presence._receive

    def receiving(self: Presence, message: Arrived | Left, sender: str | None) -> None:
        if isinstance(message, Left):
            at_left.append(self._is_kernel(message.kernel))
        receive(self, message, sender)

    monkeypatch.setattr(Presence, "_receive", receiving)
    async with Runtime() as runtime, PythonClient.local(runtime) as client:
        door = loommux.McpDoor()
        app = loommux.create_app(runtime, browser=tmp_path / "unbuilt", mcp=door)
        with anyio.fail_after(60):
            # 客户端在守护者外层：门先关，它后结束（发 DELETE 得到 503，只记一条日志）。
            async with doors.serving(runtime, app) as url, AsyncExitStack() as outside:
                async with loommux.daemon(runtime, nobody_stops, mcp=door):
                    session = await outside.enter_async_context(_session(f"{url}/mcp/"))
                    assert not (await _call(session, "use", create=True, description="a", cwd=str(tmp_path)))[0]
                    await _attendees(client, lambda kernels: _held(kernels, "1") == 1)
    assert at_left == [True]
