"""那一页画出了什么，kernel 对象记得：送到的信不再送，没人读过的一格记着欠一页。

用真的 kernel 对象与真的 ``wait``、``cell``：观察者报的与守护者记的，靠同一份状态的形状对上。

证明的规格：:ref:`醒来那一页 <loommux 规格::醒来那一页>`、:ref:`状态 <kernel 对象::状态>`。
"""

from functools import partial

import anyio
from becoming import all_blocked, waits_then
from puppets import Puppet, puppet_kernel, state

from loommux.contract.events import CellFinished, CellRunning, Notice, WatchFinished, WatchOutput, WatchStarted
from loommux.observer import waiting


async def _ended_while_the_cell_ran(puppet: Puppet, ticket: str) -> None:
    """这一格跑着时，它登记的一个带约定的监视结束了：格子不等它，结局归这一格。"""

    await puppet.hears(
        CellRunning(ticket, 1),
        WatchStarted("short", ticket, False, remind=100),
        WatchOutput("short", "done\n"),
        WatchFinished("short", "ok", None),
    )


async def test_waiting_twice_on_a_cell_brings_its_letter_once() -> None:
    # 经真的 wait 与 kernel 对象：闹钟先响的那一页送信并报送到，跑完的那一页不再送（2026-12-11 实测改之前两页都送）。
    async with puppet_kernel() as puppet:
        handle = puppet.handle
        ticket = str(await handle.submit("watches.start('short', job(), background=True, done_within=100); await later()"))
        await _ended_while_the_cell_ran(puppet, ticket)
        first = await waiting.wait(handle, done_within=0.05, longest_quiet=60)
        assert first.reason == "overdue" and "📬 watch short:" in repr(first).splitlines()
        await puppet.hears(CellFinished(ticket, "ok", None))
        with anyio.fail_after(5):
            second = await waiting.wait(handle, done_within=60, longest_quiet=60)
        assert second.reason == "reached" and "📬" not in repr(second)
        assert (await handle.snapshot()).to_dict()["watches"]["short"]["delivered"]


async def test_leaving_early_owes_a_page_until_one_shows_how_it_ended() -> None:
    # :ref:`没看过就过去了的一格`：画了“还在跑”的那一页说他先走了，画了跑完的样子就不欠；点名监视的那一页没有画它，不算。
    async with puppet_kernel() as puppet:
        handle = puppet.handle

        async def recorded() -> tuple[bool, int]:
            now = await state(handle)
            return now["cell"]["owed"], now["heard"]

        woke = await waiting.cell(handle, "long", done_within=0.05, longest_quiet=60)
        assert woke.reason == "overdue" and await recorded() == (True, 0)
        await _ended_while_the_cell_ran(puppet, "cell-1")
        await puppet.hears(Notice(text="说了一句", wakes=False))
        await waiting.wait(handle, done_within=0.05, longest_quiet=60)
        assert await recorded() == (True, 1)
        await puppet.hears(CellFinished("cell-1", "ok", None), Notice(text="又说一句", wakes=False))
        # 点名监视的那一页画了话，没有画那一格。
        await waiting.wait(handle, watches=["short"], done_within=5, longest_quiet=5)
        assert await recorded() == (True, 2)
        await waiting.wait(handle, done_within=5, longest_quiet=5)
        assert await recorded() == (False, 2)


async def test_a_wait_that_is_called_off_owes_the_whole_page() -> None:
    async with puppet_kernel() as puppet:
        handle = puppet.handle
        async with anyio.create_task_group() as tasks:
            tasks.start_soon(partial(waiting.cell, handle, "long", done_within=60, longest_quiet=60))
            await all_blocked()
            tasks.cancel_scope.cancel()
        now = await state(handle)
        assert now["cell"]["owed"] and now["heard"] == 0


async def test_cell_reports_the_letter_its_page_brought() -> None:
    async with puppet_kernel() as puppet:
        handle = puppet.handle

        async def run() -> None:
            await _ended_while_the_cell_ran(puppet, "cell-1")
            await puppet.hears(CellFinished("cell-1", "ok", None))

        woke = await waits_then(
            lambda: waiting.cell(
                handle, "watches.start('short', job(), background=True, done_within=100)", done_within=60, longest_quiet=60
            ),
            run,
        )
        assert "📬 watch short:" in repr(woke).splitlines()
        assert (await handle.snapshot()).to_dict()["watches"]["short"]["delivered"]
