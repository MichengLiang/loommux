"""守护者：托管它的应用 :func:`daemon`、``daemon`` 对象、每个 kernel 的监督与看板的读数；自动回收在 ``recycling.py``。

守护者是 Hypermorph 的宿主持有的应用：IPython 里交给 ``Workbench.enter``，进程里交给 ``RuntimeServer`` 的
``application``（``__main__``）。它按名字拉起与收掉 kernel，每个 kernel 是 Runtime 里的一个对象；没有任何东西落盘，
退出时收掉它拉起的全部 kernel。

模块不叫 ``daemon``：Python 导入子模块时把它设成父包的同名属性，公开的应用 ``kernel_wait.daemon`` 会被换成模块
（``docs/explanation/design.rst`` 的“守护者是一个宿主持有的应用”）。
"""

from __future__ import annotations

import math
import os
import sys
import tempfile
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping, Sequence
from contextlib import aclosing, asynccontextmanager
from dataclasses import dataclass
from functools import partial
from os import PathLike
from pathlib import Path
from typing import Annotated, Any

import anyio
import psutil
from annotated_types import MinLen
from anyio.abc import TaskGroup
from anyio.streams.memory import MemoryObjectReceiveStream, MemoryObjectSendStream
from hypermorph import (
    Description,
    DuplicateObjectError,
    LiveObject,
    ObjectGroup,
    ObjectLife,
    ObjectNotFoundError,
    Runtime,
    SourceTask,
    Title,
    modifies,
    state_field,
)

from kernel_wait.board import Board, Machine, Round, Usage, summary_of
from kernel_wait.events import Event
from kernel_wait.kernel import CellStatus, Kernel, KernelStatus, wall_clock
from kernel_wait.process import KernelProcess
from kernel_wait.reader import Translator, pump
from kernel_wait.recycling import recycle_idle
from kernel_wait.selection import Filter

DAEMON_ID = "daemon"
BOARD_ID = "board"

# 看板一轮的间隔：top 的刷新量级。一轮只是每一生读三个 cgroup 文件，很便宜。
BOARD_SECONDS = 2.0

_MIB = 1 << 20


@dataclass(frozen=True)
class _Life:
    """看板要读的一生：它的 cgroup 目录，以及它是第几次拉起。由监督记下，看板的来源只读它。"""

    launch: int
    cgroup: Path


# 名字到它此刻的那一生。监督在交回进程就绪之前记下、重启或回收之前摘掉；进程自己退出时留着：那一生派生的进程还在
# cgroup 里，看板照样读。读数的次数来自这里，不在事务外读 kernel 对象的属性：重启命令刚把 launch 加一时，cgroup 还是
# 旧的那一生，两样从同一处来才对得上（docs/explanation/design.rst 的“看板：守护者去问，大家来看”）。
type Lives = dict[str, _Life]


@dataclass(frozen=True)
class _Plan:
    """监督看的那几项：第几次拉起、进程的状态，以及最近一格、最近一眼各自的票号、状态与代码。"""

    launch: int
    status: KernelStatus
    cell: tuple[str, CellStatus, str] | None
    glance: tuple[str, CellStatus, str] | None


class NameTakenError(ValueError):
    """这个名字已经有一个对象在用。"""


class TimelessPolicyError(ValueError):
    """要存成自动回收的筛选没有时间：每个 kernel 一申请就合上它，存下来就是一开就收。"""


def _policy(condition: Filter | None) -> Filter | None:
    """存成自动回收的筛选必须有时间（docs/explanation/design.rst 的“最后操作与回收”）；手动挑时没有这一条，人看着结果才按。"""

    if condition is not None and condition["idle_minutes"] is None:
        raise TimelessPolicyError("自动回收的筛选要写最后操作超过多少分钟：没有时间，每个 kernel 一申请就合上，存下来就是一开就收")
    return condition


