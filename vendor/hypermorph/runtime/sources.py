"""来源把异步输入接到对象的入口上，Runtime 任务组消费它并交付来源结果。

# 消费任务与来源结果

每条来源独立解释自己的结束。消费任务在 Runtime 的任务组内运行，执行或清理
失败先写入来源结果凭证，而不是直接从子任务抛出并取消其他独立来源。
所以消费任务正常返回，并不能证明来源成功；应用通过
:meth:`hypermorph.runtime.SourceTask.wait` 领取来源结果。

消费结果覆盖输入处理、迭代器清理和完成回调。来源的所有权交接、完成条件与
异步清理作用域由 :meth:`hypermorph.runtime.Runtime.attach` 定义。

# 交出迭代器的上下文也是来源

有的来源连着自己的任务组或外部会话，例如跨进程的看
（:func:`~hypermorph.clients.remote_views`）：连接住在一个异步上下文里，上下文交出
迭代器。这样的上下文直接交给 ``attach``：消费任务进入它、迭代它交出的值、再退出它，
连接的生死于是跟着来源走——对象结束、来源被取消或 Runtime 关闭时，上下文随之退出。
应用不必为每根线另起一个任务只为撑住上下文。

判定先看能不能异步迭代：可以异步迭代的照旧迭代，既可迭代又是上下文的（AnyIO 的
内存接收流）行为不变；不可迭代、是异步上下文管理器的，才进入它。进入、迭代与退出的
失败都是这条来源的结果，按上一节与 :ref:`失败当场被看见，解释在接线时声明` 交付。迭代器先关闭，
上下文再退出；``on_complete`` 在上下文正常退出之后提交。来源在消费开始前已被要求
取消时，上下文不进入。

取消时上下文照常退出，但 SDK 不为这次退出另开屏蔽作用域：上下文自己的任务组作用域
是在消费任务里、屏蔽作用域之外进入的，在新建的屏蔽作用域里退出它会打乱取消作用域
的栈，Trio 以此拒绝。上下文自己的清理由它自己屏蔽，与来源生成器的清理作用域由来源
负责是同一条（:meth:`~hypermorph.runtime.Runtime.attach`）。

# 失败当场被看见，解释在接线时声明

来源在接线时挂上，天生没有调用者：一根线死在半夜，没有人正等着它，失败要到
Runtime 关闭才交付，服务进程里可能是几天以后。所以来源以错误结束、那一刻没有
等待者时，Runtime 当场以 ERROR 把它连同对象身份与调用栈写进本模块的 logger；
失败照旧留给 ``wait()`` 领取，没人领取的照旧在关闭时交付。那一刻有人在
``wait()`` 时由等待者交付，不写；Runtime 已在关闭时不写，关闭随即交付它。
先失败、后领取的等待者照样领到失败，这时同一份失败已经写过一次。

命令不在此列：命令总有一个调用者，等待者走开是调用者自己的选择，结果仍按
接纳合同留到关闭交付（见 :ref:`错误与取消：执行、等待和结果各有归属`）。宿主不看来源，只决定日志怎样
输出。

失败怎样落到领域里——信号机落回停车、任务记作失败——属于应用的结果解释。
它与完成回调 ``on_complete`` 对称，在接线时用 ``on_failure`` 声明：来源执行或清理
以错误结束、来源没有被要求取消、Runtime 仍在接纳时，失败作为唯一参数提交给这个
入口。提交成功，失败就算由领域领取，关闭时不再交付；``wait()`` 仍交付来源怎样
结束的事实，也就是原来的失败。入口自身失败时，两份原因组成异常组，按没有解释的
失败交付。取消不是失败，不调用 ``on_failure``。

这份提交一旦发出，``cancel()`` 不再打断它。提交在对象锁前排队时，命令已经被接纳，
接纳的命令照常执行（:ref:`错误与取消：执行、等待和结果各有归属`）；若此刻的取消打断的是等待，领域照样落下
了解释，SDK 却会记作没人领取，关闭时再交付一次，交付的还是混着取消异常的组。所以
等这份提交时屏蔽取消：来源已经以错误结束，取消意图来得再早，也只是晚到的那一个。

来源被要求取消、展开时清理又失败，交付的是清理失败本身，不与取消异常组成组。取消
是要来源结束的方式，不是它结束的原因；而后端的取消异常带着任务名，文本随 asyncio 与
Trio 不同，组进去就会经领域的解释流进公开字段。这与执行没有失败、只有清理失败时
交付清理失败本身是同一条：执行与清理都失败时，两份原因才组成异常组。

# 入口是绑定方法

入口写成已打开对象的绑定方法，例如 ``panel._on_block``；``functools.partial``
可以预先绑定一部分参数。Runtime 从方法的 ``__self__`` 找到对象：使用者说出的
就是“这个对象的这个入口”，不必再把它翻译成“先按身份找对象、再按名字找方法”。
方法不属于任何已打开对象时立即拒绝，否则方法会在另一个对象的锁里改动自己的
实例，提交与观察都看不到这次改动。
"""

