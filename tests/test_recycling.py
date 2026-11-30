"""自动回收：回收器怎样照看板与存下来的筛选收，看板的 select 怎样挑（docs/explanation/design.rst 的“最后操作与回收”）。

合不合筛选的规则在 tests/test_selection.py 用固定时间测；这里在本地 Runtime 里对着几个没有进程的 kernel 对象跑，时钟拨快，
不真等那么多分钟。
"""

from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from functools import partial
from pathlib import Path
from typing import Any

import anyio
import pytest
from hypermorph import ObjectHandle, PythonClient, Runtime

from kernel_wait.application import Daemon, TimelessPolicyError
from kernel_wait.board import Board, summary_of
from kernel_wait.events import CellRunning, WatchStarted
from kernel_wait.kernel import Kernel, wall_clock
from kernel_wait.names import BOARD_ID, DAEMON_ID
from kernel_wait.recycling import _recycle, recycle_idle
from kernel_wait.selection import Filter

pytestmark = pytest.mark.anyio

HISTORY = Path("/nonexistent/history.sqlite")


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@asynccontextmanager
async def keeper(recycle_when: Filter | None) -> AsyncIterator[tuple[Runtime, dict[str, Kernel], PythonClient]]:
    """看板、daemon 与三个没有进程的 kernel：idle 什么都不跑，busy 在执行一格，watching 有一个运行中的监视。"""

    async with Runtime() as runtime, runtime.object_group() as objects, PythonClient.local(runtime) as client:
        board = objects.open(BOARD_ID, Board())
        objects.open(DAEMON_ID, Daemon(python="python", startup=[], open_kernel=lambda name, cwd: None, recycle_when=recycle_when))
        kernels: dict[str, Kernel] = {}
        for name in ("idle", "busy", "watching"):
            kernels[name] = objects.open(name, Kernel(cwd="/work"))
            runtime.attach(runtime.views(name, summary_of), into=partial(board._see, name), on_complete=partial(board._gone, name))
            await runtime.submit(kernels[name]._ready, 1, 4242, HISTORY)
        ticket = await runtime.submit(kernels["busy"].submit, "await forever()")
        await runtime.submit(kernels["busy"]._accept, 1, CellRunning(str(ticket), 1))
        await runtime.submit(kernels["watching"]._accept, 1, WatchStarted("crawl", None, False))
        yield runtime, kernels, client


async def statuses(client: PythonClient) -> dict[str, str]:
    handles: dict[str, ObjectHandle[Any]] = {name: await client.get(name) for name in ("idle", "busy", "watching")}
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


async def test_the_policy_recycles_an_idle_kernel_past_its_limit_and_spares_running_work() -> None:
    async with keeper(Filter(idle_minutes=60, running="exclude")) as (runtime, _kernels, client), anyio.create_task_group() as tasks:
        tasks.start_soon(partial(recycle_idle, runtime, board=BOARD_ID, daemon=DAEMON_ID, now=later(120)))
        await recycled(client, "idle")
        await anyio.sleep(0.2)
        assert await statuses(client) == {"idle": "stopping", "busy": "busy", "watching": "idle"}
        tasks.cancel_scope.cancel()


async def test_a_policy_that_includes_running_ones_recycles_them_too() -> None:
    # 一个永不结束的监视、一格死循环，正是最像领了忘了收的；筛选说也收，它们就照收。
    async with keeper(Filter(idle_minutes=60, running="include")) as (runtime, _kernels, client), anyio.create_task_group() as tasks:
        tasks.start_soon(partial(recycle_idle, runtime, board=BOARD_ID, daemon=DAEMON_ID, now=later(120)))
        for name in ("idle", "busy", "watching"):
            await recycled(client, name)
        tasks.cancel_scope.cancel()


async def test_nothing_is_recycled_while_the_policy_is_off_or_the_limit_is_not_reached_and_setting_it_takes_effect() -> None:
    async with keeper(None) as (runtime, _kernels, client), anyio.create_task_group() as tasks:
        tasks.start_soon(partial(recycle_idle, runtime, board=BOARD_ID, daemon=DAEMON_ID, now=later(30)))
        await anyio.sleep(0.2)
        assert (await statuses(client))["idle"] == "idle"

        daemon = await client.get(DAEMON_ID)
        await daemon.set_recycle_when(Filter(idle_minutes=60, running="exclude"))
        await anyio.sleep(0.2)
        assert (await statuses(client))["idle"] == "idle", "最后操作才过了 30 分钟"

        await daemon.set_recycle_when(Filter(idle_minutes=20, running="exclude"))
        await recycled(client, "idle")
        tasks.cancel_scope.cancel()


async def test_a_policy_without_time_is_refused() -> None:
    # 没有时间的筛选，每个 kernel 一申请就合上：存成策略就是一开就收。手动挑时可以这样写，存不成策略。
    async with keeper(None) as (_runtime, _kernels, client):
        daemon = await client.get(DAEMON_ID)
        with pytest.raises(TimelessPolicyError):
            await daemon.set_recycle_when(Filter(idle_minutes=None, running="exclude"))
        assert (await daemon.snapshot())["recycle_when"] is None
        await daemon.set_recycle_when(Filter(idle_minutes=5, running="only"))
        await daemon.set_recycle_when()
        assert (await daemon.snapshot())["recycle_when"] is None
    with pytest.raises(TimelessPolicyError):
        Daemon(python="python", startup=[], open_kernel=lambda name, cwd: None, recycle_when=Filter(idle_minutes=None, running="include"))


async def test_the_board_selects_with_the_same_rule() -> None:
    async with keeper(None) as (_runtime, _kernels, client):
        board = await client.get(BOARD_ID)
        picks = await board.select(Filter(idle_minutes=None, running="only"))
        assert sorted(pick["name"] for pick in picks) == ["busy", "watching"]
        assert sorted(pick["name"] for pick in await board.select(Filter(idle_minutes=None, running="exclude"))) == ["idle"]
        # 刚申请：最后操作就是此刻，不到一分钟。
        assert await board.select(Filter(idle_minutes=1, running="include")) == []
        snapshot = await board.snapshot()
        assert all(pick["touched"] == snapshot["kernels"][pick["name"]]["touched"] for pick in picks)


async def test_a_refused_recycle_is_dropped() -> None:
    """回收器看到的是片刻之前的样子：这期间有人操作过，kernel 拒绝，回收器放下，不抛出。"""

    async with keeper(None) as (runtime, kernels, client):
        seen = (await runtime.snapshot("idle"))["touched"]
        await runtime.submit(kernels["idle"].look, "progress")
        await _recycle(client, "idle", seen)
        await _recycle(client, "gone", seen)
        assert (await statuses(client))["idle"] == "idle"
