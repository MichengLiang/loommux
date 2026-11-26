"""守护者：托管它的应用 :func:`daemon`、``daemon`` 对象、每个 kernel 的监督与看板的读数。

守护者是 Hypermorph 的宿主持有的应用：IPython 里交给 ``Workbench.enter``，进程里交给 ``RuntimeServer`` 的
``application``（``__main__``）。它按名字拉起与收掉 kernel，每个 kernel 是 Runtime 里的一个对象；没有任何东西落盘，
退出时收掉它拉起的全部 kernel。

模块不叫 ``daemon``：Python 导入子模块时把它设成父包的同名属性，公开的应用 ``kernel_wait.daemon`` 会被换成模块
（``docs/design.rst`` 的“守护者是一个宿主持有的应用”）。
"""

from __future__ import annotations

import math
import os
import sys
import tempfile
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping, Sequence
from contextlib import aclosing, asynccontextmanager
from datetime import datetime
from functools import partial
from os import PathLike
from pathlib import Path
from typing import Annotated, Any

import anyio
from annotated_types import MinLen
from anyio.abc import TaskGroup
from anyio.streams.memory import MemoryObjectReceiveStream, MemoryObjectSendStream
from hypermorph import (
    Description,
    DuplicateObjectError,
    LiveObject,
    ObjectGroup,
    ObjectLife,
    Runtime,
    SourceTask,
    Title,
    state_field,
)

from kernel_wait.board import Board, Machine, Round, Usage, glance_of, machine_of, usage_of
from kernel_wait.events import Event
from kernel_wait.kernel import CellStatus, Kernel, KernelStatus
from kernel_wait.process import KernelProcess
from kernel_wait.reader import Translator, pump

DAEMON_ID = "daemon"
BOARD_ID = "board"

# 看板一轮的间隔：top 的刷新量级。kernel 回答时要读每个子孙进程的 PSS（约 1 ms 一个），底下进程多时一轮几十毫秒。
BOARD_SECONDS = 2.0
# 一个 kernel 多久不回答就算这一轮没回答：它的行留着上一次的读数，不让一个 kernel 卡住整张表。
ANSWER_SECONDS = 1.0

type Kernels = dict[str, tuple[Kernel, KernelProcess]]

# 监督看的那几项：第几次拉起、进程的状态、最近一格的票号、状态与代码。
type Plan = tuple[int, KernelStatus, str | None, CellStatus | None, str | None]


class NameTakenError(ValueError):
    """这个名字已经有一个对象在用。"""


class Daemon(LiveObject):
    """守护者：申请 kernel 的地方。kernel 在 Runtime 的目录里，名字就是对象身份。"""

    public_errors = (NameTakenError,)

    python: Annotated[str, Title("解释器"), Description("启动 kernel 的解释器，就是守护者自己的")] = ""
    startup: Annotated[list[str], Title("开机文件"), Description("每个 kernel 开机与重启时依次执行")] = state_field(
        default_factory=list
    )

    def __init__(self, *, python: str, startup: list[str], open_kernel: Callable[[str, str], None]) -> None:
        self.python = python
        self.startup = startup
        self._open_kernel = open_kernel

    def create(
        self, name: Annotated[str, MinLen(1), Title("名字")], cwd: Annotated[str | None, Title("工作目录")] = None
    ) -> None:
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


@asynccontextmanager
async def daemon(
    runtime: Runtime, request_stop: Callable[[], None], *, startup: Sequence[str | PathLike[str]] = ()
) -> AsyncIterator[Daemon]:
    """守护者：在宿主的 Runtime 里打开 daemon 对象并交出它；退出时收掉它拉起的全部 kernel。

    :param runtime: 宿主的 Runtime。
    :param request_stop: 宿主交给应用、请自己退场的函数；守护者不自己退场，不用它。
    :param startup: 开机文件（.py 或 .ipy），每个 kernel 开机与重启时依次执行；用 functools.partial 绑定。
    """

    files = [str(await anyio.Path(path).resolve()) for path in startup]
    kernels: Kernels = {}
    # 名字到 kernel 对象。Runtime 不按身份交出实例，监督经实例的私有入口交回结论，所以 open_kernel 在 objects.open 成功
    # 以后记下它。只有目录里出现的（已经提交的）那一生才会被查：回滚的打开留下的一项从不被读；同名的对象还开着时
    # objects.open 先失败，写不到这里；同名再开时，提交的那一次覆盖它。
    opened: dict[str, Kernel] = {}
    with tempfile.TemporaryDirectory(prefix="kernel-wait-") as sockets:
        async with runtime.object_group() as objects, anyio.create_task_group() as tasks:
            board = objects.open(BOARD_ID, Board())
            runtime.attach(_rounds(kernels), into=board._record)

            def open_kernel(name: str, cwd: str) -> None:
                # 在 create 的事务里调用：打开对象与接线都随提交生效，事务回滚时什么都不留下。进程由监督在事务外拉起：
                # 守护者在目录里看见这个对象，才为它起监督（docs/design.rst 的“监督看已经提交的状态”）。
                opened[name] = objects.open(name, Kernel(cwd=cwd))
                # 看板看着这个 kernel 对象：投影随提交开始消费，对象结束时耗尽，行随之删去。
                runtime.attach(
                    runtime.views(name, glance_of), into=partial(board._see, name), on_complete=partial(board._gone, name)
                )

            tasks.start_soon(_spot, runtime, objects, opened, kernels, files, Path(sockets), tasks, name="kernel-wait directory")
            try:
                yield objects.open(DAEMON_ID, Daemon(python=sys.executable, startup=files, open_kernel=open_kernel))
            finally:
                tasks.cancel_scope.cancel()