from __future__ import annotations

import logging
import math
from collections.abc import AsyncIterable, AsyncIterator, Mapping, Sequence
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from enum import StrEnum
from functools import partial
from types import TracebackType
from typing import TYPE_CHECKING, Self, cast

import anyio

from hypermorph.commands import CommandResult, Invokable, ObjectId
from hypermorph.failures import Failure
from hypermorph.objects.live import LiveObject, current_transaction, outside_transaction
from hypermorph.objects.public_values import PublicValueError

from .exits import OwnedExit
from .lifecycle import ObjectNotFoundError, RuntimeReentrancyError, _invocations, _source_owner

if TYPE_CHECKING:
    from anyio import TaskHandle

    from .object import OpenedObject, PendingOpen
    from .runtime import Runtime

logger = logging.getLogger(__name__)

type Source = AsyncIterable[object] | AbstractAsyncContextManager[AsyncIterable[object]]
"""``attach`` 接受的来源：异步可迭代对象，或交出它的异步上下文管理器（见 :ref:`交出迭代器的上下文也是来源`）。"""


class SourceOutcome(StrEnum):
    """等待者区分来源正常完成与来源取消，自己的调用状态保持独立。"""

    COMPLETED = "completed"
    CANCELLED = "cancelled"


@dataclass
class _SourceState:
    """来源启动前建立取消意图与结果凭证。

    ``attach()`` 可以在消费任务首次运行前返回。凭证先于任务建立，使这个
    阶段的取消也能经过迭代器清理；完成事件在来源结果保存之后唤醒等待者。
    """

    finished_event: anyio.Event
    started_event: anyio.Event
    object_id: ObjectId
    # 来源接在这个对象上；对象结束时由 close_object 找到并取消它。事务里接上、等提交的来源要到提交时
    # 才有：入口可能属于同一事务里打开的对象，提交之前它还没有记录（见 Runtime.attach）。
    owner: OpenedObject | None
    cancel_requested: bool = False
    cancelled: bool = False
    finished: bool = False
    failure: Failure | None = None
    # 此刻在 wait() 里等着结果的人数；失败那一刻为零才当场写下。
    waiters: int = 0
    # on_failure 已经把失败提交给领域：关闭时不再作为未领取失败交付。
    interpreted: bool = False
    task: TaskHandle[None] | None = None


