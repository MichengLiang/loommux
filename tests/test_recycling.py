"""自动回收：回收器怎样照看板与存下来的筛选收，看板的 select 怎样挑（:ref:`最后操作与回收`）。

合不合筛选的规则在 tests/test_selection.py 用固定时间测；这里在本地 Runtime 里对着几个没有进程的 kernel 对象跑，时钟拨快，
不真等那么多分钟。

断言“别的没收”之前，先等“回收器已经判过了”：回收器、看板与策略都是这个进程里的任务，``anyio.wait_all_tasks_blocked()``
返回时它们都停在等的地方，回收器已经照它看到的看板与策略走完了一轮（:ref:`判据只取决于被测的树`）。

见 :ref:`在场：有人一直踩，就别收`。

证明的规格：:ref:`自动回收 <对象 daemon::自动回收>`、:ref:`对象 presence`。
"""

import logging
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from functools import partial
from pathlib import Path
from typing import Any

import anyio
import pytest
from hypermorph import ObjectHandle, PublicValueError, PythonClient, Runtime

from loommux.contract.events import CellRunning, WatchStarted
from loommux.contract.names import BOARD_ID, DAEMON_ID, PRESENCE_ID
from loommux.contract.refusals import AwayUndeclaredError, NotAKernelError, TimelessPolicyError
from loommux.keeper.application import _is_kernel
from loommux.keeper.board import Board, summary_of
from loommux.keeper.daemon_object import Daemon, checked_policy
from loommux.keeper.kernel import Kernel
from loommux.keeper.presence import Arrived, Left, Presence
from loommux.keeper.recycling import _recycle, recycle_idle
from loommux.keeper.selection import Filter, Group
from loommux.keeper.state import wall_clock
from loommux.keeper.supervision import _follow_parent

HISTORY = Path("/nonexistent/history.sqlite")
# 三台没有进程的 kernel 的号，名字说它们各自的样子。
IDLE, BUSY, WATCHING = "1", "2", "3"


@asynccontextmanager
async def keeper(recycle_when: dict[Group, Filter] | None) -> AsyncIterator[tuple[Runtime, dict[str, Kernel], PythonClient]]:
    """看板、daemon、在场簿与三个没有进程的 kernel：IDLE 什么都不跑，BUSY 在执行一格，WATCHING 有一个运行中的监视。"""

    async with Runtime() as runtime, runtime.object_group() as objects, PythonClient.local(runtime) as client:
        board = objects.open(BOARD_ID, Board())
        presence = objects.open(PRESENCE_ID, Presence(is_kernel=partial(_is_kernel, objects)))
        runtime.attach(runtime.views(PRESENCE_ID, lambda state: state["kernels"]), into=board._present)
        objects.open(
            DAEMON_ID,
            Daemon(
                python="python",
                startup=[],
                open_kernel=lambda identity, cwd, description: None,
                check_parent=lambda parent: None,
                recycle_when=recycle_when,
            ),
        )
        kernels: dict[str, Kernel] = {}
        for identity in (IDLE, BUSY, WATCHING):
            kernels[identity] = objects.open(identity, Kernel(identity=identity, cwd="/work", description="测试"))
            runtime.attach(
                runtime.views(identity, summary_of), into=partial(board._see, identity), on_complete=partial(board._gone, identity)
            )
            await runtime.submit(kernels[identity]._ready, 1, 4242, HISTORY, ("3.13", "9.0"), None)
        ticket = (await runtime.submit(kernels[BUSY].submit, "await forever()")).value
        await runtime.submit(kernels[BUSY]._accept, 1, CellRunning(ticket, 1))
        await runtime.submit(kernels[WATCHING]._accept, 1, WatchStarted("crawl", None, False))
        yield runtime, kernels, client


async def statuses(client: PythonClient) -> dict[str, str]:
    handles: dict[str, ObjectHandle[Any]] = {name: await client.get(name) for name in (IDLE, BUSY, WATCHING)}
    return {name: (await handle.snapshot())["status"] for name, handle in handles.items()}


async def recycled(client: PythonClient, name: str) -> None:
    """等到这个 kernel 进入回收中。"""

    handle = await client.get(name)
    with anyio.fail_after(5):
        async with handle.observe() as states:
            async for state in states:
                if state["status"] == "stopping":
                    return


def later(minutes: float) -> Callable[[], datetime]:
    return lambda: wall_clock() + timedelta(minutes=minutes)


