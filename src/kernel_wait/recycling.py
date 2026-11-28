"""自动回收：守护者里的一位客户端，最后操作超过时限、又不在跑的 kernel 照 ``recycle(seen=)`` 收掉。

它做的事和人在页面上做的一样：看着看板与 ``daemon`` 的 ``recycle_after``，到期的用 kernel 对象的 ``recycle`` 去收，带上
它看到的最后操作；被拒就放下，那是有人刚用过它，或者它已经在回收。不另走一条跳过守卫的路，也不轮询：每一行的最后操作
都看得到，到期时刻算得出，睡到最早的那一刻，看板的投影或策略一变就重算（``docs/explanation/design.rst`` 的“最后操作与
回收”）。
"""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping
from contextlib import aclosing
from datetime import datetime, timedelta
from typing import Any, NamedTuple

import anyio
from hypermorph import CommandUnavailableError, ObjectNotFoundError, PythonClient, Runtime

from kernel_wait.kernel import KernelStatus, OperatedSinceError, wall_clock


class Sight(NamedTuple):
    """回收器从看板一行里取的几项：最后操作、在不在跑、状态。读数不在其中：它两秒一变，不该惊动回收器。"""

    touched: datetime
    running: bool
    status: KernelStatus


def sights_of(board: Mapping[str, Any]) -> dict[str, Sight]:
    """看板状态的投影：每个 kernel 一份 :class:`Sight`。"""

    return {name: Sight(row["touched"], row["running"], row["status"]) for name, row in board["kernels"].items()}


def _eligible(sight: Sight) -> bool:
    # 在跑的不收；已经在回收的不必再收。“在跑”的规则在看板的投影里判，这里只读它。
    return not sight.running and sight.status != "stopping"


def due(sights: Mapping[str, Sight], minutes: int | None, now: datetime) -> list[tuple[str, datetime]]:
    """此刻到期的 kernel：（名字, 它的最后操作）。策略关（``minutes`` 为 None）时没有。"""

    if minutes is None:
        return []
    limit = timedelta(minutes=minutes)
    return [(name, sight.touched) for name, sight in sights.items() if _eligible(sight) and now - sight.touched >= limit]


def until_next(sights: Mapping[str, Sight], minutes: int | None, now: datetime) -> float:
    """离下一个到期还有几秒；没有会到期的（策略关、都在跑）时为无穷。已经到期的不算：它们由 :func:`due` 交出。"""

    if minutes is None:
        return math.inf
    limit = timedelta(minutes=minutes)
    ahead = [(sight.touched + limit - now).total_seconds() for sight in sights.values() if _eligible(sight)]
    return min((seconds for seconds in ahead if seconds > 0), default=math.inf)


class _Bell:
    """看板或策略变了就响一下。等的一方先取铃再算，算完等这一只：算的期间响过的不会漏。"""

    def __init__(self) -> None:
        self.event = anyio.Event()

    def ring(self) -> None:
        self.event.set()
        self.event = anyio.Event()


async def recycle_idle(runtime: Runtime, *, board: str, daemon: str, now: Callable[[], datetime] = wall_clock) -> None:
    """回收器：一直看着看板与策略，到期的收掉，直到被取消。

    :param runtime: 守护者的 Runtime。
    :param board: 看板对象的身份。
    :param daemon: ``daemon`` 对象的身份，策略在它的 ``recycle_after`` 上。
    :param now: 此刻的墙上时间；与最后操作是同一个钟。
    """

    sights: dict[str, Sight] = {}
    minutes: int | None = None
    bell = _Bell()
    # 交过的（名字, 那一刻的最后操作）：被拒以后看板的投影还没跟上时，不对同一份所见一收再收。
    tried: set[tuple[str, datetime]] = set()

    async def follow_board() -> None:
        nonlocal sights
        async with aclosing(runtime.views(board, sights_of)) as views:
            async for current in views:
                sights = current
                bell.ring()

    async def follow_policy() -> None:
        nonlocal minutes
        async with aclosing(runtime.views(daemon, lambda state: state["recycle_after"])) as views:
            async for current in views:
                minutes = current
                bell.ring()

    async with PythonClient.local(runtime) as client, anyio.create_task_group() as tasks:
        tasks.start_soon(follow_board)
        tasks.start_soon(follow_policy)
        while True:
            rung = bell.event
            moment = now()
            for name, touched in due(sights, minutes, moment):
                if (name, touched) not in tried:
                    tried.add((name, touched))
                    await _recycle(client, name, touched)
            tried &= {(name, sight.touched) for name, sight in sights.items()}
            with anyio.move_on_after(until_next(sights, minutes, moment)):
                await rung.wait()


async def _recycle(client: PythonClient, name: str, touched: datetime) -> None:
    """照人在页面上的做法收一个：带上看到的最后操作；被拒、已经不在都放下。"""

    try:
        handle = await client.get(name)
        await handle.recycle(seen=touched)
    except (OperatedSinceError, CommandUnavailableError, ObjectNotFoundError):
        pass