class Daemon(LiveObject):
    """守护者：申请 kernel 的地方。kernel 在 Runtime 的目录里，名字就是对象身份。"""

    public_errors = (NameTakenError, TimelessPolicyError)

    python: Annotated[str, Title("解释器"), Description("启动 kernel 的解释器，就是守护者自己的")] = ""
    startup: Annotated[list[str], Title("开机文件"), Description("每个 kernel 开机与重启时依次执行")] = state_field(default_factory=list)
    # 默认关：回收撤不回来，变量与这一生的历史随之没了（docs/explanation/design.rst 的“最后操作与回收”）。
    recycle_when: Annotated[
        Filter | None,
        Title("自动回收"),
        Description("存下来的筛选：合它的 kernel 由守护者收掉；空着是关"),
    ] = None
    # 门由宿主开，应用看不见它：地址由宿主交进来（docs/explanation/design.rst 的“kernel 里的 Kernels”）。
    url: Annotated[
        str | None,
        Title("地址"),
        Description("kernel 里的 Kernels 连回来的地址，拉起每一生时交给它；空着时 kernel 里用不了 Kernels"),
    ] = None

    def __init__(
        self,
        *,
        python: str,
        startup: list[str],
        open_kernel: Callable[[str, str], None],
        recycle_when: Filter | None = None,
        url: str | None = None,
    ) -> None:
        self.python = python
        self.startup = startup
        self.recycle_when = _policy(recycle_when)
        self.url = url
        self._open_kernel = open_kernel

    def create(self, name: Annotated[str, MinLen(1), Title("名字")], cwd: Annotated[str | None, Title("工作目录")] = None) -> None:
        """申请一个 kernel。

        当场打开身份为 name 的 kernel 对象（启动中），由监督拉起进程；进程起不来时它变成"没能启动"，原因写在它的 error 里。

        :param name: kernel 的名字，也是它的对象身份。
        :param cwd: kernel 的工作目录；省略时取守护者此刻的工作目录，相对路径按它解析。
        :raises NameTakenError: 名字已经被占用（包括 daemon 与 board）。
        """

        try:
            self._open_kernel(name, str(Path(cwd or os.getcwd()).resolve()))
        except DuplicateObjectError:
            raise NameTakenError(f"名字 {name} 已经在用") from None

    @modifies("recycle_when")
    def set_recycle_when(self, condition: Annotated[Filter | None, Title("筛选")] = None) -> None:
        """设定自动回收。

        把这个筛选存下来，合它的 kernel 由守护者收掉，与人在页面上照它挑出来、按下回收是同一件事；不给就是关。立即生效：
        回收器照新的筛选重算。

        :param condition: 最后操作超过多少分钟（必须写），在跑的不选、也选或只选；不给就是关。
        :raises TimelessPolicyError: 筛选没有时间：每个 kernel 一申请就合上，存下来就是一开就收。
        """

        self.recycle_when = _policy(condition)


@asynccontextmanager
async def daemon(
    runtime: Runtime,
    request_stop: Callable[[], None],
    *,
    startup: Sequence[str | PathLike[str]] = (),
    recycle_when: Filter | None = None,
    url: str | None = None,
) -> AsyncIterator[Daemon]:
    """守护者：在宿主的 Runtime 里打开 daemon 对象并交出它；退出时收掉它拉起的全部 kernel。

    :param runtime: 宿主的 Runtime。
    :param request_stop: 宿主交给应用、请自己退场的函数；守护者不自己退场，不用它。
    :param startup: 开机文件（.py 或 .ipy），每个 kernel 开机与重启时依次执行；用 functools.partial 绑定。
    :param recycle_when: 自动回收的初值：存下来的筛选（``kernel_wait.selection.Filter``），必须写时间；None 是关。运行中
        用 daemon 对象的 ``set_recycle_when`` 改。
    :raises TimelessPolicyError: ``recycle_when`` 没有时间。
    :param url: kernel 连回守护者的地址，宿主开的那扇门：拉起每一生时写进它的环境，kernel 里的 ``Kernels`` 连它。
        None 时 kernel 里用不了 ``Kernels``。``kernel-wait serve`` 交它自己的地址；IPython 里先开门，再绑 ``door.address``。
    """

    files = [str(await anyio.Path(path).resolve()) for path in startup]
    _policy(recycle_when)
    lives: Lives = {}
    with tempfile.TemporaryDirectory(prefix="kernel-wait-") as sockets:
        async with runtime.object_group() as objects, anyio.create_task_group() as tasks:
            board = objects.open(BOARD_ID, Board())
            runtime.attach(_rounds(lives), into=board._record)

            def open_kernel(name: str, cwd: str) -> None:
                # 在 create 的事务里调用：打开对象与接线都随提交生效，事务回滚时什么都不留下。进程由监督在事务外拉起：
                # 守护者在目录里看见这个对象，才为它起监督（docs/explanation/design.rst 的“监督看已经提交的状态”）。
                objects.open(name, Kernel(cwd=cwd))
                # 看板看着这个 kernel 对象：投影随提交开始消费，对象结束时耗尽，行随之删去。
                runtime.attach(runtime.views(name, summary_of), into=partial(board._see, name), on_complete=partial(board._gone, name))

            tasks.start_soon(_spot, runtime, objects, lives, files, url, Path(sockets), tasks, name="kernel-wait directory")
            keeper = objects.open(
                DAEMON_ID,
                Daemon(python=sys.executable, startup=files, open_kernel=open_kernel, recycle_when=recycle_when, url=url),
            )
            # 回收器看 daemon 对象的策略，所以在它打开以后起。
            tasks.start_soon(partial(recycle_idle, runtime, board=BOARD_ID, daemon=DAEMON_ID), name="kernel-wait recycling")
            try:
                yield keeper
            finally:
                tasks.cancel_scope.cancel()


