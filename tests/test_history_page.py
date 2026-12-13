"""历史里一格的那一页（:ref:`每一格的状态与时刻：覆盖之前留下`）：下一格交进来以后画出的，与当时交到 Agent 眼前的逐字相同。

起真实的守护者、kernel 与 HTTP 服务器。

证明的规格：:ref:`门`。
"""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import anyio
import doors
import httpx
import pytest
from hypermorph import ObjectHandle, Runtime

import loommux
from loommux.contract.segments import Picture
from loommux.keeper.kernel import Kernel

_LONG = "for i in range(4000): print(i, 'x' * 40)"
_PICTURE = """\
from IPython.display import display
print('before')
display({'image/png': 'iVBORw0KGgo=', 'text/plain': '<Figure>'}, raw=True)
'after'"""
# 一格一种画法。
SOURCES = {
    "ok": "print(chr(27) + '[31mred' + chr(27) + '[0m')\n6 * 7",
    "error": "print('before')\n1 / 0",
    "notice": "import loommux\nloommux.notify('内存紧')\nprint('said')",
    "omitted": _LONG,
    "omitted error": _LONG + "\n1 / 0",
    "whole": "%%loommux --full-output\n" + _LONG,
    "picture": _PICTURE,
    "silent": "x = 1",
}


@asynccontextmanager
async def _door(daemon: Any, tmp_path: Path) -> AsyncIterator[tuple[httpx.AsyncClient, ObjectHandle[Any]]]:
    async with daemon() as hosted:
        build = await hosted.kernel()
        app = loommux.create_app(hosted.runtime, browser=tmp_path / "unbuilt")
        async with doors.serving(hosted.runtime, app) as url, httpx.AsyncClient(base_url=url, trust_env=False, timeout=30) as http:
            yield http, build


async def _page(http: httpx.AsyncClient, number: int) -> dict[str, Any]:
    answer = await http.get(f"/kernels/1/cells/{number}/page")
    assert answer.status_code == 200, answer.text
    return answer.json()


def _written(blocks: list[str | Picture]) -> list[dict[str, str]]:
    return [{"text": block} if isinstance(block, str) else {"mime": block.mime, "data": block.data, "alt": block.alt} for block in blocks]


async def _recorded(build: ObjectHandle[Any], number: int) -> None:
    """等 kernel 里的记录线程写下这一格的输出：它与守护者的读者各自收尾，没有先后，所以有界地等。"""

    with anyio.fail_after(30):
        # 等的是 kernel 里另一个线程写下的文件，没有可以观察的版本。
        while (await build.history(number, number))[0]["output"] is None:  # noqa: ASYNC110
            await anyio.sleep(0.05)


async def test_a_covered_cell_is_drawn_as_the_page_its_agent_read(tmp_path: Path, daemon, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, logger="loommux")
    async with _door(daemon, tmp_path) as (http, build):
        read = {}
        for name, source in SOURCES.items():
            woke = await loommux.cell(build, source, timeout=30, silence=30)
            read[name] = {"blocks": _written(woke.blocks()), "omitted": name.startswith("omitted")}
        assert len(read["picture"]["blocks"]) == 3 and "内存紧" in read["notice"]["blocks"][0]["text"], read
        await loommux.cell(build, "'the last one'")

        # 重新画给人看，没有谁醒来：不记 page.omitted。
        caplog.clear()
        assert {name: await _page(http, number) for number, name in enumerate(SOURCES, start=1)} == read
        assert not [record for record in caplog.records if getattr(record, "event", None) == "page.omitted"]


async def test_the_cell_in_the_slot_is_drawn_as_it_is_now(tmp_path: Path, daemon, gate) -> None:
    held, leaving = gate("cell"), gate("leaving")
    async with _door(daemon, tmp_path) as (http, build):
        await build.submit("print('started', flush=True)\n" + held.holds + "print('done')")
        assert (await loommux.wait(build, lambda state: "started" in loommux.as_text(state["output"]), timeout=30)).reason == "reached"
        page = await _page(http, 1)
        ((running,), omitted) = page["blocks"], page["omitted"]
        assert "还在跑" in running["text"].splitlines()[0] and running["text"].splitlines()[1:] == ["started"] and not omitted, running
        held.open()
        ended = await loommux.wait(build, timeout=30, silence=30)
        assert await _page(http, 1) == {"blocks": _written(ended.blocks()), "omitted": False}

        # 进程死在下一格上：前一格照历史画，这一格照槽位画，说它丢了。
        # os._exit 不等别的线程：前一格先写下，进程再死，不然那一页照实说“还没写进历史”。
        await _recorded(build, 1)
        await build.submit("print('here', flush=True)\n" + leaving.holds + "import os\nos._exit(3)")
        assert (await loommux.wait(build, lambda state: "here" in loommux.as_text(state["output"]), timeout=30)).reason == "reached"
        leaving.open()
        assert (await loommux.wait(build, lambda state: state["status"] == "dead", timeout=30)).reason == "reached"
        assert await _page(http, 1) == {"blocks": _written(ended.blocks()), "omitted": False}
        (lost,) = (await _page(http, 2))["blocks"]
        assert "丢了" in lost["text"].splitlines()[0] and lost["text"].splitlines()[1:] == ["here"], lost


async def test_a_page_that_cannot_be_drawn_says_why() -> None:
    # 没有监督：申请了的 kernel 一直在启动，重启了的一直在重启。
    async with Runtime() as runtime, runtime.object_group() as objects:
        kernel = objects.open("1", Kernel(identity="1", cwd="/work", description="测试"))
        transport = httpx.ASGITransport(app=loommux.create_app(runtime))
        async with httpx.AsyncClient(transport=transport, base_url="http://door") as http:

            async def refused(path: str) -> tuple[int, str]:
                answer = await http.get(f"/kernels/{path}/page")
                return answer.status_code, answer.text

            assert await refused("9/cells/1") == (404, "没有号为 9 的 kernel")
            status, why = await refused("board/cells/1")
            assert status == 404 and "不是 kernel 的号" in why, why
            status, why = await refused("1/cells/1")
            assert status == 409 and "kernel 还在启动" in why, why
            # 历史库还没有建出来，也就一格都没有。
            await runtime.submit(kernel._ready, 1, 4242, Path("/nonexistent/history.sqlite"), ("3.13", "9.0"), None)
            assert await refused("1/cells/1") == (404, "kernel 1 的这一生没有 In [1]")
