"""打开对象的实例、锁、已提交状态与观察者。事务成功后发布，失败恢复公开字段。

执行之前，事务按已提交的不可用表拒绝此刻不能执行的命令（见
:ref:`守卫：一条规则，三处使用`），再按当前状态检查 ``OptionsFrom`` 参数的取值；
提交之前，事务确认本次改变的字段都在命令的 ``modifies`` 声明里（见
:ref:`语义词汇只陈述领域事实`），按字段注解检查本次改变的公开状态，在合格的
状态上计算守卫，按命令描述解析返回值（见 :ref:`公开值：类型与交付阶段相接`）。任何一项
失败，都与方法失败一样回滚。

事务记录的消息（见 :ref:`live::对象之间的消息`）在提交前解析接收方，在提交后
投递。解析失败与方法失败一样回滚公开状态；提交以后不再有失败点，消息因此
与这次提交同时成立。投递发生在释放对象锁之前，同一对象相继提交的消息按
提交顺序进入各自接收方的信箱。只读命令（``@modifies()``）与其他只读事务共享
对象锁（见 :ref:`只读事务与写事务`），它记录了消息就按执行失败回滚：它陈述过自己
什么都不提交，打开了对象也一样。

事务里打开的对象同样在提交前处理：每一个在同一份记录上再检查一遍、建好对象记录，
与本事务的消息一起交给接收方的解析，任何一个不成立都与方法失败一样回滚。提交时先把它们
装入目录，再投递消息，同一事务发给新对象的消息因此有收件人。

事务里接上的来源在打开的对象准备好以后再解析一遍入口（入口可以属于这次打开的对象），不成立
同样回滚。提交时在装入打开的对象之后、投递消息之前开始消费。事务失败时它们从没开始消费：
每一个都经开始之前就被取消的那条路结束，Runtime 关闭来源的迭代器，句柄以 ``CANCELLED``
结束；失败分支取走的与还留在记录里的都算，一个也不漏。

事务里取消的来源在提交时执行取消，排在开始消费之后、投递消息之前：同一事务里接上又取消的
来源此刻已有消费任务，按开始之前就被取消结束。事务失败时取消随记录丢弃，来源照常在跑。
"""

from __future__ import annotations

import inspect
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from types import TracebackType
from typing import TYPE_CHECKING, Protocol, cast

import anyio
from anyio.streams.memory import MemoryObjectSendStream

from hypermorph.commands import CommandResult, Invokable, ObjectId
from hypermorph.objects.descriptors import CommandDescriptor, ObjectDescriptor
from hypermorph.objects.fields import read_field
from hypermorph.objects.live import (
    LiveObject,
    consume_attaches,
    consume_cancels,
    consume_messages,
    consume_opens,
    consume_state_operations,
    evicted_heads,
    native_fields,
    read_only_view,
    recording,
    restore_fields,
    touched_fields,
)
from hypermorph.objects.public_values import (
    PublicValueError,
    check_options,
    check_state,
    parse_result,
)
from hypermorph.objects.semantics import is_cold, unavailable_commands
from hypermorph.state import Snapshot, StateOperation, StateUpdate, apply_update
from hypermorph.state.patch import Appends, appended_points, changed_points, field_changes, same_where_applied
from hypermorph.state.values import values_equal

from .channel import _ObservationPort
from .lifecycle import CommandUnavailableError
from .object_lock import ObjectLock
from .tail import Tail

if TYPE_CHECKING:
    from .sources import SourceTask


class PendingOpen(Protocol):
    """事务里打开、等这次提交的对象；由 Runtime 建，提交前检查、提交时装入（见 :ref:`live::对象之间的消息`）。"""

    @property
    def runtime(self) -> object: ...
    @property
    def object_id(self) -> ObjectId: ...
    @property
    def instance(self) -> LiveObject: ...
    @property
    def record(self) -> OpenedObject | None: ...

    def prepare(self, earlier: Sequence[PendingOpen]) -> None:
        """提交前再检查一遍并建好记录；``earlier`` 是同一事务里在它之前打开的。"""
        ...

    def install(self) -> None:
        """提交时装入目录；不会失败。"""
        ...


