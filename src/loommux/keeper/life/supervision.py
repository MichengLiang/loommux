"""监督看已经提交的状态：看目录、为每个 kernel 对象起监督、在事务外拉起与收掉进程、让没有父亲的子 kernel 随之回收。"""

from __future__ import annotations

import contextlib
import logging
import math
import time
from collections.abc import AsyncIterator, Iterable, Mapping
from contextlib import aclosing
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import Any

import anyio
from anyio.abc import TaskGroup
from anyio.streams.memory import MemoryObjectReceiveStream, MemoryObjectSendStream
from hypermorph import CommandUnavailableError, ObjectDescriptor, ObjectGroup, ObjectLife, ObjectNotFoundError, Runtime, SourceTask

from loommux.contract import logs
from loommux.contract.events import Event
from loommux.contract.names import parent_of
from loommux.contract.sideband import Expectation
from loommux.contract.translator import Translator
from loommux.keeper.housekeeping.readings import Life, Lives
from loommux.keeper.kernel_object.kernel import Kernel
from loommux.keeper.kernel_object.sleeps import Sleeps
from loommux.keeper.kernel_object.state import CellStatus, KernelStatus
from loommux.keeper.life.process import KernelProcess, Provisions
from loommux.keeper.life.reader import pump
from loommux.platforms.keeper import native

_log = logging.getLogger(__name__)


# 一个槽位里监督要看的：票号、状态、代码与交它的人说的预估。
type _Slot = tuple[str, CellStatus, str, Expectation | None]


@dataclass(frozen=True)
class _Plan:
    """监督看的那几项：第几次拉起、进程的状态，以及最近一格、最近一眼各自的票号、状态与代码。"""

    launch: int
    status: KernelStatus
    cell: _Slot | None
    glance: _Slot | None


async def spot(
    runtime: Runtime,
    objects: ObjectGroup,
    lives: Lives,
    provisions: Provisions,
    sockets: Path,
    tasks: TaskGroup,
) -> None:
    """看着 Runtime 的目录，为每个新出现的 kernel 对象起一个监督，并让父 kernel 已经不在的子 kernel 随之回收。

    监督经实例的私有入口交回结论，实例向打开它的对象组按号与这一生要（``ObjectGroup.get``）。目录是最终一致的值，
    读到的那一生可能已经结束：这一生取不到，就没有要监督的。

    连带回收看的是每一份目录，不是父 kernel 被回收的那一下：那一刻之后才开出来的孩子，下一份目录里照样看得见它没有
    父亲（:ref:`一组 kernel：号就是组，回收带走子树`）。
    """

    tended: set[tuple[str, ObjectLife]] = set()
    # 已经交过连带回收的：回收要等监督停下进程、对象离开目录，这期间的每一份目录里它都还在，不一收再收。
    followed: set[tuple[str, ObjectLife]] = set()
    async with aclosing(runtime.directory()) as directories:
        async for current in directories:
            present = _kernels(current)
            for identity, life in present - tended:
                try:
                    kernel = objects.get(identity, as_type=Kernel, life=life)
                except ObjectNotFoundError:
                    continue
                tasks.start_soon(_tend, runtime, objects, lives, kernel, identity, provisions, sockets, name=f"kernel {identity}")
            followed = _follow_parents(runtime, objects, present, followed, tasks)
            # 只记此刻开着的：结束了的一生离开目录，也离开这里。
            tended = present


async def keep_time(runtime: Runtime, objects: ObjectGroup, sleeps: Sleeps, every: float = 1.0) -> None:
    """每 ``every`` 秒对一次钟；电脑睡过一觉，就写进日志，并让每台 kernel 把它记到还在跑的格子与监视上，直到被取消。

    见 :ref:`时刻用墙上的钟，时长不算睡着的那一段`。算某一格的耗时时也会对钟，先发现一觉的可能是它；日志只由这里写，那里的上下文带着
    某一台 kernel 的号，睡觉的却是整台电脑。
    """

    told = 0
    while True:
        await anyio.sleep(every)
        sleeps.notice()
        if not (fresh := sleeps.all[told:]):
            continue
        told += len(fresh)
        for each in fresh:
            logs.event(_log, "host.slept", started=logs.moment(each.began), asleep=each.seconds)
        for identity, life in _kernels(runtime.objects()):
            # 恰好在这时离开的那一台，没有要改的。
            with contextlib.suppress(ObjectNotFoundError):
                await runtime.submit(objects.get(identity, as_type=Kernel, life=life)._woke)


