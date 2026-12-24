"""电脑睡着的那一段：认得出哪一格跨过了它，开始、干活、睡着三样各是各的（:ref:`时刻用墙上的钟，时长不算睡着的那一段`）。

前几条只问那本账，中间几条看 kernel 对象把它记到格子与监视上、写进日志，最后一条起真的守护者与 kernel。

证明的规格：:ref:`电脑睡着的时间`、:ref:`状态 <kernel 对象::状态>`。
"""

import logging
import random
from datetime import datetime, timedelta
from typing import Any

import anyio
import pytest
from becoming import becomes
from clockwork import Clockwork
from gates import GateFactory
from keepers import KernelFactory
from logbook import written
from puppets import puppet_kernel, state

import loommux
from loommux.contract import clocks, logs
from loommux.contract.events import CellFinished, CellRunning, WatchFinished, WatchStarted
from loommux.keeper.kernel_object.sleeps import Sleeps

NIGHT = 5401.6


def test_what_ended_before_or_began_after_a_sleep_did_not_cross_it() -> None:
    clock = Clockwork()
    sleeps = Sleeps(clock)
    early = clock.runs(10)
    sleeps.notice()
    dusk = clock.runs(0.6)
    clock.moves(NIGHT)
    # 醒来 0.3 秒就开始的一格：那时还没有人发现刚睡过一觉。
    at_once = clock.runs(0.3)
    later = clock.runs(20)
    assert sleeps.asleep(early, later) == NIGHT
    assert sleeps.asleep(at_once, later) == 0
    assert sleeps.asleep(early, dusk) == 0
    # 还在跑的，算到此刻。
    assert sleeps.asleep(early) == NIGHT and sleeps.asleep(at_once) == 0


def test_a_clock_set_right_is_not_a_sleep_however_often() -> None:
    clock = Clockwork()
    sleeps = Sleeps(clock)
    start = clock.wall
    for moved in (2, 2, 2, 2, -3600):
        clock.runs(1)
        clock.moves(moved)
        sleeps.notice()
    assert sleeps.all == [] and sleeps.asleep(start - timedelta(hours=2)) == 0


def test_two_nights_are_added_up() -> None:
    clock = Clockwork()
    sleeps = Sleeps(clock)
    start = clock.wall
    for night in (NIGHT, 30_474.3):
        clock.runs(60)
        sleeps.notice()
        clock.moves(night)
        clock.runs(0.5)
        sleeps.notice()
    assert sleeps.asleep(start) == pytest.approx(NIGHT + 30_474.3)


def test_counting_back_over_a_sleep_lands_where_it_really_began() -> None:
    # 跟着作业的监视只说得出作业跑了几秒，那是单调钟上的（loommux#062）。
    clock = Clockwork()
    sleeps = Sleeps(clock)
    began = clock.runs(5)
    sleeps.notice()
    clock.runs(0.4)
    clock.moves(NIGHT)
    clock.runs(0.6)
    sleeps.notice()
    clock.runs(55.4)
    assert sleeps.back(clock.wall, 56.4) == began
    # 醒来以后才开始的，不跨过它。
    assert sleeps.back(clock.wall, 50) == clock.wall - timedelta(seconds=50)
    # 早早登记、守护者睡醒才处理到的那一条，登记时还没有睡。
    assert sleeps.back(began, 3) == began - timedelta(seconds=3)


def test_what_begins_as_it_is_registered_began_right_then() -> None:
    # 刚对过钟就睡着，醒来 0.1 秒登记：离正中间最近的一种。它没有先跑过，开始就是登记的那一刻，没有要猜的。
    clock = Clockwork()
    sleeps = Sleeps(clock)
    clock.runs(0.1)
    clock.moves(NIGHT)
    registered = clock.runs(0.1)
    clock.runs(0.8)
    assert sleeps.back(registered, 0) == registered


def test_counting_back_crosses_every_night_in_between() -> None:
    clock = Clockwork()
    sleeps = Sleeps(clock)
    began = clock.wall
    for _ in range(3):
        clock.runs(100)
        sleeps.notice()
        clock.moves(NIGHT)
        clock.runs(100)
        sleeps.notice()
    assert sleeps.back(clock.wall, 600) == began


