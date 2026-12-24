"""守护者的装配：宿主持有的应用 :func:`daemon`，打开 daemon、看板、在场簿与每个 kernel 对象，接上监督、读数与回收器。

守护者的每一样各住一个文件：daemon 对象（``daemon_object.py``）、kernel 对象（``kernel.py``）、每个 kernel 的监督
（``supervision.py``）、kernel 用的那一份代码（``code.py``）、看板与它的读数（``board.py``、``readings.py``）、自动回收（``recycling.py``）、
在场簿（``presence.py``）、电脑睡过的每一觉（``sleeps.py``）。
这里只把它们接起来，并定下收尾的先后：宿主交进来的服务（MCP 门）先结束，不再受理申请，再收 kernel。

守护者是 Hypermorph 的宿主持有的应用：IPython 里交给 ``Workbench.enter``，进程里交给 ``RuntimeServer`` 的
``application``（``__main__``）。它按号拉起与收掉 kernel，每个 kernel 是 Runtime 里的一个对象；没有任何东西落盘，
退出时收掉它拉起的全部 kernel。

模块不叫 ``daemon``：Python 导入子模块时把它设成父包的同名属性，公开的应用 ``loommux.daemon`` 会被换成模块
（:ref:`守护者是一个宿主持有的应用`）。

见 :ref:`MCP 那扇门：管自己的 kernel，会话记得默认`、:ref:`判据只取决于被测的树`、:ref:`监督看已经提交的状态`、:ref:`收掉以前先道别`。
"""

from __future__ import annotations

import contextlib
import logging
import sys
import tempfile
from collections.abc import AsyncIterator, Callable, Mapping, Sequence
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from functools import partial
from os import PathLike
from pathlib import Path
from typing import Protocol

import anyio
from hypermorph import ObjectGroup, ObjectNotFoundError, Runtime

from loommux.contract import logs
from loommux.contract.names import BOARD_ID, DAEMON_ID, PRESENCE_ID
from loommux.contract.refusals import NoParentError
from loommux.keeper.daemon_object import Daemon, checked_policy
from loommux.keeper.housekeeping.board import Board, summary_of
from loommux.keeper.housekeeping.presence import Presence
from loommux.keeper.housekeeping.readings import BOARD_SECONDS, Lives, rounds
from loommux.keeper.housekeeping.recycling import recycle_idle
from loommux.keeper.housekeeping.selection import Filter, Group
from loommux.keeper.kernel_object.kernel import Kernel
from loommux.keeper.kernel_object.sleeps import Sleeps
from loommux.keeper.life.code import keep
from loommux.keeper.life.process import Provisions, try_out
from loommux.keeper.life.supervision import keep_time, let_everyone_leave, spot
from loommux.platforms.keeper import enclosure

_log = logging.getLogger(__name__)


class Serving(Protocol):
    """守护者收尾之前要先结束的那一段服务；宿主交进来（MCP 门是一个）。守护者只进入、退出它，不认得门。"""

    def serving(self, runtime: Runtime) -> AbstractAsyncContextManager[None]: ...


