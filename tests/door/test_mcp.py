"""MCP 门（:ref:`MCP 那扇门：管自己的 kernel，会话记得默认`）：会话记得默认，流开着就替会话按住默认的那一台。

起真实的守护者、kernel 与 HTTP 服务器，用 FastMCP 的客户端连 ``/mcp/``：它与 Claude Code 一样在初始化以后开一条 ``GET`` 流。

证明的规格：:ref:`MCP 门 <loommux 规格::MCP 门>`。
"""

import inspect
import os
import platform
import re
import sys
from collections.abc import Callable
from contextlib import AsyncExitStack, suppress
from pathlib import Path
from typing import Any, cast

import anyio
import doors
import IPython
import pytest
from becoming import ended, kernels_become
from fastmcp import Client
from fastmcp.client.transports import StreamableHttpTransport
from gates import GateFactory
from hypermorph import PythonClient, Runtime
from keepers import DaemonFactory, nobody_stops

import loommux
from loommux.contract.names import DAEMON_ID, PRESENCE_ID
from loommux.door.mcp import tools as mcp_tools
from loommux.door.mcp.sessions import Sessions
from loommux.keeper.housekeeping.presence import Arrived, Left, Presence
from loommux.keeper.kernel_object.kernel import Kernel
from loommux.observer import waiting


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

    return await kernels_become(await client.get(PRESENCE_ID), predicate)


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