def _events(caplog: pytest.LogCaptureFixture, *names: str) -> list[tuple[str, dict[str, Any]]]:
    return [(record.event, record.fields) for record in caplog.records if getattr(record, "event", None) in names]  # pyright: ignore[reportAttributeAccessIssue]


async def test_the_policy_recycles_an_idle_kernel_past_its_limit_and_spares_running_work(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO)
    async with (
        keeper({"undeclared": Filter(idle_minutes=60, away_minutes=None, running="exclude")}) as (runtime, _kernels, client),
        anyio.create_task_group() as tasks,
    ):
        tasks.start_soon(partial(recycle_idle, runtime, board=BOARD_ID, daemon=DAEMON_ID, now=later(120)))
        await recycled(client, IDLE)
        await anyio.wait_all_tasks_blocked()
        assert await statuses(client) == {IDLE: "stopping", BUSY: "busy", WATCHING: "idle"}
        tasks.cancel_scope.cancel()
    # 日志里先是为什么收（命中哪一组的哪条筛选），再是收了什么，门是自动回收。
    rule = {"idle_minutes": 60, "away_minutes": None, "running": "exclude"}
    assert _events(caplog, "recycle.auto", "kernel.recycled") == [
        ("recycle.auto", {"kernel": IDLE, "door": "auto", "group": "undeclared", "filter": rule}),
        ("kernel.recycled", {"kernel": IDLE, "door": "auto"}),
    ]


async def test_a_policy_that_includes_running_ones_recycles_them_too() -> None:
    # 一个永不结束的监视、一格死循环，正是最像领了忘了收的；筛选说也收，它们就照收。
    async with (
        keeper({"undeclared": Filter(idle_minutes=60, away_minutes=None, running="include")}) as (runtime, _kernels, client),
        anyio.create_task_group() as tasks,
    ):
        tasks.start_soon(partial(recycle_idle, runtime, board=BOARD_ID, daemon=DAEMON_ID, now=later(120)))
        for name in (IDLE, BUSY, WATCHING):
            await recycled(client, name)
        tasks.cancel_scope.cancel()


async def test_nothing_is_recycled_while_the_policy_is_off_or_the_limit_is_not_reached_and_setting_it_takes_effect() -> None:
    async with keeper(None) as (runtime, _kernels, client), anyio.create_task_group() as tasks:
        tasks.start_soon(partial(recycle_idle, runtime, board=BOARD_ID, daemon=DAEMON_ID, now=later(30)))
        await anyio.wait_all_tasks_blocked()
        assert (await statuses(client))[IDLE] == "idle"

        daemon = await client.get(DAEMON_ID)
        await daemon.set_recycle_when("undeclared", Filter(idle_minutes=60, away_minutes=None, running="exclude"))
        # 回收器看到了新的策略、照它算过：策略的投影也是这个进程里的任务。
        await anyio.wait_all_tasks_blocked()
        assert (await statuses(client))[IDLE] == "idle", "最后操作才过了 30 分钟"

        await daemon.set_recycle_when("undeclared", Filter(idle_minutes=20, away_minutes=None, running="exclude"))
        await recycled(client, IDLE)
        tasks.cancel_scope.cancel()


async def test_a_policy_without_time_is_refused() -> None:
    # 没有时间的筛选，每个 kernel 一申请就合上：存成策略就是一开就收。手动挑时可以这样写，存不成策略。
    async with keeper(None) as (_runtime, _kernels, client):
        daemon = await client.get(DAEMON_ID)
        with pytest.raises(TimelessPolicyError):
            await daemon.set_recycle_when("undeclared", Filter(idle_minutes=None, away_minutes=None, running="exclude"))
        with pytest.raises(TimelessPolicyError):
            await daemon.set_recycle_when("declared", Filter(idle_minutes=None, away_minutes=None, running="exclude"))
        # 离开只对有声明的一组有意义。
        with pytest.raises(AwayUndeclaredError):
            await daemon.set_recycle_when("undeclared", Filter(idle_minutes=60, away_minutes=30, running="exclude"))
        assert (await daemon.snapshot())["recycle_when"] == {}
        # 每组一条，各设各的、各关各的。
        await daemon.set_recycle_when("undeclared", Filter(idle_minutes=5, away_minutes=None, running="only"))
        await daemon.set_recycle_when("declared", Filter(idle_minutes=None, away_minutes=30, running="exclude"))
        await daemon.set_recycle_when("undeclared")
        assert (await daemon.snapshot())["recycle_when"] == {"declared": {"idle_minutes": None, "away_minutes": 30, "running": "exclude"}}
    with pytest.raises(TimelessPolicyError):
        Daemon(
            python="python",
            startup=[],
            open_kernel=lambda identity, cwd, description: None,
            check_parent=lambda parent: None,
            recycle_when={"undeclared": Filter(idle_minutes=None, away_minutes=None, running="include")},
        )