class SourceTask:
    """Runtime 拥有的来源句柄，公开取消和结果交接。

    AnyIO TaskHandle 控制消费任务的调度与取消；本句柄交付来源的
    :class:`hypermorph.runtime.sources.SourceOutcome` 或执行、清理的实际异常；
    交接过程见 :ref:`消费任务与来源结果`。

    等待者的取消只结束自己的等待，``cancel()`` 才请求来源取消。``wait()``
    领取失败时，从 Runtime 的未领取结果集合移除它；应用没有领取的失败由
    Runtime 收束后交还。等待者、来源和宿主因此各有明确的结果交接位置。

    句柄也是异步上下文：接线的块用 ``async with runtime.attach(...):`` 把这根线限在块里，退出等于
    ``cancel()`` 再等它结束、领取结果（:ref:`接线的块收自己的线`）。
    """

    def __init__(self, runtime: Runtime, state: _SourceState) -> None:
        self._runtime = runtime
        self._state = state

    @property
    def object_id(self) -> ObjectId:
        """来源接在哪个对象上；应用据此说出出错的是哪一根线。"""

        return self._state.object_id

    @property
    def done(self) -> bool:
        """来源执行和清理已经结束，结果可领取。"""

        return self._state.finished

    @property
    def cancelled(self) -> bool:
        """来源已经响应取消并完成清理；在事务里接上、那次事务没有提交的来源也是这样结束的。"""

        return self._state.finished and self._state.cancelled

    async def wait(self) -> SourceOutcome:
        """等待并领取结果；来源取消以 ``CANCELLED`` 结果交付。

        在事务里接上、那次事务没有提交的来源从没开始消费，同样以 ``CANCELLED`` 结束：事务的失败已经
        交给了命令的调用方，这里不再交付一次（见 :meth:`hypermorph.runtime.Runtime.attach`）。
        """

        self._check_wait()
        self._state.waiters += 1
        try:
            await self._state.finished_event.wait()
        finally:
            self._state.waiters -= 1
        if self._state.failure is not None:
            self._runtime._source_failures.pop(self, None)
            self._state.failure.deliver()
        return SourceOutcome.CANCELLED if self._state.cancelled else SourceOutcome.COMPLETED

    def _check_wait(self) -> None:
        self._runtime._bind_context()
        self._runtime._check_reentry()
        owner = _source_owner.get()
        if owner is not None and owner[1] is self._state and not self.done:
            raise RuntimeReentrancyError("a source cannot wait for itself")

    async def __aenter__(self) -> Self:
        """把这根线限在块里；退出要做的等待在这里先检查，事务里、来源进入自己的句柄都当场拒绝。

        :raises RuntimeReentrancyError: 在事务里，或来源进入自己的句柄。
        """

        self._check_wait()
        return self

    async def __aexit__(self, error_type: type[BaseException] | None, error: BaseException | None, traceback: TracebackType | None) -> None:
        """请来源停下，等它清理完，领取结果；交付规则见 :ref:`接线的块收自己的线` 与 :ref:`拥有者的退出等收尾做完`。"""

        self.cancel()
        ending = OwnedExit(error)
        self._state.waiters += 1
        try:
            # 正文可能正被取消：等待照样等到清理结束，否则块退出了，线还在跑。
            await ending.wait(self._state.finished_event.wait)
        finally:
            self._state.waiters -= 1
        failure = self._state.failure
        if failure is not None:
            self._runtime._source_failures.pop(self, None)
            # 正文里 wait() 已经领了这一份、正往外抛时不再交：复位 traceback 会抹掉正文的帧。
            if failure.error is not error:
                ending.add(failure.error.with_traceback(failure.traceback))
        ending.deliver("the source scope's body and its source both failed")

    async def _wait_finished(self) -> None:
        await self._state.finished_event.wait()

    def cancel(self) -> None:
        """请求来源停止；异步清理在受保护作用域中完成。

        在事务里（命令、来源的入口、``on_complete`` 与 ``on_failure``）调用时与消息一样随提交生效
        （见 :ref:`live::对象之间的消息`）：取消记在本次事务里，提交时才执行，事务失败时随记录丢弃，来源照常在跑。
        同一事务里此后读到的 ``done``、``cancelled`` 仍是调用前的样子。只读命令（``@modifies()``）不取消来源：
        在那一行拒绝，命令吞掉了也照样失败；拒绝不看来源此刻结束了没有，否则同一条命令的对错随调度漂移。

        :raises PublicValueError: 在只读命令里调用。
        """

        self._runtime._bind_context()
        transaction = current_transaction()
        if transaction is None:
            self._request_cancel()
            return
        if transaction.view is not None:
            # 先记下再拒绝：命令吞掉这个异常，提交前照样看见它（与 open、attach 同一条规则）。
            transaction.cancels.append(self)
            raise PublicValueError("a read-only command (@modifies()) cannot cancel a source", phase="execution", committed=False)
        if not (self.done or self._state.cancel_requested):
            transaction.cancels.append(self)

    def _request_cancel(self) -> None:
        """写下取消意图，取消已经开始的消费任务；不看事务。

        Runtime 自己的取消（关闭、``close_object``）走这里：它们可能恰好发生在另一个 Runtime 的事务里，
        不能被那次事务记下、随它的失败作废。提交时执行事务里记下的取消也走这里，那一刻不再有失败点。
        """

        if self.done or self._state.cancel_requested:
            return
        self._state.cancel_requested = True
        if self._state.task is not None and self._state.started_event.is_set():
            self._state.task.cancel()

    def _finish(self, error: BaseException | None, *, cancelled: bool) -> None:
        self._state.finished = True
        self._state.cancelled = cancelled
        self._state.failure = None if error is None else Failure.of(error)
        self._runtime._sources.discard(self)
        if self._state.owner is not None:
            self._state.owner.sources.discard(self)
        if error is not None and not self._state.interpreted:
            self._runtime._source_failures[self] = error
        if error is not None and self._state.waiters == 0 and self._runtime._phase == "open":
            outcome = "on_failure interpreted it" if self._state.interpreted else "SourceTask.wait() or the Runtime close delivers it"
            logger.error("a source attached to %r failed with nobody waiting; %s", self.object_id, outcome, exc_info=error)
        self._state.finished_event.set()