async def _spot(
    runtime: Runtime,
    objects: ObjectGroup,
    lives: Lives,
    files: Sequence[str],
    url: str | None,
    sockets: Path,
    tasks: TaskGroup,
) -> None:
    """看着 Runtime 的目录，为每个新出现的 kernel 对象起一个监督。目录的每一项带着对象的一生：同名再开的是新的那一个。

    监督经实例的私有入口交回结论，实例向打开它的对象组按名字与这一生要（``ObjectGroup.get``）。目录是最终一致的值，
    读到的那一生可能已经结束、名字已经换成下一生：这一生取不到，就没有要监督的，下一生会在之后的目录里出现。
    """

    tended: set[tuple[str, ObjectLife]] = set()
    async with aclosing(runtime.directory()) as directories:
        async for current in directories:
            present = {
                (item.object_id, item.life)
                for item in current
                if item.module == Kernel.__module__ and item.qualname == Kernel.__qualname__
                if item.object_id is not None and item.life is not None
            }
            for name, life in present - tended:
                try:
                    kernel = objects.get(name, as_type=Kernel, life=life)
                except ObjectNotFoundError:
                    continue
                tasks.start_soon(_tend, runtime, objects, lives, kernel, name, files, url, sockets, name=f"kernel {name}")
            # 只记此刻开着的：结束了的一生离开目录，也离开这里。
            tended = present


def _plan(state: Mapping[str, Any]) -> _Plan:
    def slot(cell: Mapping[str, Any] | None) -> tuple[str, CellStatus, str] | None:
        return None if cell is None else (cell["ticket"], cell["status"], cell["source"])

    return _Plan(state["launch"], state["status"], slot(state["cell"]), slot(state["glance"]))


def _unsent(slot: tuple[str, CellStatus, str] | None, sent: str | None) -> tuple[str, str] | None:
    """一个槽位里排着、还没发出去的那一格或一眼：（票号，代码）。"""

    if slot is None or slot[1] != "queued" or slot[0] == sent:
        return None
    return slot[0], slot[2]


async def _tend(
    runtime: Runtime,
    objects: ObjectGroup,
    lives: Lives,
    kernel: Kernel,
    name: str,
    files: Sequence[str],
    url: str | None,
    sockets: Path,
) -> None:
    """一个 kernel 的监督：串行地看它已经提交的状态，在事务外拉起、执行、重启与回收；守护者退出时停下进程。

    交回以后读到的版本不早于这次交回（Hypermorph 的“提交返回以后读到的版本”），所以只记“办到第几次拉起”“发出过
    哪张票”，不另记表。格子发进主壳，一眼发进这一生的子壳（``docs/explanation/design.rst`` 的“看一眼”）。它在 lives 里记下此刻
    的那一生，结束时摘掉自己记的那一项。
    """

    cwd = str((await runtime.snapshot(name))["cwd"])
    process = KernelProcess(name=name, cwd=cwd, startup=files, url=url, sockets=Path(tempfile.mkdtemp(dir=sockets)))
    tending = _Tending(runtime, lives, kernel, name, process)
    try:
        async with anyio.create_task_group() as tasks, aclosing(runtime.views(name, _plan)) as plans:
            async for plan in plans:
                if plan.status == "stopping":
                    await tending.retire()
                    await objects.close(name)
                    return
                await tending.follow(plan, tasks)
    finally:
        tending.forget()
        with anyio.CancelScope(shield=True):
            await process.stop()