async def test_use_then_cell_look_wait_go_to_the_default_and_the_header_points_at_another(tmp_path: Path, daemon: DaemonFactory) -> None:
    async with daemon(mcp=True) as hosted, _session(hosted.mcp) as session:
        client = hosted.client
        tools = {tool.name: tool for tool in await session.list_tools()}
        assert set(tools) == {"use", "cell", "look", "wait", "interrupt", "restart", "recycle"}
        # 交回那一页的工具声明宿主的结果上限；源码一个参数，说给工具的话各一个。
        assert tools["cell"].meta is not None and tools["cell"].meta.get("anthropic/maxResultSizeChars") == 200_000
        options = {"kernel", "done_within", "longest_quiet", "full_output"}
        assert set(tools["cell"].inputSchema["properties"]) == {"source", "watches", *options}
        assert set(tools["look"].inputSchema["properties"]) == {"source", *options}
        # 名字就是观察者同名函数的参数，另加 kernel（那里是句柄）。
        for name, function in (("cell", waiting.cell), ("look", waiting.look)):
            assert set(tools[name].inputSchema["properties"]) - {"kernel"} == set(inspect.signature(function).parameters) - {"handle"}
        assert tools["cell"].inputSchema["required"] == ["source"]
        # use 交回一段话，号另在 _meta：没有 outputSchema，也就没有 structuredContent。
        assert tools["use"].outputSchema is None
        assert set(tools["wait"].inputSchema["properties"]) == {"kernel", "watches", "done_within", "longest_quiet"}

        assert await _call(session, "cell", source="1") == (True, "这个会话还没有默认，也没写 kernel：先 use")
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
            "申请了 1：main（idle）。这个会话的 cell、look、wait 不写 kernel 时交给它。",
            "",
            *opening,
            f"工作目录  {tmp_path}",
        ], said
        refused, page = await _call(session, "cell", source="print(1)")
        assert not refused and re.fullmatch(r"Out\[1\] · (\d+ ms|\d+\.\d s):", page.splitlines()[0]) and page.splitlines()[1:] == ["1"], (
            page
        )
        refused, page = await _call(session, "look", source="1 + 1")
        assert not refused and page.splitlines()[-1] == "2", page
        refused, page = await _call(session, "wait", done_within=5)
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
        number = int(re.match(r"Out\[(\d+)\]", text.text)[1])  # pyright: ignore[reportOptionalSubscript]
        blocks = await _blocks(session, "look", source=f"Out.raw({number})[1]")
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
        # 重启等新的一生有了结果才交回：起不来的当场说出状态与原因，不留到下一次 wait（:ref:`MCP 那扇门：管自己的 kernel，会话记得默认`）。
        refused, said = await _call(session, "restart", kernel="2")
        assert not refused and said.startswith("重启了 2：broken（failed"), said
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
        assert not refused and re.match(r"Out\[1\]", page) and page.splitlines()[1:] == ["kid"], page

        # 问一句此刻的默认：与换到它时同一段，守护者别的 kernel 不在里面。
        refused, said = await _call(session, "use")
        assert not refused and said.splitlines()[:-1] == [
            "默认 1/1：kid（idle）。这个会话的 cell、look、wait 不写 kernel 时交给它。",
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

        # 重启等新的一生启动好，交回与 use 同一段：重启了哪一台、状态与开场白；重启不换默认，不说后半句。号同样在 _meta 里。
        assert not (await _call(session, "cell", source="x = 1"))[0]
        restarted = await session.call_tool("restart", {})
        said = "".join(getattr(part, "text", "") for part in restarted.content)
        assert not restarted.is_error and said.splitlines()[:-1] == ["重启了 1/1：kid（idle）。", "", *opening], said
        assert said.splitlines()[-1].startswith("工作目录  "), said
        assert (restarted.meta or {}).get(mcp_tools.KERNEL_META) == "1/1"
        # 交回时已经启动好：紧接着的一格不被“正在重启”拒收，命名空间是新的。
        refused, page = await _call(session, "cell", source="print('x' in dir())")
        assert not refused and page.splitlines()[1:] == ["False"], page

        # 默认记的是号：回收以后再申请的孩子是 1/2，默认不会落到它上面。回收等它连同组里的孩子结束，说出回收了哪几台。
        assert await (await client.get(DAEMON_ID)).create("grandkid", parent="1/1") == "1/1/1"
        assert await _call(session, "recycle") == (False, "回收了 1/1（连同 1/1/1）。这个会话的默认没有了：之后先 use")
        assert await (await client.get(DAEMON_ID)).create("kid", parent="1") == "1/2"
        assert await _call(session, "cell", source="1") == (True, "默认的那一台（1/1）已经不在了，先 use")
        assert await _call(session, "use") == (False, "默认的那一台（1/1）已经不在了，先 use")
        assert not (await _call(session, "use", kernel="1/2"))[0]
        refused, page = await _call(session, "cell", source="print('again')")
        assert not refused and page.splitlines()[1:] == ["again"], page


async def test_what_the_header_says_can_be_said_as_arguments(tmp_path: Path, daemon: DaemonFactory) -> None:
    """交给谁、等多久、要不要全文写成参数，与写在格子头里一样；两处都写时以参数为准，只有 kernel 要指同一台。"""

    async with daemon(mcp=True) as hosted, _session(hosted.mcp) as session:
        client = hosted.client
        assert not (await _call(session, "use", create=True, description="main", cwd=str(tmp_path)))[0]
        assert await (await client.get(DAEMON_ID)).create("kid", parent="1") == "1/1"
        assert not (await _call(session, "wait", kernel="1/1", done_within=60, longest_quiet=60))[0]

        refused, page = await _call(session, "cell", source="print('row ' * 9000)", full_output=True)
        assert not refused and page.count("row ") == 9000, page[:200]
        # 闹钟是这一次说的那个，不是默认的 10 秒。
        refused, page = await _call(session, "cell", source="import time; time.sleep(3); print('slept')", done_within=0.5)
        assert not refused and "还在跑" in page.splitlines()[0], page
        assert not (await _call(session, "wait", done_within=20, longest_quiet=20))[0]
        # 点名的监视才画在这一页上。
        started = "import anyio\nwatches.start('slow', anyio.sleep(30));\nwatches.start('quick', anyio.sleep(0.1));"
        refused, page = await _call(session, "cell", source=started, watches=["quick"], done_within=20, longest_quiet=20)
        assert not refused and "watch quick" in page and "watch slow" not in page, page
        refused, page = await _call(session, "look", source="watches['slow'].cancel(); 40 + 2", kernel="1", done_within=5, longest_quiet=5)
        assert not refused and page.splitlines()[-1] == "42", page

        # 往子 kernel 交一格不换默认；格子头指同一台照常，指另一台就拒，什么都没交。
        refused, page = await _call(session, "cell", source="print('kid')", kernel="1/1")
        assert not refused and page.startswith("Out[1]"), page
        refused, page = await _call(
            session, "cell", source="%%loommux --kernel 1/1 --longest-quiet 5\nprint('same')", kernel="1/1", done_within=5
        )
        assert not refused and page.startswith("Out[2]"), page
        for tool, what in (("cell", "这一格"), ("look", "这一眼")):
            assert await _call(session, tool, source="%%loommux --kernel 1\n1", kernel="1/1") == (
                True,
                f"--kernel 写的是 1，{what}交到的 kernel 是 1/1：两处指的不是同一台",
            )
        # 闹钟两处都写：听参数的，等到了跑完。
        both = "%%loommux --done-within 0.1\nimport time; time.sleep(1); print('waited')"
        refused, page = await _call(session, "cell", source=both, kernel="1/1", done_within=20)
        assert not refused and page.startswith("Out[3]") and page.splitlines()[-1] == "waited", page
        refused, said = await _call(session, "use")
        assert not refused and said.startswith("默认 1：main"), said

        # 一眼不等监视；不认识的、不成立的值由 schema 拒。
        for tool, wrong in (("look", {"watches": ["slow"]}), ("cell", {"odd": 1}), ("cell", {"done_within": 0})):
            refused, said = await _call(session, tool, source="1", **wrong)
            assert refused and next(iter(wrong)) in said, said


async def test_a_reader_whose_connection_broke_leaves_the_letter_to_whoever_comes_back(
    monkeypatch: pytest.MonkeyPatch, daemon: DaemonFactory, gate: GateFactory
) -> None:
    # 他没有发取消通知，连接就断了（进程没了、终端关了）：那次等待若还在，信一来就被它报成读过，真人回来再也读不到（loommux#067）。
    waits, abandoned = anyio.Event(), anyio.Event()
    original = waiting.wait

    async def watched(*args: Any, **kwargs: Any) -> waiting.Wakeup:
        waits.set()
        try:
            return await original(*args, **kwargs)
        except anyio.get_cancelled_exc_class():
            abandoned.set()
            raise

    monkeypatch.setattr(waiting, "wait", watched)
    held = gate("cell")
    waited = {"kernel": "1", "done_within": 60, "longest_quiet": 60}
    async with daemon(mcp=True) as hosted, PythonClient.local(hosted.runtime, caller="8") as eight:
        build = await hosted.kernel()
        await build.submit(held.holds)
        async with anyio.create_task_group() as tasks, _session(hosted.mcp) as leaving:

            async def read() -> None:
                # 等到一半客户端关掉了：他那一头怎样报错，不是这里要看的。
                with suppress(Exception):
                    await _call(leaving, "wait", **waited)

            tasks.start_soon(read)
            with anyio.fail_after(10):
                await waits.wait()
        with anyio.fail_after(5):
            await abandoned.wait()
        await (await eight.get("1")).post("接口又改了")
        async with _session(hosted.mcp) as back:
            refused, page = await _call(back, "wait", **waited)
        assert not refused and "有话到了" in page.splitlines()[0] and page.splitlines()[-2:] == ["✉ 来自 8：接口又改了", "</notice>"], page
        held.open()


async def test_the_default_is_the_sessions_own_and_the_stream_holds_it(tmp_path: Path, daemon: DaemonFactory) -> None:
    async with daemon(mcp=True) as hosted:
        client = hosted.client
        async with _session(hosted.mcp) as first, _session(hosted.mcp) as second:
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


async def test_a_recycled_default_is_not_held_again_and_a_gone_default_holds_nothing(tmp_path: Path, daemon: DaemonFactory) -> None:
    async with daemon(mcp=True) as hosted, _session(hosted.mcp) as session:
        assert not (await _call(session, "use", create=True, description="a", cwd=str(tmp_path)))[0]
        await _attendees(hosted.client, lambda kernels: _held(kernels, "1") == 1)
        old = await hosted.client.get("1")
        await old.recycle()
        await ended(old)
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