@pytest.mark.parametrize("seed", range(40))
def test_whatever_happens_time_worked_is_what_the_steady_clock_says(seed: int) -> None:
    # 一台忙忙闲闲的电脑：格子随时开始与结束，随时睡着，守护者有时攒着几条消息才处理。每秒对一次钟，两觉之间至少醒着 3 秒。
    dice, clock = random.Random(seed), Clockwork()
    sleeps = Sleeps(clock)
    running: dict[int, tuple[datetime, float]] = {}
    waiting: list[tuple[datetime, float, datetime, float]] = []
    nights, due = [0.0], clock.ticks + 1
    for number in range(300):
        rest = dice.expovariate(1 / 1.5)
        while clock.ticks + rest >= due:
            rest -= due - clock.ticks
            clock.runs(due - clock.ticks)
            sleeps.notice()
            due += 1
        now = clock.runs(rest)
        match dice.choices(("begins", "ends", "sleeps", "idles"), (35, 35, 4, 26))[0]:
            case "begins":
                running[number] = (now, clock.ticks)
            case "ends" if running:
                began, ticks = running.pop(dice.choice(list(running)))
                waiting.append((began, ticks, now, clock.ticks - ticks))
            case "sleeps" if clock.ticks - nights[-1] >= 3:
                clock.moves(dice.choice((6, 600, 30_000)))
                nights.append(clock.ticks)
            case _:
                pass
        if dice.random() < 0.6:
            for began, ticks, ended, really in waiting:
                assert clocks.worked(began, ended, sleeps.asleep(began, ended)) == pytest.approx(really, abs=0.01)
                # 只知道跑了几秒的，往前推：耗时总是对的；开始只在睡着前后那一秒里分不清是哪一边，别的时候也对。
                back = sleeps.back(ended, really)
                assert clocks.worked(back, ended, sleeps.asleep(back, ended)) == pytest.approx(really, abs=0.01)
                if all(abs(ticks - night) > 1 for night in nights):
                    assert abs(back - began) < timedelta(seconds=0.01)
            waiting.clear()


async def test_a_cell_across_a_sleep_says_when_it_began_how_long_it_worked_and_how_long_it_slept(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO)
    clock = Clockwork()
    async with puppet_kernel("7", sleeps=Sleeps(clock)) as puppet:
        ticket = str(await puppet.handle.submit("x"))
        began = clock.runs(1)
        await puppet.hears(CellRunning(ticket, 1, at=began), WatchStarted("train", ticket, False, at=began))
        clock.runs(100)
        clock.moves(NIGHT)
        # 醒来不到一秒就结束的监视，等不到守护者下一次按时对钟。
        await puppet.hears(WatchFinished("train", "ok", None, at=clock.runs(0.7)))
        ended = clock.runs(26)
        await puppet.hears(CellFinished(ticket, "ok", None, at=ended))
        cell = (await state(puppet.handle))["cell"]
        # 两个时刻照旧是墙上的钟，一个都不挪。
        assert (cell["started"], cell["finished"], cell["asleep"]) == (began, ended, NIGHT)
        # 醒来以后交的一格与它无关，日志里不写睡了多久。
        ticket = str(await puppet.handle.submit("y"))
        await puppet.hears(CellRunning(ticket, 2, at=clock.runs(1)), CellFinished(ticket, "ok", None, at=clock.runs(2)))
    crossed, awake = (fields for _, fields in written(caplog, "cell.finished"))
    assert (crossed["started"], crossed["seconds"], crossed["asleep"]) == (logs.moment(began), 126.7, NIGHT)
    assert (awake["seconds"], awake["asleep"]) == (2.0, None)
    [(_, watch)] = written(caplog, "watch.finished")
    assert (watch["started"], watch["seconds"], watch["asleep"]) == (logs.moment(began), 100.7, NIGHT)