class PendingAttach(Protocol):
    """事务里接上、等这次提交才开始消费的来源；由 Runtime 建（见 :meth:`hypermorph.runtime.Runtime.attach`）。"""

    def prepare(self, opening: Sequence[PendingOpen]) -> None:
        """提交前再解析一遍入口；``opening`` 是本事务已经准备好的打开。"""
        ...

    def install(self) -> None:
        """提交时开始消费；不会失败。"""
        ...

    def discard(self) -> None:
        """事务没有提交：经开始之前就被取消的那条路结束来源。"""
        ...


type Route = Callable[[ObjectId, Sequence[tuple[ObjectId, object]], Sequence[PendingOpen]], list[Delivery]]


@dataclass
class OpenedObject:
    """Runtime 内部持有的对象身份、提交状态和观察者。"""

    object_id: ObjectId
    instance: LiveObject
    descriptor: ObjectDescriptor
    snapshot: Snapshot
    observers: set[_ObservationPort]
    lock: ObjectLock = field(default_factory=ObjectLock)
    # 对象的 ``_receive`` 入口；有它，对象才收消息。
    receive: Invokable | None = field(default=None)
    # 信箱的发送端在 Runtime 进入以后才建：消费它的是 Runtime 任务组里的来源，进入之前不存在
    # （见 Runtime._attach_mailbox）。从没进入就被丢弃的 Runtime 因此不持有任何流。
    mailbox: MemoryObjectSendStream[object] | None = field(default=None)
    # 进入之前投递的 (消息, 发件人)：此时只是数据，进入时按顺序先放进信箱。
    early_mail: list[object] = field(default_factory=list)
    sources: set[SourceTask] = field(default_factory=set)
    # 近期增量：这一生第一次有追赶读者加入时建立，此后随这一生（:ref:`近期增量住在对象上`）。
    tail: Tail | None = field(default=None)
    admitted: set[anyio.Event] = field(default_factory=set)
    # 已接纳的工作排空以后置上：实例从此回到本地使用（见 :ref:`记录属于事务，不属于实例`）。
    ended: bool = False
    # close_object 把这一生摘出目录时建、这一生结束时置上。摘出目录以后别处只认得这一份：对象组据此等别人
    # 正在结束的那一生，而不是按名字再关一次（同名可能已是下一生，见 :ref:`对象由打开它的块结束`）。
    closing: anyio.Event | None = None

    def mark_ended(self) -> None:
        """工作排空后结束这一生；读者还可持有这份记录等待最终帧，但不再需要近期增量。"""

        self.ended = True
        self.tail = None

    async def execute(
        self,
        method: Invokable,
        args: tuple[object, ...],
        kwargs: Mapping[str, object],
        route: Route,
        *,
        contract: CommandDescriptor | None = None,
        arguments: Mapping[str, object],
    ) -> CommandResult:
        """锁内执行、物化、公开值检查、打开的对象与消息的解析都成功后才提交；异常或取消恢复已提交公开状态。

        :param route: 以本对象为发件人，把本次记录的消息解析为投递动作，本事务待打开的对象
            也是收件人；接收方不可达时抛出。
        :param contract: 方法对应的命令描述；给出时按它解析返回值，交付的是
            解析得到的新值，本地调用方因此不持有对象内部的引用。
        :param arguments: 接纳前已经绑定、按描述解析过的参数，按参数名索引；
            ``OptionsFrom`` 的检查直接用它，同一个方法不再第二次取签名、绑定。
        """

        before = self.snapshot
        read_only = before if contract is not None and contract.read_only else None
        with recording(self.instance, read_only=read_only):
            after, changed, update, value, opens, attaches, cancels, deliveries = await self._run(method, args, kwargs, route, before, contract, arguments)
        if changed:
            self.snapshot = after
            if self.tail is not None:
                self.tail.append(update, after)
            for observer in tuple(self.observers):
                observer.publish(update, after)
        for opening in opens:
            opening.install()
        for attaching in attaches:
            attaching.install()
        for handle in cancels:
            handle._request_cancel()
        for deliver in deliveries:
            deliver()
        return CommandResult(self.object_id, value, self.snapshot, update)

    async def _run(
        self,
        method: Invokable,
        args: tuple[object, ...],
        kwargs: Mapping[str, object],
        route: Route,
        before: Snapshot,
        contract: CommandDescriptor | None,
        arguments: Mapping[str, object],
    ) -> tuple[Snapshot, bool, StateUpdate, object, tuple[PendingOpen, ...], tuple[PendingAttach, ...], tuple[SourceTask, ...], list[Delivery]]:
        """在本次事务的记录里执行方法并物化；写事务失败恢复已提交公开状态再抛出。

        只读事务的公开读写落在自己的已提交副本上（见 :ref:`记录属于事务，不属于实例`），没有碰过
        共享实例：结束时只比较副本，失败也不恢复，否则会改写同时执行的读者正在读的状态。
        """

        read_only = contract is not None and contract.read_only
        attaches: tuple[PendingAttach, ...] = ()
        try:
            if contract is not None:
                # 用已提交的表判断：拒绝的理由与界面、模型此刻看到的原因相同。
                reason = before.unavailable.get(contract.name)
                if reason is not None:
                    raise CommandUnavailableError(contract.name, reason)
                check_options(contract, arguments, self.instance)
            value = method(*args, **dict(kwargs))
            if inspect.isawaitable(value):
                value = await value
            native_operations = consume_state_operations(self.instance)
            after, update = _read_only_outcome(self, before, contract) if read_only else _materialise(self, before, contract, native_operations)
            changed = update.changed
            if contract is not None:
                value = parse_result(contract, value)
            messages = consume_messages(self.instance)
            if messages and contract is not None and contract.read_only:
                raise PublicValueError(
                    f"command {contract.name!r} is read-only (@modifies()) but sent messages",
                    phase="execution",
                    committed=False,
                )
            opens = _prepare_opens(self, contract)
            # 先取走再准备：准备到一半失败时，失败分支手里已经有它们。
            attaches = cast(tuple[PendingAttach, ...], consume_attaches(self.instance))
            _prepare_attaches(attaches, contract, opens)
            cancels = _take_cancels(self.instance, contract)
            deliveries = route(self.object_id, messages, opens)
        except BaseException:
            # 失败恢复这次读写过或就地改过的公开字段（其余本来就是已提交的值）；本次的原生
            # 操作、消息、打开与取消随事务记录一起丢弃，接上的来源经预启动取消结束。私有状态与外部
            # 作用保持方法已经造成的结果。
            if not read_only:
                restore_fields(self.instance, before._state, touched_fields(self.instance) | native_fields(self.instance))
            for attaching in (*attaches, *cast(tuple[PendingAttach, ...], consume_attaches(self.instance))):
                attaching.discard()
            raise
        return after, changed, update, value, opens, attaches, cancels, deliveries


