"""自动回收：守护者里的一位客户端，照存下来的筛选（``daemon`` 的 ``recycle_when``，每组至多一条）用 ``recycle(seen=)`` 收。

它做的事和人在页面上做的一样，依据的规则也是同一份（``selection.py``）：看着看板与 ``daemon`` 的 ``recycle_when``，
每一组里合那一组筛选的用 kernel 对象的 ``recycle`` 去收，带上它看到的最后操作；被拒就放下，那是有人刚用过它，或者它已经在回收。
在场只是给管理员的信号，``seen`` 仍只核最后操作（:ref:`在场：有人一直踩，就别收`）。不另走
一条跳过守卫的路，也不轮询：只有时间会让一行自己合上，那一刻算得出，睡到最早的那一刻，看板的投影或策略一变就重算
（:ref:`最后操作与回收`）。
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Mapping
from contextlib import aclosing
from datetime import datetime

import anyio
from hypermorph import CommandUnavailableError, ObjectNotFoundError, PythonClient, Runtime

from loommux.contract import logs
from loommux.contract.refusals import OperatedSinceError
from loommux.keeper.housekeeping.selection import Filter, Group, Sight, due, group_of, sights_of, until_next
from loommux.keeper.kernel_object.state import wall_clock

_log = logging.getLogger(__name__)


class _Bell:
    """看板或策略变了就响一下。等的一方先取铃再算，算完等这一只：算的期间响过的不会漏。"""

    def __init__(self) -> None:
        self.event = anyio.Event()

    def ring(self) -> None:
        self.event.set()
        self.event = anyio.Event()


async def recycle_idle(runtime: Runtime, *, board: str, daemon: str, now: Callable[[], datetime] = wall_clock) -> None:
    """回收器：一直看着看板与策略，合上的收掉，直到被取消。

    :param runtime: 守护者的 Runtime。
    :param board: 看板对象的身份。
    :param daemon: ``daemon`` 对象的身份，策略在它的 ``recycle_when`` 上。
    :param now: 此刻的墙上时间；与最后操作是同一个钟。
    """

    sights: dict[str, Sight] = {}
    policy: Mapping[Group, Filter] = {}
    # 回收器按下的回收，经由它起的命令记下的事件都写着是自动回收。
    logs.DOOR.set("auto")
    bell = _Bell()
    # 交过的（号, 那一刻的最后操作）：被拒以后看板的投影还没跟上时，不对同一份所见一收再收。
    tried: set[tuple[str, datetime]] = set()

    async def follow_board() -> None:
        nonlocal sights
        async with aclosing(runtime.views(board, lambda state: sights_of(state["kernels"]))) as views:
            async for current in views:
                sights = current
                bell.ring()

    async def follow_policy() -> None:
        nonlocal policy
        async with aclosing(runtime.views(daemon, lambda state: state["recycle_when"])) as views:
            async for current in views:
                policy = current
                bell.ring()

    async with PythonClient.local(runtime) as client, anyio.create_task_group() as tasks:
        tasks.start_soon(follow_board)
        tasks.start_soon(follow_policy)
        while True:
            rung = bell.event
            moment = now()
            for pick in due(sights, policy, moment):
                if (pick["kernel"], pick["touched"]) not in tried:
                    tried.add((pick["kernel"], pick["touched"]))
                    group = group_of(sights[pick["kernel"]])
                    logs.event(_log, "recycle.auto", kernel=pick["kernel"], group=group, filter=policy[group])
                    await _recycle(client, pick["kernel"], pick["touched"])
            tried &= {(kernel, sight.touched) for kernel, sight in sights.items()}
            with anyio.move_on_after(until_next(sights, policy, moment)):
                await rung.wait()


async def _recycle(client: PythonClient, kernel: str, touched: datetime) -> None:
    """照人在页面上的做法收一个：带上看到的最后操作；被拒、已经不在都放下。"""

    try:
        handle = await client.get(kernel)
        await handle.recycle(seen=touched)
    except OperatedSinceError:
        logs.event(_log, "recycle.skipped", kernel=kernel, reason="operated_since")
    except CommandUnavailableError:
        logs.event(_log, "recycle.skipped", kernel=kernel, reason="recycling")
    except ObjectNotFoundError:
        logs.event(_log, "recycle.skipped", kernel=kernel, reason="gone")