class _Tending:
    """一个 kernel 的监督手上记着的：办到第几次拉起、发出过哪张票与哪一眼、此刻在听的那一生。"""

    def __init__(self, runtime: Runtime, lives: Lives, kernel: Kernel, name: str, process: KernelProcess) -> None:
        self._runtime = runtime
        self._lives = lives
        self._kernel = kernel
        self._name = name
        self._process = process
        self._launched = 0
        self._sent: str | None = None
        self._looked: str | None = None
        self._life: _Life | None = None
        self._listening: _Listening | None = None

    def forget(self) -> None:
        """从 lives 里摘掉自己记的那一生。"""
        # 同名的新一生可能已经记下：只摘自己记的那一项。
        if self._life is not None and self._lives.get(self._name) is self._life:
            del self._lives[self._name]

    async def retire(self) -> None:
        """回收：不再听，停下进程，收掉这一生。"""
        self.forget()
        if self._listening is not None:
            await self._listening.stop()
        await self._process.stop()

    async def follow(self, plan: _Plan, tasks: TaskGroup) -> None:
        """照一份已经提交的状态办事：该拉起就拉起，有排着、还没发出去的格子或一眼就发。"""
        if plan.status in ("starting", "restarting") and plan.launch != self._launched:
            await self._relaunch(plan.launch, tasks)
            return
        if self._listening is None:
            return
        # 父消息号在下一个 await 之前交给读者：读者在这之前读不到这一格、这一眼的回音。
        if plan.status == "busy" and (cell := _unsent(plan.cell, self._sent)) is not None:
            self._sent, source = cell
            self._listening.translator.expect(self._process.execute(source), self._sent)
        if plan.status in ("idle", "busy") and (glance := _unsent(plan.glance, self._looked)) is not None:
            self._looked, source = glance
            self._listening.translator.expect(self._process.look(source), self._looked)

    async def _relaunch(self, launch: int, tasks: TaskGroup) -> None:
        self._launched = launch
        self.forget()
        if self._listening is not None:
            await self._listening.stop()
        process = self._process
        start = process.restart if process.started else process.start
        self._listening = await _launch(self._runtime, self._kernel, launch, process, tasks, start)
        if self._listening is not None and process.life is not None:
            self._life = self._lives[self._name] = _Life(launch, process.life)
            # 先记下这一生、再说就绪：看板读到“空闲”时，下一轮就有它的读数。
            await self._runtime.submit(self._kernel._ready, launch, process.pid, process.history)


async def _launch(
    runtime: Runtime, kernel: Kernel, launch: int, process: KernelProcess, tasks: TaskGroup, start: Callable[[], Awaitable[None]]
) -> _Listening | None:
    """启动或重启进程，作为第 launch 次拉起；成功时开始听它（就绪由监督记下这一生以后再交）。起不来时停下残余，把原因提交给它。"""

    try:
        await start()
    except Exception as error:
        with anyio.CancelScope(shield=True):
            await process.stop()
        await runtime.submit(kernel._failed, launch, f"{type(error).__name__}: {error}")
        return None
    return _Listening(runtime, kernel, launch, process, tasks)