def domain_traceback(traceback: TracebackType | None) -> TracebackType | None:
    """调用栈里从领域方法的第一帧起的那一段；没有走进领域方法时为 ``None``。

    领域从 ``_run`` 调用方法的那一处开始：它直接调出的、不在 SDK 里的那一帧。只看“第一帧不在 SDK 里”认不准：SDK 自己调
    标准库与第三方时也会失败（物化一个复制不了的值），那一帧同样不在 SDK 里。示例是使用者的样子，算领域。
    """

    called_by_run = False
    while traceback is not None:
        module = traceback.tb_frame.f_globals.get("__name__", "")
        if called_by_run and (module.partition(".")[0] != "hypermorph" or module.startswith("hypermorph.examples.")):
            return traceback
        called_by_run = traceback.tb_frame.f_code is OpenedObject._run.__code__
        traceback = traceback.tb_next
    return None


type Delivery = Callable[[], None]


def _prepare_opens(record: OpenedObject, contract: CommandDescriptor | None) -> tuple[PendingOpen, ...]:
    """取走本事务里打开的对象，逐个在同一份记录上再检查一遍；只读命令打开过就失败。"""

    opens = cast(tuple[PendingOpen, ...], consume_opens(record.instance))
    if opens and contract is not None and contract.read_only:
        raise PublicValueError(
            f"command {contract.name!r} is read-only (@modifies()) but opened {[opening.object_id for opening in opens]}",
            phase="execution",
            committed=False,
        )
    for index, opening in enumerate(opens):
        opening.prepare(opens[:index])
    return opens