@asynccontextmanager
async def daemon(
    runtime: Runtime,
    request_stop: Callable[[], None],
    *,
    startup: Sequence[str | PathLike[str]] = (),
    recycle_when: Mapping[Group, Filter] | None = None,
    url: str | None = None,
    mcp: Serving | None = None,
    board_seconds: float = BOARD_SECONDS,
    boundary: str | None = None,
) -> AsyncIterator[Daemon]:
    """守护者：在宿主的 Runtime 里打开 daemon 对象并交出它；退出时回收它拉起的全部 kernel，等它们收完尾，不听劝的至多约 4 秒。

    退出途中被取消，就是催它快走：不再等，直接收掉。

    :param runtime: 宿主的 Runtime。
    :param request_stop: 宿主交给应用、请自己退场的函数；守护者不自己退场，不用它。
    :param startup: 开机文件（.py 或 .ipy），每个 kernel 开机与重启时依次执行；用 functools.partial 绑定。
    :param recycle_when: 自动回收的初值：组（``"declared"``、``"undeclared"``）到存下来的筛选（``loommux.keeper.housekeeping.selection.Filter``），
        每条必须写时间；没写的组不自动收，None 是全关。运行中用 daemon 对象的 ``set_recycle_when`` 改。
    :raises TimelessPolicyError: ``recycle_when`` 里有一条没有时间。
    :raises AwayUndeclaredError: 给没声明的一组写了离开多久。
    :param url: kernel 连回守护者的地址，宿主开的那扇门：拉起每一生时写进它的环境，kernel 里的 ``Kernels`` 连它。
        None 时 kernel 里用不了 ``Kernels``。``loommux serve`` 交它自己的地址；IPython 里先开门，再绑 ``door.address``。
    :param mcp: 挂在门上的 MCP 门，与交给 ``create_app`` 的是同一个对象。守护者在打开自己的对象以后进入它的会话管理，
        收 kernel 之前退出：各个会话先结束，松开它们的按住。
    :param board_seconds: 看板读一轮边界的间隔。默认的 2 秒是给看的人的节奏；测试等读数时给短的，规则测试不跟着
        面向人的节奏走。
    :param boundary: 每一生的边界，名字同配置里的 ``boundary``：None 取这个操作系统的第一种（Linux 上是 ``systemd_scope``，systemd 用户实例的
        scope），没有 systemd 用户实例的 Linux 给 ``process_tree``。这里不核对它开不开得起来：开不起来时 kernel 以“没能启动”结束，原因是
        那个工具的原话。
    :raises ValueError: 这台机器上没有这一种边界。
    """

    files = [str(await anyio.Path(path).resolve()) for path in startup]
    checked_policy(recycle_when)
    boundary_kind, _ = enclosure(boundary)
    for group, rule in (recycle_when or {}).items():
        logs.event(_log, "recycle.policy", group=group, filter=rule)
    lives: Lives = {}
    # 收尾时开着几台：每台的监督停下时从 lives 里摘掉自己，收完再数就是零。
    closing = 0
    with tempfile.TemporaryDirectory(prefix="loommux-") as sockets:
        # 先留代码，再打开对象：申请得到 kernel 时，它要从的那一份已经在了。
        provisions = Provisions(startup=files, url=url, boundary=boundary_kind, code=await keep(Path(sockets)))
        async with runtime.object_group() as objects, anyio.create_task_group() as tasks:
            sleeps = Sleeps()
            tasks.start_soon(keep_time, runtime, objects, sleeps, name="loommux clocks")
            board = objects.open(BOARD_ID, Board())
            runtime.attach(rounds(lives, board_seconds), into=board._record)
            presence = objects.open(PRESENCE_ID, Presence(is_kernel=partial(_is_kernel, objects)))
            # 目录变了就叫在场簿看一眼：结束了的那一生的声明随之删去。看板投影在场簿，行上带这一家的在场。
            runtime.attach(runtime.directory(), into=presence._directory)
            runtime.attach(runtime.views(PRESENCE_ID, lambda state: state["kernels"]), into=board._present)

            def open_kernel(identity: str, cwd: str, description: str) -> None:
                # 在 create 的事务里调用：打开对象与接线都随提交生效，事务回滚时什么都不留下。进程由监督在事务外拉起：
                # 守护者在目录里看见这个对象，才为它起监督。
                objects.open(
                    identity,
                    Kernel(identity=identity, cwd=cwd, description=description, describe=partial(_description, objects), sleeps=sleeps),
                )
                # 看板看着这个 kernel 对象：投影随提交开始消费，对象结束时耗尽，行随之删去。
                runtime.attach(
                    runtime.views(identity, summary_of), into=partial(board._see, identity), on_complete=partial(board._gone, identity)
                )

            tasks.start_soon(spot, runtime, objects, lives, provisions, Path(sockets), tasks, name="loommux directory")
            keeper = objects.open(
                DAEMON_ID,
                Daemon(
                    python=sys.executable,
                    boundary=boundary_kind,
                    code=provisions.code.said,
                    refresh=partial(provisions.code.refresh, partial(try_out, provisions, Path(sockets))),
                    startup=files,
                    open_kernel=open_kernel,
                    check_parent=partial(_check_parent, objects),
                    recycle_when=recycle_when,
                    url=url,
                ),
            )
            # 回收器看 daemon 对象的策略，所以在它打开以后起。
            tasks.start_soon(partial(recycle_idle, runtime, board=BOARD_ID, daemon=DAEMON_ID), name="loommux recycling")
            try:
                async with contextlib.nullcontext() if mcp is None else mcp.serving(runtime):
                    yield keeper
            finally:
                closing = len(lives)
                logs.event(_log, "daemon.stopping")
                keeper._refuse_from_now_on()
                try:
                    # 第二次停下的请求，宿主照它取消这里：还在道别的监督随下一句取消，各自直接收掉手上那一生。
                    await let_everyone_leave(runtime, objects)
                finally:
                    tasks.cancel_scope.cancel()
        # 对象组与任务组都退出了：每一台 kernel 的监督已经停下它的进程。
        logs.event(_log, "daemon.stopped", kernels=closing)


def _check_parent(objects: ObjectGroup, parent: str) -> None:
    """要放进的那个组此刻开着、是 kernel、不在回收；不然拒收。

    读的是另一个对象此刻的样子，不在它的锁里：父 kernel 恰好在这时开始回收，孩子照样开出来，守护者看下一份目录时
    看见它没有父亲，随之收掉（``_orphans``）。

    :raises NoParentError: 没有这个号的 kernel，或它正在回收。
    """

    try:
        holder = objects.get(parent, as_type=Kernel)
    except (ObjectNotFoundError, TypeError):
        raise NoParentError(f"没有号为 {parent} 的 kernel，放不进它的组") from None
    if holder.status == "stopping":
        raise NoParentError(f"{parent} 正在回收，放不进它的组")


def _description(objects: ObjectGroup, identity: str) -> str | None:
    """这个号的 kernel 此刻的描述；没有这个号、或它不是 kernel 时为 None。读别的对象，不在它的锁里，同 ``_check_parent``。"""

    try:
        return objects.get(identity, as_type=Kernel).description
    except (ObjectNotFoundError, TypeError):
        return None


def _is_kernel(objects: ObjectGroup, identity: str) -> bool:
    """这个号此刻是开着、不在回收的 kernel。

    在场簿在命令里同步地问它：刚申请的 kernel 马上就认得，不等目录传到。读的是另一个对象此刻的样子，不在它的锁里，
    与 ``_check_parent`` 一样。号不再发给别人，所以不必问是哪一生。"""

    try:
        kernel = objects.get(identity, as_type=Kernel)
    except (ObjectNotFoundError, TypeError):
        return False
    return kernel.status != "stopping"
