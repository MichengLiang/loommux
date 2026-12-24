"""电脑睡过一觉，从守护者记下到读的人看见：醒来那一页与请求那一行（:ref:`时刻用墙上的钟，时长不算睡着的那一段`）。

记在哪一格上，在 ``tests/keeper/kernel_object/test_sleeps.py``；页上的写法，在 ``tests/observer/test_page.py``。
"""

import logging

import pytest
from becoming import waits_then
from clockwork import Clockwork
from logbook import requests
from puppets import puppet_kernel, state

import loommux
from loommux.contract import clocks, logs
from loommux.contract.events import CellRunning, WatchStarted
from loommux.keeper.kernel_object.sleeps import Sleeps


async def test_the_page_after_waking_counts_only_the_time_worked() -> None:
    clock = Clockwork()
    async with puppet_kernel(sleeps=Sleeps(clock)) as puppet:
        ticket = str(await puppet.handle.submit("x"))
        await puppet.hears(CellRunning(ticket, 1, at=clock.wall))
        clock.runs(100)
        clock.moves(5401.6)
        await puppet.wakes()
        # 睡前起的作业，睡醒才交给监视：跟着它的一方只知道它跑了 56 秒。
        await puppet.hears(WatchStarted("%61", ticket, False, at=clock.wall, elapsed=56))
        page = loommux.Wakeup("overdue", await state(puppet.handle), ticket=ticket, watches=("%61",), at=clock.wall)
    assert [line.split(" · ")[:3] for line in repr(page).splitlines()[:2]] == [
        ["Out[1]", "100.0 s", "还在跑"],
        ["watch %61", "56.0 s", "还在跑"],
    ]


async def test_a_request_across_a_sleep_says_how_long_its_caller_really_waited(
    caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    # 睡着的那一夜没有人在等：停住三秒，睡着的另写。观察者可能在别的进程里，两只钟是它自己读的。
    caplog.set_level(logging.INFO)
    clock = Clockwork()
    monkeypatch.setattr(clocks, "read", clock)

    async def a_night_passes() -> None:
        clock.runs(3)
        clock.moves(5401.6)
        await puppet.died("没了")

    async with puppet_kernel("7") as puppet:
        began = clock.wall
        await waits_then(lambda: loommux.wait(puppet.handle, lambda state: state["status"] == "dead", done_within=20), a_night_passes)
    [(name, fields)] = requests(caplog)
    assert name == "wait.request"
    assert (fields["started"], fields["seconds"], fields["asleep"]) == (logs.moment(began), 3.0, 5401.6)