def _kernels(items: Iterable[ObjectDescriptor]) -> set[tuple[str, ObjectLife]]:
    """一份目录里的各台 kernel：号，与它是哪一生。"""

    return {
        (item.object_id, item.life)
        for item in items
        if item.module == Kernel.__module__ and item.qualname == Kernel.__qualname__
        if item.object_id is not None and item.life is not None
    }


async def let_everyone_leave(runtime: Runtime, objects: ObjectGroup) -> None:
    """守护者退出：把每一台都回收，等它们各自道别、收完、离开目录（:ref:`收掉以前先道别`）。

    走的就是回收那条路，不靠取消来收：取消分不出“该收尾了”与“别收尾了”，正道别到一半的那一台会被当场掐断。所以这里被取消只有一个意思，
    有人催守护者快走。看的是每一份目录：这一刻正在提交的申请，下一份里照样看得见。
    """

    asked: set[tuple[str, ObjectLife]] = set()
    async with aclosing(runtime.directory()) as directories:
        async for current in directories:
            present = _kernels(current)
            if not present:
                return
            for identity, life in present - asked:
                # 已经在回收，或已经不在：就是已经办了。
                with contextlib.suppress(CommandUnavailableError, ObjectNotFoundError):
                    await runtime.submit(objects.get(identity, as_type=Kernel, life=life).recycle)
            asked = present


def _take_children_along(runtime: Runtime, objects: ObjectGroup, identity: str, tasks: TaskGroup) -> None:
    """这一台开始回收，它的孩子随即开始，不等它走完：每一层都等满期限时，排着队就是几倍的时间。孩子的孩子由孩子的监督照样带走。"""

    for child, life in _kernels(runtime.objects()):
        if parent_of(child) == identity:
            with contextlib.suppress(ObjectNotFoundError):
                kernel = objects.get(child, as_type=Kernel, life=life)
                if kernel.status != "stopping":
                    tasks.start_soon(_follow_parent, runtime, kernel, child, name=f"kernel {child} follows its parent")


def _follow_parents(
    runtime: Runtime,
    objects: ObjectGroup,
    present: set[tuple[str, ObjectLife]],
    followed: set[tuple[str, ObjectLife]],
    tasks: TaskGroup,
) -> set[tuple[str, ObjectLife]]:
    """让此刻父 kernel 已经不在的子 kernel 随之回收；交回已经交过连带回收、仍在目录里的那些。

    平时孩子在父亲开始回收时就跟着走了（``_take_children_along``），这里接住的是那一刻还没开出来的。
    """

    for identity, life, kernel in _orphans(objects, present):
        if (identity, life) not in followed and kernel.status != "stopping":
            followed.add((identity, life))
            tasks.start_soon(_follow_parent, runtime, kernel, identity, name=f"kernel {identity} follows its parent")
    return followed & present


def _orphans(objects: ObjectGroup, present: set[tuple[str, ObjectLife]]) -> list[tuple[str, ObjectLife, Kernel]]:
    """此刻目录里的子 kernel 中，父 kernel 已经不在的。

    父 kernel 就是号去掉最后一节：号不再发给别人，目录里有这个号，就是它的那一个父亲。"""

    identities = {identity for identity, _ in present}
    found: list[tuple[str, ObjectLife, Kernel]] = []
    for identity, life in present:
        parent = parent_of(identity)
        if parent is None or parent in identities:
            continue
        try:
            kernel = objects.get(identity, as_type=Kernel, life=life)
        except ObjectNotFoundError:
            continue
        found.append((identity, life, kernel))
    return found


async def _follow_parent(runtime: Runtime, kernel: Kernel, identity: str) -> None:
    """父 kernel 在回收或不在了：这个子 kernel 随之回收，不带 ``seen``。守卫拒收（已经在回收）或它已经不在，就是已经办了。"""

    # 起这个任务的可能是父亲的监督：上下文里还是父亲的号与第几次拉起。
    logs.KERNEL.set(identity)
    logs.LAUNCH.set(None)
    # 为什么收在这一条，收了什么在回收命令里那一条（门是 auto）。
    logs.DOOR.set("auto")
    logs.event(_log, "recycle.parent_gone", kernel=identity, parent=parent_of(identity))
    with contextlib.suppress(CommandUnavailableError, ObjectNotFoundError):
        await runtime.submit(kernel.recycle)