def entry_call(
    runtime: Runtime,
    entry: Invokable,
    args: tuple[object, ...],
    kwargs: Mapping[str, object],
    *,
    opening: Sequence[PendingOpen] = (),
    check_lifecycle: bool = True,
) -> tuple[ObjectId, Invokable, tuple[object, ...], dict[str, object]]:
    """展开 ``partial``，找到入口所属的已打开对象，返回完整的调用。

    :param opening: 当前事务里打开、等这次提交的对象：事务里的 ``attach`` 可以接到它们的入口上。
    :param check_lifecycle: 检查 Runtime 仍在接纳工作；它自己接纳的事务里不查（见 :meth:`Runtime.attach`）。
    :raises RuntimeClosedError: Runtime 已经关闭。
    :raises TypeError: 入口不是 LiveObject 的绑定方法。
    :raises ObjectNotFoundError: 入口所属的对象没有在本 Runtime 中打开。
    """

    if check_lifecycle:
        runtime._check_open()
    bound_args, bound_kwargs = tuple(args), dict(kwargs)
    while isinstance(entry, partial):
        bound_args = (*entry.args, *bound_args)
        bound_kwargs = {**entry.keywords, **bound_kwargs}
        entry = entry.func
    instance = getattr(entry, "__self__", None)
    if not isinstance(instance, LiveObject):
        raise TypeError(f"entry must be a bound method of a LiveObject: {entry!r}")
    object_id = runtime._owned_instances.get(id(instance))
    if object_id is not None and runtime._records[object_id].instance is instance:
        return object_id, entry, bound_args, bound_kwargs
    pending = next((opened.object_id for opened in opening if opened.runtime is runtime and opened.instance is instance), None)
    if pending is not None:
        return pending, entry, bound_args, bound_kwargs
    # 结束的对象离开目录，与命令、观察和消息一样以 ObjectNotFoundError 拒绝。
    raise ObjectNotFoundError(f"the entry's object is not open in this Runtime: {entry!r}")


async def submit_entry(runtime: Runtime, entry: Invokable, args: tuple[object, ...], kwargs: Mapping[str, object]) -> CommandResult:
    """通过入口所属对象的事务提交一次调用。

    入口若是描述里的命令，参数与返回值按描述解析：描述里的命令无论由谁调用，
    都受同一份公开值合同约束（见 :ref:`公开值：类型与交付阶段相接`）。
    """

    object_id, method, call_args, call_kwargs = entry_call(runtime, entry, args, kwargs)
    record = runtime._record(object_id)
    name = getattr(method, "__name__", None)
    contract = next((c for c in record.descriptor.commands if c.name == name), None)
    return await runtime._invoke_callable(object_id, method, call_args, call_kwargs, contract=contract)