async def test_minutes_beyond_a_year_are_refused_before_they_overflow() -> None:
    # 到期的那一刻装不进 datetime，回收器抛错，守护者随之退出：存不下来才算守住。
    huge = Filter(idle_minutes=99_999_999_999, away_minutes=None, running="exclude")
    async with keeper(None) as (_runtime, _kernels, client):
        daemon = await client.get(DAEMON_ID)
        board = await client.get(BOARD_ID)
        with pytest.raises(PublicValueError):
            await daemon.set_recycle_when("undeclared", huge)
        with pytest.raises(PublicValueError):
            await board.select("undeclared", huge)
        year = Filter(idle_minutes=365 * 24 * 60, away_minutes=None, running="exclude")
        await daemon.set_recycle_when("undeclared", year)
        assert await board.select("undeclared", year) == []
    with pytest.raises(ValueError, match="less than or equal to"):
        checked_policy({"undeclared": huge})


async def test_minutes_below_one_are_refused_on_every_path() -> None:
    # 0 分钟写了时间，“要写时间”那一条拦不住它，存成策略同样是一开就收。经客户端的照 Filter 的声明拒，托管时直接构造的也拒。
    async with keeper(None) as (_runtime, _kernels, client):
        daemon = await client.get(DAEMON_ID)
        board = await client.get(BOARD_ID)
        with pytest.raises(PublicValueError):
            await daemon.set_recycle_when("undeclared", Filter(idle_minutes=0, away_minutes=None, running="exclude"))
        with pytest.raises(PublicValueError):
            await daemon.set_recycle_when("declared", Filter(idle_minutes=None, away_minutes=-5, running="exclude"))
        with pytest.raises(PublicValueError):
            await board.select("undeclared", Filter(idle_minutes=0, away_minutes=None, running="exclude"))
        assert (await daemon.snapshot())["recycle_when"] == {}
    with pytest.raises(ValueError, match="greater than or equal to 1"):
        Daemon(
            python="python",
            startup=[],
            open_kernel=lambda identity, cwd, description: None,
            check_parent=lambda parent: None,
            recycle_when={"undeclared": Filter(idle_minutes=0, away_minutes=None, running="exclude")},
        )


async def test_the_board_selects_with_the_same_rule() -> None:
    async with keeper(None) as (_runtime, _kernels, client):
        board = await client.get(BOARD_ID)
        picks = await board.select("undeclared", Filter(idle_minutes=None, away_minutes=None, running="only"))
        assert sorted(pick["kernel"] for pick in picks) == [BUSY, WATCHING]
        assert sorted(
            pick["kernel"] for pick in await board.select("undeclared", Filter(idle_minutes=None, away_minutes=None, running="exclude"))
        ) == [IDLE]
        # 刚申请：最后操作就是此刻，不到一分钟。
        assert await board.select("undeclared", Filter(idle_minutes=1, away_minutes=None, running="include")) == []
        assert await board.select("declared", Filter(idle_minutes=None, away_minutes=None, running="include")) == []
        snapshot = await board.snapshot()
        assert all(pick["touched"] == snapshot["kernels"][pick["kernel"]]["touched"] for pick in picks)


async def test_a_refused_recycle_is_dropped(caplog: pytest.LogCaptureFixture) -> None:
    """回收器看到的是片刻之前的样子：这期间有人操作过、它已经不在、或已经在回收，kernel 拒绝，回收器放下，不抛出。

    连带回收（父 kernel 那一生不在了）遇到“已经在回收”同样放下。两者都跑在守护者的任务组里，漏接一个就带倒整个守护者。
    放下的原因写进日志：复盘“为什么没被自动回收”看它。
    """

    caplog.set_level(logging.INFO)
    async with keeper(None) as (runtime, kernels, client):
        seen = (await runtime.snapshot(IDLE))["touched"]
        await runtime.submit(kernels[IDLE].look, "progress")
        await _recycle(client, IDLE, seen)
        await _recycle(client, "9", seen)
        assert (await statuses(client))[IDLE] == "idle"
        await runtime.submit(kernels[IDLE].recycle)
        await _recycle(client, IDLE, (await runtime.snapshot(IDLE))["touched"])
        await _follow_parent(runtime, kernels[IDLE], IDLE)
        assert (await statuses(client))[IDLE] == "stopping"
    assert [(fields["kernel"], fields["reason"]) for _, fields in _events(caplog, "recycle.skipped")] == [
        (IDLE, "operated_since"),
        ("9", "gone"),
        (IDLE, "recycling"),
    ]
    assert _events(caplog, "recycle.parent_gone") == [("recycle.parent_gone", {"kernel": IDLE, "door": "auto", "parent": None})]