def _prepare_attaches(attaches: tuple[PendingAttach, ...], contract: CommandDescriptor | None, opens: tuple[PendingOpen, ...]) -> None:
    """本事务接上的来源逐个再解析入口；只读命令接过来源就失败。"""

    if attaches and contract is not None and contract.read_only:
        raise PublicValueError(
            f"command {contract.name!r} is read-only (@modifies()) but attached sources",
            phase="execution",
            committed=False,
        )
    for attaching in attaches:
        attaching.prepare(opens)


def _take_cancels(instance: LiveObject, contract: CommandDescriptor | None) -> tuple[SourceTask, ...]:
    """本事务里取消、等这次提交才执行的来源；只读命令取消过来源就失败。"""

    cancels = cast("tuple[SourceTask, ...]", consume_cancels(instance))
    if cancels and contract is not None and contract.read_only:
        raise PublicValueError(
            f"command {contract.name!r} is read-only (@modifies()) but cancelled sources",
            phase="execution",
            committed=False,
        )
    return cancels


def _read_only_outcome(record: OpenedObject, before: Snapshot, contract: CommandDescriptor | None) -> tuple[Snapshot, StateUpdate]:
    """只读事务的结果：改过任何公开字段就失败，否则状态与不可用表都沿用已提交的。

    违规记在事务自己的视图上，命令吞掉了当场的异常也照样在这里失败。
    """

    view = read_only_view(record.instance)
    assert view is not None and contract is not None
    if changed := view.changed():
        raise PublicValueError(
            f"command {contract.name!r} is read-only (@modifies()) but changed {changed}",
            phase="execution",
            committed=False,
        )
    return before, StateUpdate((), version=before.version, since=before.version)


def _materialise(record: OpenedObject, before: Snapshot, contract: CommandDescriptor | None, operations: tuple[StateOperation, ...]) -> tuple[Snapshot, StateUpdate]:
    """物化公开面：先对照命令的改动声明，再按字段注解检查状态，最后在合格的状态上计算不可用表与冷不冷。

    越界改动一个字段是比值不合格更根本的错误：先查注解，报出的可能是另一个
    字段的值，真正的原因反而被盖住。私有入口没有命令描述，不对照声明。
    守卫与 ``@cold`` 读取公开状态，在违反注解的状态上求值可能抛出与真正原因无关的异常，
    所以状态检查在前。它们抛出的异常与状态检查失败一样，让这次提交回滚。

    交给观察者的更新优先保留方法给出的原生操作：方法用 ``self.state`` 写明的那一件事原样交出
    （什么时候这样写见 :ref:`普通 Python 与 self.state`）。从两个状态推导的差异按位置落在值不同的最深处，声明
    ``append`` 的位置（字段一级，或值里任何一层）末尾新增推导成追加。先交付要交付的原生操作，再按字段名补上从“已提交值加上
    这些操作”推导到最终值的其余操作。什么都没变时不出新版本。
    """

    appends = {field.name: field.appends for field in record.descriptor.fields if field.appends is not None}
    settled = _settle(record.instance, before, operations, appends)
    changed = frozenset(settled.changed)
    if contract is not None and contract.modifies is not None and (stray := changed.difference(contract.modifies)):
        raise PublicValueError(
            f"command {contract.name!r} changed {sorted(stray)}, which it does not declare in @modifies",
            phase="execution",
            committed=False,
        )
    _require_append_only(record, before, settled, changed)
    # 未改变的字段在上一次提交时已经检查过，只检查本次改变的顶层字段；知道改到了哪些子树的
    # 字段先只检查它们。
    check_state(record.descriptor.fields, settled.state, changed, settled.points)
    unavailable = unavailable_commands(record.instance, record.descriptor.guards)
    cold = is_cold(record.instance, record.descriptor.cold_method)
    after = Snapshot._adopt(settled.state, before.version + 1, unavailable, cold)
    delivered = tuple(operation for operation in operations if operation.path[0] in settled.delivered)
    remainder = tuple(operation for name in sorted(settled.remainder) for operation in settled.remainder[name])
    update = StateUpdate(
        delivered + remainder,
        version=after.version,
        unavailable=None if before.unavailable == after.unavailable else after.unavailable,
        cold=None if before.cold == after.cold else after.cold,
    )
    if not update.changed:
        return before, StateUpdate((), version=before.version, since=before.version)
    return after, update