def _plan(state: Mapping[str, Any]) -> _Plan:
    def slot(cell: Mapping[str, Any] | None) -> _Slot | None:
        return None if cell is None else (cell["ticket"], cell["status"], cell["source"], cell.get("expectation"))

    return _Plan(state["launch"], state["status"], slot(state["cell"]), slot(state["glance"]))


def _unsent(slot: _Slot | None, sent: str | None) -> tuple[str, str, Expectation | None] | None:
    """一个槽位里排着、还没发出去的那一格或一眼：（票号，代码，交它的人说的预估）。"""

    if slot is None or slot[1] != "queued" or slot[0] == sent:
        return None
    return slot[0], slot[2], slot[3]


async def _tend(
    runtime: Runtime,
    objects: ObjectGroup,
    lives: Lives,
    kernel: Kernel,
    identity: str,
    provisions: Provisions,
    sockets: Path,
) -> None:
    """一个 kernel 的监督：串行地看它已经提交的状态，在事务外拉起、执行、重启与回收。

    交回以后读到的版本不早于这次交回（Hypermorph 的“提交返回以后读到的版本”），所以只记“办到第几次拉起”“发出过
    哪张票”，不另记表。格子发进主壳，一眼发进这一生的子壳（:ref:`看一眼：不走格子的一扇门`）。它在 lives 里记下此刻
    的那一生，结束时摘掉自己记的那一项。
    """

    # 每一生从申请时定下的目录开始：重启回到那里，不是上一生最后 %cd 到的地方。
    cwd = str((await runtime.snapshot(identity))["start_dir"])
    # 这个任务与它起的读者、退出监听里写的日志都带上是哪台 kernel（Hypermorph 起任务时复制调用者的上下文）。
    logs.KERNEL.set(identity)
    # 目录名就是号：号不再发给别人，套接字的路径也短。
    process = KernelProcess(identity=identity, cwd=cwd, provisions=provisions, sockets=sockets / identity.replace("/", "-"))
    tending = _Tending(runtime, lives, kernel, identity, process)
    try:
        async with anyio.create_task_group() as tasks, aclosing(runtime.views(identity, _plan)) as plans:
            async for plan in plans:
                if plan.status == "stopping":
                    _take_children_along(runtime, objects, identity, tasks)
                    await tending.retire()
                    await objects.close(identity)
                    return
                try:
                    await tending.follow(plan, tasks)
                except Exception as error:  # noqa: BLE001 - 舱壁：只结束这一台的这一生，看护接着跑（:ref:`一台出错，只淹这一台`）
                    await tending.broken(error)
    finally:
        tending.forget()
        # 平时到这里进程已经收完。没收完，就是回收时出了错，或这个任务被取消了：有人催守护者快走，或守护者自己出了错。不再道别，直接收。
        with anyio.CancelScope(shield=True):
            await tending.sweep()


