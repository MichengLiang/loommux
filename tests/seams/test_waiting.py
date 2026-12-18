"""等一台真的 kernel 对象：主壳此刻的这一格、点名的监视、还在启动与重启（:ref:`loommux 规格::观察者的等`）。

条件自己的规则在 ``tests/observer/test_conditions.py``，用手写的状态；这里只留守护者真的会提交的那些样子。
"""

from datetime import UTC, datetime

import anyio
from becoming import waits_then
from puppets import puppet_kernel, state

from loommux.contract.events import CellFinished, CellMoved, CellRunning, WatchFinished, WatchMoved, WatchOutput, WatchStarted
from loommux.observer import conditions, waiting


# 不给唤醒条件的 wait：接着等主壳此刻的这一格，或点名的监视。
async def test_wait_on_a_kernel_with_nothing_running_wakes_at_once() -> None:
    async with puppet_kernel() as puppet:
        handle = puppet.handle
        with anyio.fail_after(5):
            fresh = await waiting.wait(handle, done_within=60, longest_quiet=60)
        assert (fresh.reason, repr(fresh)) == ("reached", "kernel 空闲，这一生还没交过格子")
        ticket = str(await handle.submit("print(1)"))
        await puppet.hears(CellRunning(ticket, 1), CellFinished(ticket, "ok", None))
        with anyio.fail_after(5):
            woke = await waiting.wait(handle, done_within=60, longest_quiet=60)
    assert woke.reason == "reached"
    assert repr(woke).splitlines()[0] == "Out[1]"


async def test_wait_on_a_kernel_waits_for_the_cell_on_the_main_shell() -> None:
    async with puppet_kernel() as puppet:
        handle = puppet.handle
        ticket = str(await handle.submit("train()"))
        await puppet.hears(CellRunning(ticket, 1))
        woke = await waits_then(
            lambda: waiting.wait(handle, done_within=60, longest_quiet=60),
            lambda: puppet.hears(CellFinished(ticket, "ok", None)),
        )
        assert (woke.reason, woke.state["cell"]["status"]) == ("reached", "ok")


async def test_wait_on_a_kernel_still_running_comes_back_with_the_alarm() -> None:
    async with puppet_kernel() as puppet:
        handle = puppet.handle
        ticket = str(await handle.submit("train()"))
        await puppet.hears(CellRunning(ticket, 1))
        woke = await waiting.wait(handle, done_within=0.3, longest_quiet=60)
    assert woke.reason == "timeout"
    assert repr(woke).splitlines()[0] == "Out[1] · 还在跑 · 过了预计的 0.3 s · 接着等用 wait"


async def test_wait_on_a_kernel_that_is_starting_comes_back_once_it_is_idle() -> None:
    async with puppet_kernel(ready=False) as puppet:
        woke = await waits_then(lambda: waiting.wait(puppet.handle, done_within=60, longest_quiet=60), puppet.ready)
    assert (woke.reason, woke.state["status"]) == ("reached", "idle")


async def test_wait_on_a_kernel_that_is_restarting_comes_back_once_it_is_up_again() -> None:
    async with puppet_kernel() as puppet:
        handle = puppet.handle
        # 上一生交过一格：重启以后等主壳，等的是新一生，不是上一生留下的那一格（loommux#011）。
        ticket = str(await handle.submit("x"))
        await puppet.hears(CellRunning(ticket, 1), CellFinished(ticket, "ok", None))
        await handle.restart()
        woke = await waits_then(
            lambda: waiting.wait(handle, done_within=60, longest_quiet=60),
            lambda: puppet.ready(2, 4343),
        )
    assert (woke.reason, woke.state["status"], woke.state["pid"]) == ("reached", "idle", 4343)
    assert repr(woke) == "kernel 空闲，这一生还没交过格子"


async def test_wait_on_a_named_watch_draws_it_and_looks_at_it_alone() -> None:
    async with puppet_kernel() as puppet:
        handle = puppet.handle
        ticket = str(await handle.submit("watches.start('test', run())"))
        await puppet.hears(CellRunning(ticket, 1), WatchStarted("test", ticket, False), CellFinished(ticket, "ok", None))

        async def run() -> None:
            for i in range(3):
                await puppet.hears(WatchOutput("test", f"{i} passed\n"))
            await puppet.hears(WatchFinished("test", "ok", None))

        woke = await waits_then(lambda: waiting.wait(handle, watches=["test"], done_within=60, longest_quiet=60), run)
    assert woke.reason == "reached"
    # 点名监视的 wait 只画监视：主壳上那一格与它无关。
    assert repr(woke).splitlines() == ["watch test:", "0 passed", "1 passed", "2 passed"]


async def test_movement_redials_the_silence_of_the_one_it_belongs_to_and_adds_no_output() -> None:
    # 静默看的就是 cell_part 与 watch_part（:ref:`等待属于观察者`）：等着的事动了，只有它所属的那一部分变。
    at = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)
    async with puppet_kernel() as puppet:
        handle = puppet.handle
        await handle.submit("wait()")
        await handle.look("wait()")
        await puppet.hears(WatchStarted("w", "cell-1", False))

        async def parts() -> tuple[object, ...]:
            now = await state(handle)
            assert now["output"] == now["glance_output"] == now["watches"]["w"]["output"] == []
            return conditions.cell_part(now), conditions.glance_part(now), conditions.watch_part("w")(now)

        before = await parts()
        for which, event in enumerate((CellMoved("cell-1", at), CellMoved("look-1", at), WatchMoved("w", at))):
            await puppet.hears(event)
            after = await parts()
            assert [old != new for old, new in zip(before, after, strict=True)] == [place == which for place in range(3)]
            before = after

        # 结束以后迟到的不记：没有人在等它了。
        await puppet.hears(CellFinished("cell-1", "ok", None), WatchFinished("w", "ok", None))
        before = await parts()
        await puppet.hears(CellMoved("cell-1"), WatchMoved("w"), CellMoved("cell-0"), WatchMoved("nobody"))
        assert await parts() == before