class _Listening:
    """一次进程生命里的读者与退出监听，交出的事件与结论都绑着这次拉起。重启与回收之前撤下，重启之后重新建立。"""

    def __init__(self, runtime: Runtime, kernel: Kernel, launch: int, process: KernelProcess, tasks: TaskGroup) -> None:
        self.translator = Translator()
        events, delivered = anyio.create_memory_object_stream[Event](math.inf)
        self._source: SourceTask = runtime.attach(_drain(delivered), into=partial(kernel._accept, launch))
        self._scope = anyio.CancelScope()
        self._done = anyio.Event()
        tasks.start_soon(self._run, runtime, kernel, launch, process, events)

    async def _run(
        self, runtime: Runtime, kernel: Kernel, launch: int, process: KernelProcess, events: MemoryObjectSendStream[Event]
    ) -> None:
        try:
            with self._scope, events:
                async with anyio.create_task_group() as tasks:
                    tasks.start_soon(pump, process.client, self.translator, events)
                    tasks.start_soon(self._watch_exit, runtime, kernel, launch, process)
        finally:
            self._done.set()

    @staticmethod
    async def _watch_exit(runtime: Runtime, kernel: Kernel, launch: int, process: KernelProcess) -> None:
        code = await process.exited()
        await runtime.submit(kernel._died, launch, f"进程自己退出了，退出码 {code}")

    async def stop(self) -> None:
        """不再听：读者与退出监听停下，已经译出的事件交付完。之后监督主动停下或重启进程，不会被当成进程自己退出。"""

        self._scope.cancel()
        await self._done.wait()
        await self._source.wait()


async def _drain(delivered: MemoryObjectReceiveStream[Event]) -> AsyncIterator[Event]:
    """来源：读者译出的事件。送的一端关闭，缓冲里的事件交付完就结束；不论怎样结束，接收端随之关闭。"""

    with delivered:
        async for event in delivered:
            yield event


async def _rounds(lives: Mapping[str, _Life]) -> AsyncIterator[Round]:
    """看板的来源：每 BOARD_SECONDS 秒读一遍每一生的 cgroup，不经过 kernel 与格子；再读一遍主机。

    CPU 是两轮之间的用量之差：每一生的第一轮还没有可比的上一次，为 None；主机的第一轮同理，不交。
    """

    previous: dict[Path, tuple[int, float]] = {}
    # psutil 的第一次调用只记下起点。
    psutil.cpu_percent(None)
    first = True
    while True:
        answers: dict[str, Usage] = {}
        sampled: dict[Path, tuple[int, float]] = {}
        for name, life in list(lives.items()):
            reading = await _cgroup_reading(life.cgroup)
            if reading is None:
                continue
            memory, used = reading
            now = anyio.current_time()
            sampled[life.cgroup] = (used, now)
            cpu: float | None = None
            if (last := previous.get(life.cgroup)) is not None and now > last[1]:
                cpu = round((used - last[0]) / ((now - last[1]) * 1e6) * 100, 1)
            answers[name] = Usage(launch=life.launch, memory_mib=round(memory / _MIB), cpu_percent=cpu, at=wall_clock())
        # 只留这一轮读到的：收走了的一生离开这里。
        previous = sampled
        yield Round(answers, None if first else _machine())
        first = False
        await anyio.sleep(BOARD_SECONDS)


async def _cgroup_reading(cgroup: Path) -> tuple[int, int] | None:
    """一生的 cgroup 此刻的（工作集字节数, CPU 累计微秒）；scope 已经被 systemd 收走时为 None。

    工作集是 ``memory.current`` 减去 ``memory.stat`` 的 ``inactive_file``：不活跃的文件页随时可以回收，写过一个大文件不该
    显得占了那么多（docker stats 与 Kubernetes 的同一个口径）。
    """

    directory = anyio.Path(cgroup)
    try:
        current = int(await (directory / "memory.current").read_text())
        memory = _fields(await (directory / "memory.stat").read_text())
        cpu = _fields(await (directory / "cpu.stat").read_text())
    except FileNotFoundError:
        return None
    return max(current - memory["inactive_file"], 0), cpu["usage_usec"]


def _fields(text: str) -> dict[str, int]:
    """``memory.stat`` 与 ``cpu.stat`` 的一行一项：``名字 数``。"""

    return {key: int(value) for key, value in (line.split() for line in text.splitlines())}


def _machine() -> Machine:
    memory = psutil.virtual_memory()
    return Machine(
        available_mib=round(memory.available / _MIB),
        total_mib=round(memory.total / _MIB),
        cpu_percent=round(psutil.cpu_percent(None), 1),
    )
