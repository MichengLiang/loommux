"""历史里一格的那一页（:ref:`每一格的状态与时刻：覆盖之前留下`）：下一格交进来以后画出的，与当时交到 Agent 眼前的逐字相同。

起真实的守护者、kernel 与 HTTP 服务器。

证明的规格：:ref:`门`。
"""

import logging
import re
from typing import Any

import httpx
import pytest
from becoming import becomes
from cells import ran
from gates import GateFactory
from histories import recorded
from keepers import DaemonFactory
from logbook import written
from puppets import puppet_kernel

import loommux
from loommux.contract.segments import Picture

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


async def _page(http: httpx.AsyncClient, number: int) -> dict[str, Any]:
    answer = await http.get(f"/kernels/1/cells/{number}/page")
    assert answer.status_code == 200, answer.text
    return answer.json()


def _written(blocks: list[str | Picture]) -> list[dict[str, str]]:
    return [{"text": block} if isinstance(block, str) else {"mime": block.mime, "data": block.data, "alt": block.alt} for block in blocks]


def _as_read(woke: loommux.Wakeup) -> list[dict[str, str]]:
    """Agent 读到的那一页，去掉只属于那一次观察的对账：预计与估大了几倍同“等满”一样说的是那一次等，历史重画不带它。"""

    blocks = _written(woke.blocks())
    if blocks and "text" in blocks[0]:
        blocks[0]["text"] = re.sub(r" · 预计 \d+ s · 估大了 \d+ 倍", "", blocks[0]["text"], count=1)
    return blocks


async def test_a_covered_cell_is_drawn_as_the_page_its_agent_read(daemon: DaemonFactory, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, logger="loommux")
    async with daemon(door=True) as hosted, hosted.http() as http:
        build = await hosted.kernel()
        read = {}
        for name, source in SOURCES.items():
            woke = await loommux.cell(build, source, done_within=30, longest_quiet=30)
            read[name] = {"blocks": _as_read(woke), "omitted": name.startswith("omitted")}
        assert len(read["picture"]["blocks"]) == 3 and "内存紧" in read["notice"]["blocks"][0]["text"], read
        await ran(build, "'the last one'")

        # 重新画给人看，没有谁醒来：不记 page.omitted。
        caplog.clear()
        assert {name: await _page(http, number) for number, name in enumerate(SOURCES, start=1)} == read
        assert not written(caplog, "page.omitted")


async def test_the_cell_in_the_slot_is_drawn_as_it_is_now(daemon: DaemonFactory, gate: GateFactory) -> None:
    held, leaving = gate("cell"), gate("leaving")
    async with daemon(door=True) as hosted, hosted.http() as http:
        build = await hosted.kernel()
        await build.submit("print('started', flush=True)\n" + held.holds + "print('done')")
        await becomes(build, lambda state: "started" in loommux.as_text(state["output"]))
        page = await _page(http, 1)
        ((running,), omitted) = page["blocks"], page["omitted"]
        assert "还在跑" in running["text"].splitlines()[0] and running["text"].splitlines()[1:] == ["started"] and not omitted, running
        held.open()
        ended = await loommux.wait(build, done_within=30, longest_quiet=30)
        assert await _page(http, 1) == {"blocks": _as_read(ended), "omitted": False}

        # 进程死在下一格上：前一格照历史画，这一格照槽位画，说它丢了。
        # os._exit 不等别的线程：前一格先写下，进程再死，不然那一页照实说“还没写进历史”。
        await recorded(build, 1)
        await build.submit("print('here', flush=True)\n" + leaving.holds + "import os\nos._exit(3)")
        await becomes(build, lambda state: "here" in loommux.as_text(state["output"]))
        leaving.open()
        await becomes(build, lambda state: state["status"] == "dead")
        assert await _page(http, 1) == {"blocks": _as_read(ended), "omitted": False}
        (lost,) = (await _page(http, 2))["blocks"]
        assert "丢了" in lost["text"].splitlines()[0] and lost["text"].splitlines()[1:] == ["here"], lost


async def test_a_page_that_cannot_be_drawn_says_why() -> None:
    # 没有监督：申请了的 kernel 一直在启动，重启了的一直在重启。
    async with puppet_kernel(ready=False) as puppet:
        transport = httpx.ASGITransport(app=loommux.create_app(puppet.runtime))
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
            await puppet.ready()
            assert await refused("1/cells/1") == (404, "kernel 1 的这一生没有 In [1]")