async def _spot(
    runtime: Runtime,
    objects: ObjectGroup,
    opened: Mapping[str, Kernel],
    kernels: Kernels,
    files: Sequence[str],
    sockets: Path,
    tasks: TaskGroup,
) -> None:
    """看着 Runtime 的目录，为每个新出现的 kernel 对象起一个监督。目录的每一项带着对象的一生：同名再开的是新的那一个。"""

    tended: set[tuple[str, ObjectLife]] = set()
    async with aclosing(runtime.directory()) as directories:
        async for current in directories:
            lives = {
                (item.object_id, item.life)
                for item in current
                if item.module == Kernel.__module__ and item.qualname == Kernel.__qualname__
                if item.object_id is not None and item.life is not None
            }
            for name, _ in lives - tended:
                tasks.start_soon(_tend, runtime, objects, kernels, opened[name], name, files, sockets, name=f"kernel {name}")
            # 只记此刻开着的：结束了的一生离开目录，也离开这里。
            tended = lives


def _plan(state: Mapping[str, Any]) -> Plan:
    cell = state["cell"]
    if cell is None:
        return state["launch"], state["status"], None, None, None
    return state["launch"], state["status"], cell["ticket"], cell["status"], cell["source"]


async def _tend(
    runtime: Runtime,
    objects: ObjectGroup,
    kernels: Kernels,
    kernel: Kernel,
    name: str,
    files: Sequence[str],
    sockets: Path,
) -> None:
    """一个 kernel 的监督：串行地看它已经提交的状态，在事务外拉起、执行、重启与回收；守护者退出时停下进程。

    交回以后读到的版本不早于这次交回（Hypermorph 的 observation-read-after-submit），所以只记“办到第几次拉起”“发出过
    哪张票”，不另记表。结束时它离开 kernels。
    """

    cwd = str((await runtime.snapshot(name))["cwd"])
    process = KernelProcess(name=name, cwd=cwd, startup=files, sockets=Path(tempfile.mkdtemp(dir=sockets)))
    kernels[name] = (kernel, process)
    launched = 0
    sent: str | None = None
    try:
        async with anyio.create_task_group() as tasks, aclosing(runtime.views(name, _plan)) as plans:
            listening: _Listening | None = None
            async for launch, status, ticket, cell_status, source in plans:
                if status == "stopping":
                    if listening is not None:
                        await listening.stop()
                    await process.stop()
                    await objects.close(name)
                    return
                if status in ("starting", "restarting") and launch != launched:
                    launched = launch
                    if listening is not None:
                        await listening.stop()
                    listening = await _launch(
                        runtime, kernel, launch, process, tasks, process.restart if process.started else process.start
                    )
                elif status == "busy" and cell_status == "queued" and ticket != sent and listening is not None:
                    assert ticket is not None and source is not None
                    sent = ticket
                    # 父消息号在下一个 await 之前交给读者：读者在这之前读不到这一格的回音。
                    listening.translator.expect(process.execute(source), ticket)
    finally:
        with anyio.CancelScope(shield=True):
            await process.stop()
        # 同名的新一生可能已经登记：只摘自己那一项。
        if kernels.get(name, (None,))[0] is kernel:
            del kernels[name]


async def _launch(
    runtime: Runtime, kernel: Kernel, launch: int, process: KernelProcess, tasks: TaskGroup, start: Callable[[], Awaitable[None]]
) -> _Listening | None:
    """启动或重启进程，作为第 launch 次拉起；成功时开始听它，把进程号提交给 kernel 对象。起不来时停下残余，把原因提交给它。"""

    try:
        await start()
    except Exception as error:
        with anyio.CancelScope(shield=True):
            await process.stop()
        await runtime.submit(kernel._failed, launch, f"{type(error).__name__}: {error}")
        return None
    listening = _Listening(runtime, kernel, launch, process, tasks)
    await runtime.submit(kernel._ready, launch, process.pid)
    return listening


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


async def _rounds(kernels: Mapping[str, tuple[Kernel, KernelProcess]]) -> AsyncIterator[Round]:
    """看板的来源：每 BOARD_SECONDS 秒在 control 通道上同时问一遍空闲或执行中的 kernel，不经过格子。"""

    while True:
        alive = {name: process for name, (kernel, process) in kernels.items() if kernel.status in ("idle", "busy")}
        answers: dict[str, Usage] = {}
        machines: list[Machine] = []
        async with anyio.create_task_group() as tasks:
            for name, process in alive.items():
                tasks.start_soon(_ask, name, process, answers, machines)
        yield Round(answers, machines[-1] if machines else None)
        await anyio.sleep(BOARD_SECONDS)


async def _ask(name: str, process: KernelProcess, answers: dict[str, Usage], machines: list[Machine]) -> None:
    """问一个 kernel 这一轮的读数；按时回答了，就记进这一轮的 answers 与 machines。"""

    reply = await process.usage(within=ANSWER_SECONDS)
    if reply is None:
        return
    if (usage := usage_of(reply, datetime.now().astimezone())) is not None:
        answers[name] = usage
    if (machine := machine_of(reply)) is not None:
        machines.append(machine)