async def test_what_is_still_running_on_waking_learns_of_the_sleep(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO)
    clock = Clockwork()
    sleeps = Sleeps(clock)
    async with puppet_kernel("7", sleeps=sleeps) as puppet:
        ticket = str(await puppet.handle.submit("x"))
        look = str(await puppet.handle.look("y"))
        began = clock.runs(1)
        await puppet.hears(CellRunning(ticket, 1, at=began), CellRunning(look, 2, at=began))
        await puppet.hears(WatchStarted("done", None, False, at=began), WatchFinished("done", "ok", None, at=clock.runs(1)))
        await puppet.hears(WatchStarted("train", ticket, False, at=clock.wall), WatchStarted("unknown", ticket, False))
        clock.runs(100)
        clock.moves(NIGHT)
        # 守护者每秒对钟的那一处睡醒以后说的。
        await puppet.wakes()
        now = await state(puppet.handle)
        assert (now["cell"]["asleep"], now["glance"]["asleep"]) == (NIGHT, NIGHT)
        assert {name: watch["asleep"] for name, watch in now["watches"].items()} == {"done": 0, "train": NIGHT, "unknown": 0}
        # 进程随后没了：丢了的也写全。
        clock.runs(9)
        await puppet.hears(WatchFinished("train", "ok", None, at=clock.wall))
        await puppet.died("没了")
    lost = {fields.get("name", fields.get("ticket")): fields for _, fields in written(caplog, "cell.finished", "watch.finished")}
    assert (lost["train"]["seconds"], lost["train"]["asleep"]) == (109.0, NIGHT)
    assert lost[ticket]["status"] == "lost" and lost[ticket]["asleep"] == NIGHT
    # 不经过消息的没有时刻，三样都空着，不替它编。
    assert [lost["unknown"][name] for name in ("started", "seconds", "asleep")] == [None, None, None]


async def test_a_beginning_heard_only_after_waking_still_counts_the_sleep() -> None:
    # 睡前打下的“开始”，醒来以后排在对钟的后面才处理到：不等它结束，跑着的时候耗时就是对的。
    clock = Clockwork()
    async with puppet_kernel("7", sleeps=Sleeps(clock)) as puppet:
        ticket = str(await puppet.handle.submit("x"))
        began = clock.runs(1)
        clock.moves(NIGHT)
        clock.runs(0.5)
        await puppet.wakes()
        await puppet.hears(CellRunning(ticket, 1, at=began))
        assert (await state(puppet.handle))["cell"]["asleep"] == NIGHT


async def test_a_watch_registered_after_the_sleep_began_when_the_work_did() -> None:
    clock = Clockwork()
    async with puppet_kernel("7", sleeps=Sleeps(clock)) as puppet:
        began = clock.runs(1)
        clock.runs(20)
        clock.moves(NIGHT)
        # 05:05 起的作业，睡醒才交给监视：跟着它的一方只知道它跑了 56 秒。
        await puppet.hears(WatchStarted("%61", None, False, at=clock.runs(36), elapsed=56))
        watch = (await state(puppet.handle))["watches"]["%61"]
        assert (watch["started"], watch["asleep"]) == (began, NIGHT)


async def test_a_daemon_notices_a_sleep_and_every_kernel_hears_of_it(
    idle_kernel: KernelFactory, gate: GateFactory, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    # 真的睡不了：让守护者的单调钟慢一小时，两只钟的差就和睡过一小时一样。格子的时刻仍是 kernel 打下的真时刻。
    caplog.set_level(logging.INFO)
    really, behind, checked = clocks.read, 0.0, anyio.Event()

    def read() -> clocks.Reading:
        checked.set()
        reading = really()
        return clocks.Reading(reading.wall, reading.ticks - behind)

    monkeypatch.setattr(clocks, "read", read)
    async with idle_kernel() as build:
        held = gate()
        await build.submit(held.holds)
        await becomes(build, lambda state: state["cell"]["status"] == "running")
        # 这一格开始以后守护者对过一次钟，才睡着：这一觉就确定在它开始以后。
        checked = anyio.Event()
        with anyio.fail_after(20):
            await checked.wait()
        behind = 3600.0
        woken: dict[str, Any] = await becomes(build, lambda state: state["cell"]["asleep"] > 0)
        held.open()
        await becomes(build, loommux.is_idle)
    assert woken["cell"]["status"] == "running" and woken["cell"]["asleep"] == pytest.approx(3600, abs=1)
    [slept] = [fields for _, fields in written(caplog, "host.slept")]
    # 睡的是整台电脑，不写是哪台 kernel。
    assert set(slept) == {"started", "asleep"} and slept["asleep"] == pytest.approx(3600, abs=1)
    [finished] = [fields for _, fields in written(caplog, "cell.finished")]
    assert finished["asleep"] == slept["asleep"] and finished["started"] == logs.moment(woken["cell"]["started"])