class _Tending:
    """一个 kernel 的监督手上记着的：办到第几次拉起、发出过哪张票与哪一眼、此刻在听的那一生。"""

    def __init__(self, runtime: Runtime, lives: Lives, kernel: Kernel, identity: str, process: KernelProcess) -> None:
        self._runtime = runtime
        self._lives = lives
        self._kernel = kernel
        self._identity = identity
        self._process = process
        self._launched = 0
        self._sent: str | None = None
        self._looked: str | None = None
        self._life: Life | None = None
        self._listening: _Listening | None = None

    def forget(self) -> None:
        """从 lives 里摘掉自己记的那一生。"""
        # 同一个号重启以后的新一生可能已经记下：只摘自己记的那一项。
        if self._life is not None and self._lives.get(self._identity) is self._life:
            del self._lives[self._identity]

    async def retire(self) -> None:
        """回收：不再听，停下进程，收掉这一生。

        收的时候出了没想到的错，也照样往下走（:ref:`一台出错，只淹这一台`）：对象离开目录，看护结束时再收一遍（:meth:`sweep`）。不离开，守护者退出时
        就一直等它。
        """
        self.forget()
        try:
            if self._listening is not None:
                await self._listening.stop()
            await self._process.stop()
        except Exception as error:  # noqa: BLE001 - 舱壁：回溯写进日志
            logs.event(_log, "crash", where="回收它", error=error)

    async def sweep(self) -> None:
        """看护结束前最后收一遍；收完了的什么都不做。

        还是收不掉，就只杀 kernel 那一个进程、不收尸，同 :func:`_end`：边界认成员要靠它占着的号；连着它的连接照样关掉。它派生的谁来收，见
        :ref:`一台出错，只淹这一台`。
        """
        try:
            await self._process.stop(farewell=False)
        except Exception as error:  # noqa: BLE001 - 舱壁：回溯写进日志
            logs.event(_log, "crash", where="收掉它", error=error)
            _kill(self._process)
            try:
                await self._process.let_go()
            except Exception as error:  # noqa: BLE001 - 舱壁：最后一步也只算在这一台头上；回溯写进日志
                logs.event(_log, "crash", where="放手", error=error)

    async def broken(self, error: Exception) -> None:
        """看护这一台时出了没想到的错：只结束它此刻的这一生；看护接着看计划，restart 与 recycle 照常可用。"""

        # 先撤下退出监听：进程是这里杀的，结束的原因只写这里这一份。
        if self._listening is not None:
            await self._listening.stop()
            self._listening = None
        await _end(self._runtime, self._kernel, self._launched, self._process, "看护它", error)

    async def follow(self, plan: _Plan, tasks: TaskGroup) -> None:
        """照一份已经提交的状态办事：该拉起就拉起，有排着、还没发出去的格子或一眼就发。"""
        if plan.status in ("starting", "restarting") and plan.launch != self._launched:
            await self._relaunch(plan.launch, tasks)
            return
        if self._listening is None:
            return
        # 父消息号在下一个 await 之前交给读者：读者在这之前读不到这一格、这一眼的回音。
        if plan.status == "busy" and (cell := _unsent(plan.cell, self._sent)) is not None:
            self._sent, source, expectation = cell
            self._listening.translator.expect(self._process.execute(source, expectation), self._sent)
        if plan.status in ("idle", "busy") and (glance := _unsent(plan.glance, self._looked)) is not None:
            self._looked, source, _ = glance
            self._listening.translator.expect(self._process.look(source), self._looked)

    async def _relaunch(self, launch: int, tasks: TaskGroup) -> None:
        self._launched = launch
        self.forget()
        if self._listening is not None:
            await self._listening.stop()
            self._listening = None
        process = self._process
        if process.started:
            await process.stop(restart=True)
        # 收完旧的一生才换，那一条 kernel.ended 说的是旧的。在这之后起的读者与退出监听带上这一次拉起：旧一生迟到的话与新一生的分得开。
        logs.LAUNCH.set(launch)
        self._listening = await _launch(self._runtime, self._kernel, self._identity, launch, process, tasks)
        if self._listening is not None and process.boundary is not None:
            self._life = self._lives[self._identity] = Life(launch, process.boundary)
            # 先记下这一生、再说就绪：看板读到“空闲”时，下一轮就有它的读数。
            await self._runtime.submit(self._kernel._ready, launch, process.pid, process.history, process.versions, process.cwd())