def _require_append_only(record: OpenedObject, before: Snapshot, settled: _Settled, changed: frozenset[str]) -> None:
    """常驻字段只在末尾增长：上一版留在内存里的那一段原样还在，新条目都在末尾。

    条目要先落盘、再离开内存（见 :ref:`常驻与冷`）：领域删掉或改写一条，存储也许还没写下它，
    它就丢了；所以离开内存只有 :meth:`~hypermorph.runtime.Runtime.evict` 一条路，它在这次事务里记下从头上
    移出了几条，这里放过那几条。与越界改动同属提交时违反声明，同样回滚。只比较内存里的那一段，成本跟着
    ``last`` 走，不跟着整份记录走。
    """

    evicted = evicted_heads(record.instance)
    for described in record.descriptor.fields:
        if described.resident is None or described.name not in changed:
            continue
        previous = cast(list[object], before._state.get(described.name, []))[evicted.get(described.name, 0) :]
        current = settled.state.get(described.name)
        if not isinstance(current, list) or not values_equal(current[: len(previous)], previous):
            raise PublicValueError(
                f"{described.name!r} is a resident record: it only grows at its end, and entries leave memory only through Runtime.evict",
                phase="execution",
                committed=False,
            )


@dataclass
class _Settled:
    """一次写事务结算出的公开状态：从已提交状态的浅副本出发，没改的字段与它共享。"""

    state: dict[str, object]
    changed: set[str] = field(default_factory=set)
    # 原生操作要交付的字段：最终没变的字段不在这里，它的原生操作不交付。
    delivered: set[str] = field(default_factory=set)
    # 按字段推导出的其余操作：从已提交值（有原生操作时是已提交值加上它们）到最终值。
    remainder: dict[str, list[StateOperation]] = field(default_factory=dict)
    # 知道改到了哪些子树的字段，路径相对于字段：注解检查可以只看它们。
    points: dict[str, frozenset[tuple[str, ...]]] = field(default_factory=dict)


def _settle(instance: LiveObject, before: Snapshot, operations: tuple[StateOperation, ...], appends: Mapping[str, Appends]) -> _Settled:
    """结算这次事务碰过的字段，没碰过的与已提交的 Snapshot 共享。

    在守卫求值之前取定碰过的字段，守卫的读取不影响这次物化。``self.<字段>`` 读写过的
    字段看实例上的值；只经 ``self.state`` 操作的字段不看实例，从已提交值加上这些操作得到。
    两种都只为变了的部分付费，Snapshot 也不与实例共享会被原地改的对象。

    :param appends: 字段里声明了追加的位置，按字段名；没有追加声明的字段不在里面。
    """

    committed = before._state
    settled = _Settled(dict(committed))
    native = native_fields(instance)
    by_field: dict[str, list[StateOperation]] = {}
    for operation in operations:
        by_field.setdefault(operation.path[0], []).append(operation)
    touched = touched_fields(instance)
    for name in touched:
        _settle_touched(instance, name, committed, tuple(by_field.get(name, ())), settled, appends=appends.get(name))
    for name in native - touched:
        _settle_native(instance, name, committed, tuple(by_field.get(name, ())), settled, appends=appends.get(name))
    return settled