async def board_row(client: PythonClient, name: str, predicate: Callable[[dict[str, Any]], bool]) -> dict[str, Any]:
    """等到看板上这一行合 predicate，交回它。"""

    board = await client.get(BOARD_ID)
    with anyio.fail_after(5):
        async with board.observe() as states:
            async for state in states:
                if (row := state["kernels"].get(name)) is not None and predicate(row):
                    return row
    raise AssertionError(name)


async def test_a_heartbeat_moves_a_household_into_the_declared_group() -> None:
    # 在场：点一下以后，这一行的 last_seen 有了，它就在有声明的一组。
    async with keeper(None) as (runtime, kernels, client):
        presence = await client.get(PRESENCE_ID)
        await presence.heartbeat(IDLE)
        row = await board_row(client, IDLE, lambda row: row["last_seen"] is not None)
        assert row["attendees"] == 0
        board = await client.get(BOARD_ID)
        assert [
            pick["kernel"] for pick in await board.select("declared", Filter(idle_minutes=None, away_minutes=None, running="exclude"))
        ] == [IDLE]
        assert IDLE not in {
            pick["kernel"] for pick in await board.select("undeclared", Filter(idle_minutes=None, away_minutes=None, running="include"))
        }
        # 不是开着的 kernel：没有这一台、别的对象、正在回收的 kernel。拒收，在场簿一个字不改。
        await runtime.submit(kernels[WATCHING].recycle)
        before = (await presence.snapshot())["kernels"]
        for wrong in ("nobody", BOARD_ID, PRESENCE_ID, DAEMON_ID, WATCHING):
            with pytest.raises(NotAKernelError):
                await presence.heartbeat(wrong)
        assert (await presence.snapshot())["kernels"] == before


async def test_a_hold_counts_until_it_leaves_and_a_stale_token_is_ignored() -> None:
    async with keeper(None) as (runtime, _kernels, client):
        runtime.send(PRESENCE_ID, Arrived(IDLE, "t1"))
        runtime.send(PRESENCE_ID, Arrived(IDLE, "t2"))
        await board_row(client, IDLE, lambda row: row["attendees"] == 2)
        runtime.send(PRESENCE_ID, Left(IDLE, "t1"))
        runtime.send(PRESENCE_ID, Left(IDLE, "nobody's"))
        await board_row(client, IDLE, lambda row: row["attendees"] == 1)
        runtime.send(PRESENCE_ID, Left(IDLE, "t2"))
        await board_row(client, IDLE, lambda row: row["attendees"] == 0 and row["last_seen"] is not None)


async def test_the_away_policy_recycles_a_household_that_left_and_spares_one_still_holding() -> None:
    # IDLE 一家点过一下就走了；WATCHING 一家按住着：“离开 30 分钟”只收 IDLE，BUSY 从没声明过、不在这一组。
    policy: dict[Group, Filter] = {"declared": Filter(idle_minutes=None, away_minutes=30, running="include")}
    async with keeper(policy) as (runtime, _kernels, client), anyio.create_task_group() as tasks:
        presence = await client.get(PRESENCE_ID)
        await presence.heartbeat(IDLE)
        runtime.send(PRESENCE_ID, Arrived(WATCHING, "hold"))
        await board_row(client, WATCHING, lambda row: row["attendees"] == 1)
        await board_row(client, IDLE, lambda row: row["last_seen"] is not None)
        tasks.start_soon(partial(recycle_idle, runtime, board=BOARD_ID, daemon=DAEMON_ID, now=later(60)))
        await recycled(client, IDLE)
        await anyio.wait_all_tasks_blocked()
        assert await statuses(client) == {IDLE: "stopping", BUSY: "busy", WATCHING: "idle"}
        tasks.cancel_scope.cancel()