class _Attachment:
    """一条来源与它的入口；消费在 Runtime 任务组里进行。"""

    def __init__(
        self,
        runtime: Runtime,
        into: Invokable,
        *,
        on_complete: Invokable | None,
        on_failure: Invokable | None,
        spread: bool,
        opening: Sequence[PendingOpen] = (),
        check_lifecycle: bool = True,
    ) -> None:
        object_id = entry_call(runtime, into, (), {}, opening=opening, check_lifecycle=check_lifecycle)[0]
        for name, entry in (("on_complete", on_complete), ("on_failure", on_failure)):
            if entry is not None and entry_call(runtime, entry, (), {}, opening=opening, check_lifecycle=check_lifecycle)[0] != object_id:
                raise TypeError(f"{name} must belong to the same object as the entry")
        self._runtime = runtime
        self.object_id = object_id
        self._into = into
        self._on_complete = on_complete
        self._on_failure = on_failure
        # 展开时每项输入是参数元组，例如信箱交出的 (消息, 发件人)。
        self._spread = spread

    async def consume(self, source: Source, state: _SourceState) -> None:
        """来源拥有独立事务上下文；完成回调只在迭代与清理均成功后提交，失败回调见 :ref:`失败当场被看见，解释在接线时声明`。

        独立指两件事：调用栈（``_invocations``）从空开始，派出它的上下文里即使还有一份在进行的事务，
        消费任务也不在其中（:func:`~hypermorph.objects.live.outside_transaction`）。
        """

        invocation_token = _invocations.set(())
        owner_token = _source_owner.set((self._runtime, state))
        try:
            with outside_transaction():
                try:
                    await self._drain(source, state)
                except BaseException as failure:
                    await self._interpret(failure, state)
                    raise
                if self._on_complete is not None and self._can_consume(state):
                    await submit_entry(self._runtime, self._on_complete, (), {})
        finally:
            _source_owner.reset(owner_token)
            _invocations.reset(invocation_token)

    async def _drain(self, source: Source, state: _SourceState) -> None:
        if isinstance(source, AsyncIterable) or not isinstance(source, AbstractAsyncContextManager):
            await self._drain_iterable(cast(AsyncIterable[object], source), state)
            return
        if not self._can_consume(state):
            return
        # 不另开屏蔽作用域退出它，理由见 :ref:`交出迭代器的上下文也是来源`。
        async with source as iterable:
            await self._drain_iterable(iterable, state)

    async def _drain_iterable(self, source: AsyncIterable[object], state: _SourceState) -> None:
        iterator = aiter(source)
        primary: BaseException | None = None
        try:
            await self._consume_items(iterator, state)
        except BaseException as error:
            primary = error
        finally:
            await _close_iterator(iterator, primary)
        if primary is not None:
            raise primary

    async def _interpret(self, failure: BaseException, state: _SourceState) -> None:
        # 只解释错误：取消与 KeyboardInterrupt 这类 BaseException 不是来源的领域结果。
        if self._on_failure is None or not isinstance(failure, Exception) or not self._can_consume(state):
            return
        try:
            # 屏蔽 cancel()：接纳的提交总会执行，打断的只是等待，理由见 :ref:`失败当场被看见，解释在接线时声明`。
            with anyio.CancelScope(shield=True):
                await submit_entry(self._runtime, self._on_failure, (failure,), {})
        except BaseException as error:
            raise BaseExceptionGroup("source failure and its on_failure failure", [failure, error]) from None
        state.interpreted = True

    def _can_consume(self, state: _SourceState) -> bool:
        return not state.cancel_requested and self._runtime._phase == "open"

    async def _consume_items(self, iterator: AsyncIterator[object], state: _SourceState) -> None:
        # 预启动取消先让来源取得迭代器再进入清理，避免消费第一项。
        if not self._can_consume(state):
            return
        async for item in iterator:
            if not self._can_consume(state):
                return
            arguments = tuple(cast(tuple[object, ...], item)) if self._spread else (item,)
            await submit_entry(self._runtime, self._into, arguments, {})


async def _close_iterator(iterator: AsyncIterator[object], primary: BaseException | None) -> None:
    close = getattr(iterator, "aclose", None)
    if close is not None:
        try:
            with anyio.CancelScope(shield=True):
                await close()
        except BaseException as cleanup:
            # 取消不是来源的失败原因：只交付清理失败，理由见 :ref:`失败当场被看见，解释在接线时声明`。
            if primary is not None and not isinstance(primary, anyio.get_cancelled_exc_class()):
                raise BaseExceptionGroup("source execution and cleanup failures", [primary, cleanup]) from None
            raise


def ticks(interval: float) -> AsyncIterator[None]:
    """一个时钟来源：每隔 ``interval`` 秒产出一拍 ``None``，直到被取消。

    间隔从上一拍交给入口以后算起：入口慢时节拍变稀，不补拍。模拟时钟要的正是这样，
    一拍对应一段领域时间，补出来的拍会让领域时间一下子跳几步。

    间隔在调用时校验，而不是在消费任务里第一次迭代时：装配写错的间隔在应用进入时就
    失败，不会变成一根当场死掉的线。

    :param interval: 有限且为正的间隔，单位秒。
    :raises ValueError: 间隔不是有限正数。
    """

    if not math.isfinite(interval) or interval <= 0:
        raise ValueError(f"tick interval must be a finite positive number, got {interval!r}")

    async def produce() -> AsyncIterator[None]:
        while True:
            await anyio.sleep(interval)
            yield None

    return produce()