async def _launch(
    runtime: Runtime,
    kernel: Kernel,
    identity: str,
    launch: int,
    process: KernelProcess,
    tasks: TaskGroup,
) -> _Listening | None:
    """起进程，作为第 launch 次拉起；成功时开始听它（就绪由监督记下这一生以后再交）。起不来时停下残余，把原因提交给它。

    等它起来的期间按了回收，就不等了：里面还没有谁有东西要收，开机文件却可能要跑很久。交回 None，看护接着看到的就是“回收中”，由它收掉。
    """

    started = time.monotonic()
    ready = False
    try:
        async with anyio.create_task_group() as starting:
            starting.start_soon(_give_up_when_recycled, runtime, identity, starting.cancel_scope)
            await process.start()
            ready = True
            starting.cancel_scope.cancel()
    except Exception as group:  # noqa: BLE001 - 原因交给 kernel 对象（此刻的样子），回溯只在这里，写进日志
        error = _innermost(group)
        attempt = process.launch
        process_state = process.state_before_cleanup(error)
        # 过时的一次：等它起来的期间又按了重启，对象已经在等下一次拉起，这一次的原因不会写进对象。
        logs.event(
            _log,
            "kernel.launch_failed",
            kernel=identity,
            launch=launch,
            stale=await _stale(runtime, identity, launch),
            stage=attempt.stage,
            seconds=attempt.seconds,
            stage_seconds=attempt.stage_seconds,
            error_type=type(error).__name__,
            process_state=process_state,
            error=error,
        )
        with anyio.CancelScope(shield=True):
            await process.stop(farewell=False)
        await runtime.submit(kernel._failed, launch, attempt.describe(error))
        return None
    if not ready:
        return None
    python, ipython = process.versions
    logs.event(
        _log,
        "kernel.launched",
        kernel=identity,
        launch=launch,
        pid=process.pid,
        python=python,
        ipython=ipython,
        seconds=round(time.monotonic() - started, 3),
    )
    return _Listening(runtime, kernel, launch, process, tasks)


async def _give_up_when_recycled(runtime: Runtime, identity: str, starting: anyio.CancelScope) -> None:
    async with aclosing(runtime.views(identity, lambda state: state["status"])) as statuses:
        async for status in statuses:
            if status == "stopping":
                starting.cancel()


async def _stale(runtime: Runtime, identity: str, launch: int) -> bool:
    try:
        return (await runtime.snapshot(identity))["launch"] != launch
    except ObjectNotFoundError:
        return True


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
                    tasks.start_soon(pump, process.client, self.translator, events, process.cwd)
                    tasks.start_soon(self._watch_exit, runtime, kernel, launch, process)
        except Exception as error:  # noqa: BLE001 - 舱壁：读者出错只结束这一台的这一生，不冒进守护者的任务组
            await _end(runtime, kernel, launch, process, "读这一生的消息", error)
        finally:
            self._done.set()

    @staticmethod
    async def _watch_exit(runtime: Runtime, kernel: Kernel, launch: int, process: KernelProcess) -> None:
        code = await process.exited()
        # 监督主动停下或重启之前先撤下这个监听，所以走到这里的都是进程自己退出（号与第几次拉起在上下文里）。
        logs.event(_log, "kernel.died", launch=launch, code=code)
        await runtime.submit(kernel._died, launch, f"进程自己退出了，退出码 {code}")

    async def stop(self) -> None:
        """不再听：读者与退出监听停下，已经译出的事件交付完。之后监督主动停下或重启进程，不会被当成进程自己退出。"""

        self._scope.cancel()
        await self._done.wait()
        await self._source.wait()


async def _end(runtime: Runtime, kernel: Kernel, launch: int, process: KernelProcess, doing: str, error: Exception) -> None:
    """守护者自己在一台 kernel 上出了错：记下回溯，杀掉它的进程，对象记为这一生没了，原因写给读那一页的人。

    不留着进程：没有读者，它交出的输出与结局没有人收，前台与监视都成了看不见的东西。杀掉以后状态与事实一致（进程不在了），
    restart 起新的一生，recycle 收掉；它派生的进程随这一生的边界在那时收掉，与进程自己退出一样。
    """

    logs.event(_log, "crash", where=doing, error=error)
    _kill(process)
    cause = _innermost(error)
    await runtime.submit(kernel._died, launch, f"守护者{doing}时出错（{type(cause).__name__}: {cause}），结束了这一生：restart 或 recycle")


def _kill(process: KernelProcess) -> None:
    """杀掉 kernel 那一个进程，不收尸；没有进程、已经不在时什么都不做。"""

    if process.started:
        with contextlib.suppress(ProcessLookupError):
            native.kill(process.pid)


def _innermost(error: BaseException) -> BaseException:
    # 任务组把异常包成 ExceptionGroup；读那一页的人要的是里面那一个。
    while isinstance(error, BaseExceptionGroup) and error.exceptions:
        error = error.exceptions[0]
    return error


async def _drain(delivered: MemoryObjectReceiveStream[Event]) -> AsyncIterator[Event]:
    """来源：读者译出的事件。送的一端关闭，缓冲里的事件交付完就结束；不论怎样结束，接收端随之关闭。"""

    with delivered:
        async for event in delivered:
            yield event