def _settle_touched(instance: LiveObject, name: str, committed: Mapping[str, object], operations: tuple[StateOperation, ...], settled: _Settled, *, appends: Appends | None) -> None:
    """读写过的字段：从基准值推导到实例上的值，得到其余操作与只为变了的部分付费的新值。

    基准值是已提交值；同一个字段也有原生操作时，是已提交值加上这些操作（应用不上时只交付
    推导出的操作）。只经 ``self.<字段>`` 的字段，推导出的操作都写在已经存在的父位置下，新值
    落在最终位置上，所以写入的位置就是要检查的位置。混合字段不行：原地插入删除会把原生操作
    写下的值挪到别的下标，写入的位置不再指着它，有没有变与检查都用两类改动点的并集。
    """

    try:
        current = read_field(instance, name)
    except AttributeError:
        if name in committed:
            settled.state.pop(name)
            settled.changed.add(name)
            settled.remainder[name] = [StateOperation.remove((name,))]
        return
    applied = _with_operations(committed, name, operations) if operations else None
    base = committed if applied is None else applied
    if name not in base:
        operation = StateOperation.replace((name,), current)
        _record(settled, name, operation._value, [operation], frozenset({(name,)}), delivered=applied is not None)
        return
    remainder, merged = field_changes(name, base[name], current, appends=appends)
    if applied is None:
        if remainder:
            # 推导出的操作写在已经存在的父位置下，写入的位置就是要检查的位置；末尾追加写的是列表，改到的却只是新的那一项。
            tails = appended_points(committed, tuple(remainder))
            _record(settled, name, merged, remainder, frozenset(tails.get(index) or operation.path for index, operation in enumerate(remainder)))
        return
    points = changed_points(committed, operations) | changed_points(applied, remainder)
    if not same_where_applied(committed, {name: merged}, points):
        _record(settled, name, merged, remainder, points, delivered=True)


def _settle_native(instance: LiveObject, name: str, committed: Mapping[str, object], operations: tuple[StateOperation, ...], settled: _Settled, *, appends: Appends | None) -> None:
    """只经原生操作改过的字段：已提交值加上这些操作就是新值，有没有变只比较操作改到的位置。"""

    applied = _with_operations(committed, name, operations)
    if applied is None:
        # 操作在实例上成立、在已提交值上应用不上：实例在这条事务之前就被事务之外改过。
        # 只能看实例上的值，从已提交值推导，不交付这些操作。
        _settle_touched(instance, name, committed, (), settled, appends=appends)
        return
    points = changed_points(committed, operations)
    if same_where_applied(committed, applied, points):
        return
    settled.changed.add(name)
    settled.delivered.add(name)
    settled.points[name] = frozenset(point[1:] for point in points)
    if name in applied:
        settled.state[name] = applied[name]
    else:
        settled.state.pop(name, None)


def _record(settled: _Settled, name: str, value: object, remainder: list[StateOperation], points: frozenset[tuple[str, ...]], *, delivered: bool = False) -> None:
    """记下一个变了的字段：新值、其余操作、要检查的子树（相对字段），以及要不要交付它的原生操作。"""

    settled.changed.add(name)
    settled.state[name] = value
    settled.remainder[name] = remainder
    settled.points[name] = frozenset(point[1:] for point in points)
    if delivered:
        settled.delivered.add(name)


def _with_operations(committed: Mapping[str, object], name: str, operations: tuple[StateOperation, ...]) -> dict[str, object] | None:
    """已提交的这个字段加上这些操作，只复制路径上的容器；应用不上时为 ``None``。"""

    base = {name: committed[name]} if name in committed else {}
    try:
        return apply_update(Snapshot._adopt(base, 0, {}), StateUpdate(operations, version=0))._state
    except (KeyError, TypeError, ValueError):
        return None
