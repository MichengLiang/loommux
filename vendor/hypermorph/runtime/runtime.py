"""对象目录、有序工作接纳与 Runtime 公共入口。

# Runtime 的资源作用域

Runtime 的上下文覆盖应用使用对象的整个期间。进入上下文时建立任务组，
来源消费、已接纳命令和共享关闭工作属于该组。调用方等待结果凭据，
等待取消保留已接纳的排队与执行。凭据将完成和领取连接，使 Runtime 排空
自己的工作并接手无人领取的失败，而不等待调用者随后执行的其他工作。

任务组的取消作用域也覆盖上下文正文。``__aenter__()`` 建立这个作用域，
``__aexit__()`` 结束它，因此两者由同一个任务执行，嵌套资源按相反顺序退出。
同步构造、``open()`` 与 ``send()`` 可以在进入之前完成；异步工作从进入之后开始：
进入之前投递的消息只记在对象上，进入时才有信箱与消费它的来源。

``aclose()`` 是关闭请求与结果等待，不是任务组的上下文退出。其他任务可以
提出请求，Runtime 所属任务组中的监督工作收束来源、已接纳调用和观察通道。
请求者取消自己的等待时，监督工作继续收尾。``aclose()`` 返回后，公共工作
已经结束；进入者随后在 ``__aexit__()`` 中等待任务组退出，并交付正文与清理
的失败。进入者的退出是拥有者的收尾，不是一次可以放弃的等待：asyncio 的原生
``Task.cancel()`` 打在上面，它照样等关闭完成、任务组退出，再交出取消
（:ref:`拥有者的退出等收尾做完`）。关闭的失败交给每一位等到它的 ``aclose()``；
没有一位等到（等待者都在失败交出之前走开了）时，它还没有人领取，由进入者在退出时
交出，不论那时关闭是否已经结束。关闭阶段与工作接纳的组合见 :ref:`身份、工作接纳与资源结束`。
"""

from __future__ import annotations

import asyncio
import inspect
import math
import secrets
from collections.abc import (
    AsyncGenerator,
    Callable,
    Coroutine,
    Iterator,
    Mapping,
    Sequence,
)
from contextlib import aclosing, contextmanager
from dataclasses import dataclass, replace
from functools import partial
from types import FunctionType, MethodType
from typing import TYPE_CHECKING, Any, Literal, cast, overload

import anyio

from hypermorph.commands import Command, CommandResult, Invokable, ObjectId
from hypermorph.failures import Failure
from hypermorph.objects.descriptors import CommandDescriptor, ObjectDescriptor, ObjectLife, ParameterDescriptor
from hypermorph.objects.live import LiveObject, current_transaction, evict_head, mark_opened, opened_as
from hypermorph.objects.public_values import PublicValueError, check_state, parse_arguments
from hypermorph.objects.reflection import describe_type
from hypermorph.objects.semantics import is_cold, unavailable_commands
from hypermorph.state import ObservationFrame, Snapshot, apply_frame

from .channel import ObjectItem, ObjectWatch, WatchEnd, _DirectoryChannel
from .executions import CommandWork
from .exits import OwnedExit
from .groups import ObjectGroup
from .lifecycle import (
    CommandArgumentsError,
    CommandNotFoundError,
    DuplicateObjectError,
    ObjectNotFoundError,
    RuntimeClosedError,
    RuntimeContextError,
    RuntimeReentrancyError,
    UndeliverableMessageError,
    _invocations,
    _source_owner,
)
from .object import Delivery, OpenedObject, PendingAttach, PendingOpen
from .sources import Source, SourceTask, _Attachment, _SourceState, entry_call, submit_entry

if TYPE_CHECKING:
    # Runtime 层不依赖客户端；具体句柄只用来写 views/observe 的类型，运行时的契约核对在函数里导入。
    from hypermorph.clients.handle import ObjectHandle

_NOTHING = object()


@dataclass(frozen=True)
class ObjectStatistics:
    """一个对象此刻的观察者与来源计数，由 :meth:`Runtime.statistics` 交出。"""

    observers: int
    """此刻登记的观察者：单对象观察、多对象观察里的成员与 HTTP 的 SSE 观察登记在同一处。"""

    sources: int
    """此刻接在这个对象上、还没有结束的来源。"""


class Runtime:
    """拥有活对象身份、有序命令、来源任务、已提交状态和观察者。"""

    def __init__(self) -> None:
        """创建尚未打开对象的 Runtime；异步资源在上下文进入时建立。"""

        self._records: dict[ObjectId, OpenedObject] = {}
        self._owned_instances: dict[int, ObjectId] = {}
        # 一生 = 这个 Runtime 的标记加打开的次序（:ref:`同一个身份，先后几生`）：标记让另一个 Runtime 发的号只比得出相等。
        self._life_runtime = secrets.token_hex(8)
        self._lives_issued = 0
        self._sources: set[SourceTask] = set()
        self._source_failures: dict[SourceTask, BaseException] = {}
        self._active: set[anyio.Event] = set()
        self._commands: set[CommandWork] = set()
        self._watches: set[ObjectWatch] = set()
        self._directory_readers: set[_DirectoryChannel] = set()
        self._phase: Literal["open", "closing", "closed"] = "open"
        self._backend_token: object | None = None
        self._owner_task_id: int | None = None
        self._task_group: anyio.abc.TaskGroup | None = None
        self._closed_event: anyio.Event | None = None
        self._close_failure: Failure | None = None
        # 关闭的失败交到过一位 aclose() 等待者手里没有。完成与领取是两件事：等待者可以在关闭结束之前走开，
        # 那时失败已经交不到它手里，只能由进入者在退出时交出（:ref:`拥有者的退出等收尾做完`）。
        self._close_failure_claimed = False
        self._entered = False

    def _bind_context(self) -> None:
        """要求异步操作处于进入 Runtime 的同一 AnyIO 后端中。"""

        if not self._entered:
            raise RuntimeContextError("enter Runtime before using asynchronous operations")
        try:
            token = anyio.lowlevel.current_token()
        except RuntimeError as error:
            raise RuntimeContextError("Runtime operations require an active AnyIO backend") from error
        if token != self._backend_token:
            raise RuntimeContextError("Runtime belongs to another AnyIO backend context")

    def _check_open(self) -> None:
        """检查生命周期；同步对象描述也遵循已建立的后端归属。"""

        if self._entered:
            self._bind_context()
        if self._phase != "open":
            raise RuntimeClosedError(f"runtime is {self._phase}")

    @property
    def is_entered(self) -> bool:
        """指示 Runtime 是否已经拥有一份 AnyIO 运行上下文。"""

        return self._entered

    @property
    def accepting(self) -> bool:
        """Runtime 是否仍在接纳工作：还没有开始关闭。

        为真时它承载的观察不会自己结束；关闭开始以后（CLOSING、CLOSED）为假，观察随排空以
        最终 Snapshot 结束。宿主据此判断传输停止时要不要自己结束观察。
        """

        return self._phase == "open"

    def _check_reentry(self, object_id: ObjectId | None = None) -> None:
        """拒绝嵌套事务，包括跨对象锁环；领域组合使用普通 Python 调用。"""

        for runtime, held_id, completion in _invocations.get():
            if runtime is self and completion in self._active:
                operation = "wait for lifecycle" if object_id is None else f"enter {object_id!r}"
                raise RuntimeReentrancyError(f"cannot {operation} from active transaction {held_id!r}")

    def _admit(self, record: OpenedObject | None = None) -> anyio.Event:
        """在等待对象锁之前接纳工作，使排队命令也属于关闭的排空责任。

        登记到 ``record`` 的工作同时属于该对象的排空责任，``close_object``
        据此只等待这个对象的工作。
        """

        self._bind_context()
        self._check_open()
        completion = anyio.Event()
        self._active.add(completion)
        if record is not None:
            record.admitted.add(completion)
        return completion

    def _complete(self, completion: anyio.Event, record: OpenedObject | None = None) -> None:
        """登记一次 Runtime 操作完成，使关闭能够排空已接纳的调用。"""

        self._active.remove(completion)
        if record is not None:
            record.admitted.discard(completion)
        completion.set()

    def open(self, object_id: ObjectId, instance: LiveObject) -> ObjectDescriptor:
        """以稳定 Runtime 身份打开一个现有 Python 实例。

        Runtime 保留确切实例，使本地代码和客户端操作同一对象。打开后，Runtime
        与来源是公共状态提交边界：在对象自己的事务之外给公开字段赋值、``send``
        或操作 ``self.state``，以 ``OutsideTransactionError`` 拒绝，本地调用经
        ``submit`` 或客户端句柄进入事务（见 :ref:`记录属于事务，不属于实例`）。打开之前
        记在实例上的消息与状态操作被丢弃。对象结束以后，实例回到本地使用。

        在事务里（命令、来源的入口、``on_complete`` 与 ``on_failure``）打开时，打开与消息一样
        记在这次事务里、随提交生效（见 :ref:`live::对象之间的消息`）：调用时照常检查并返回描述；
        提交时对象出现在目录里，事务失败时它从没出现过。提交之前它仍是普通的 Python 实例，
        同一事务里可以配置它，配置的值成为初始基线；同一事务里的 ``describe``、``objects()``
        还看不到它。提交前那一遍检查发现身份或实例已被别处占用、配置的值不满足注解时，这次
        事务失败。事务属于这个 Runtime 时，打开不因 Runtime 开始关闭而失败：关闭排空这次已接纳
        的事务，对象照常打开，随这次关闭结束。

        :param object_id: 非空且在此 Runtime 中唯一的身份。
        :param instance: 要打开的 LiveObject 实例。
        :returns: 已绑定 ``object_id`` 的公开描述。
        :raises ValueError: 对象身份为空时抛出。
        :raises DuplicateObjectError: 身份重复，或实例已被这个或另一个仍在运行的
            Runtime 持有时抛出；在事务里，同一事务已经打开过这个身份或实例也算。
        :raises PublicValueError: 初始公开状态不满足字段注解（事务之外为 ``input`` 阶段，事务里为
            ``execution`` 阶段）；只读命令（``@modifies()``）里打开。
        :raises TypeError: ``_receive`` 不能以 ``(message, sender)`` 调用。
        :raises TypeError: 守卫在初始状态上返回的既不是 ``None`` 也不是原因。
        :raises TypeError: ``@cold`` 的判断在初始状态上返回的不是 ``bool``。
        :raises RuntimeClosedError: Runtime 已关闭时抛出；属于这个 Runtime 的事务里不抛。
        """

        return self._open(object_id, instance, None)

    def _open(self, object_id: ObjectId, instance: LiveObject, group: ObjectGroup | None) -> ObjectDescriptor:
        """``open`` 与对象组的 ``open`` 共用：事务之外当场检查并装入，事务里检查后记进这次事务。"""

        transaction = current_transaction()
        if transaction is None:
            record = self._prepare(object_id, instance)
            self._install(record, group)
            return record.descriptor
        pending = cast(list[_PendingOpen], transaction.opens)
        if transaction.view is not None:
            # 先记下再拒绝：命令吞掉这个异常，提交前照样看见它（与 self.state 的 refused 同一条规则）。
            pending.append(_PendingOpen(self, object_id, instance, group, own=False))
            raise PublicValueError(f"a read-only command (@modifies()) cannot open {object_id!r}", phase="execution", committed=False)
        own = self._admits(transaction.owner)
        record = self._prepare(object_id, instance, earlier=pending, check_lifecycle=not own, phase="execution")
        # 检查通过才记：领域代码接住了 DuplicateObjectError、改走别的路，是合法的写法。
        pending.append(_PendingOpen(self, object_id, instance, group, own=own))
        return record.descriptor

    def _admits(self, owner: object) -> bool:
        """``owner`` 的事务是不是这个 Runtime 接纳的工作：是，关闭就会排空它，在里面打开的对象由关闭结束。"""

        opening = opened_as(owner)
        return opening is not None and self._records.get(opening.object_id) is opening

    def _prepare(
        self,
        object_id: ObjectId,
        instance: LiveObject,
        *,
        earlier: Sequence[PendingOpen] = (),
        check_lifecycle: bool = True,
        phase: Literal["input", "execution"] = "input",
    ) -> OpenedObject:
        """打开前的全部检查，建好对象记录，不改动任何东西。

        :param earlier: 同一事务里在它之前打开、还没提交的对象：身份与实例同样不能重复。
        :param check_lifecycle: 检查 Runtime 仍在接纳工作；这个 Runtime 自己的事务里不查（见 :meth:`open`）。
        :param phase: 初始状态不满足注解时 ``PublicValueError`` 的阶段：事务之外的打开没有执行任何命令。
        """

        if check_lifecycle:
            self._check_open()
        if not object_id:
            raise ValueError("object_id cannot be empty")
        if object_id in self._records or any(opening.runtime is self and opening.object_id == object_id for opening in earlier):
            raise DuplicateObjectError(f"object ID already exists: {object_id}")
        instance_key = id(instance)
        if instance_key in self._owned_instances:
            owner = self._owned_instances[instance_key]
            raise DuplicateObjectError(f"object is already open as {owner}")
        if any(opening.instance is instance for opening in earlier):
            raise DuplicateObjectError("object is already being opened in this transaction")
        if (elsewhere := opened_as(instance)) is not None:
            # 两个 Runtime 各有一把对象锁，同一个实例上就会同时跑两条写事务。
            raise DuplicateObjectError(f"object is already open as {elsewhere.object_id} in another Runtime")
        descriptor = replace(describe_type(type(instance)), object_id=object_id)
        initial = instance.snapshot()
        try:
            check_state(descriptor.fields, initial, frozenset(initial))
        except PublicValueError as error:
            # 首帧基线也是公开状态；不满足注解的初始值若被打开，描述从第一帧起
            # 就与状态矛盾。事务之外的打开尚未执行任何命令，因此按输入失败交付。
            raise PublicValueError(str(error), phase=phase, committed=False) from error
        # 首帧基线就带着第一张不可用表与冷不冷；守卫与 @cold 在已经合格的初始状态上求值。
        unavailable = unavailable_commands(instance, descriptor.guards)
        cold = is_cold(instance, descriptor.cold_method)
        entry = getattr(instance, "_receive", None)
        if callable(entry):
            _require_receive_signature(object_id, entry)
        return OpenedObject(
            object_id=object_id,
            instance=instance,
            descriptor=descriptor,
            snapshot=Snapshot(initial, version=0, unavailable=unavailable, cold=cold),
            observers=set(),
            receive=entry if callable(entry) else None,
        )

    def _install(self, record: OpenedObject, group: ObjectGroup | None) -> None:
        """把检查过的记录放进目录；对象从这一刻起开着，领到它的一生。不会失败：事务在提交那一刻调用它。"""

        self._lives_issued += 1
        record.descriptor = replace(record.descriptor, life=ObjectLife(self._life_runtime, self._lives_issued))
        self._records[record.object_id] = record
        self._owned_instances[id(record.instance)] = record.object_id
        # 最后一步：读初始状态、求守卫都在它之前，打开前留下的记录不属于任何 Runtime 事务。
        mark_opened(record.instance, record)
        self._publish_directory()
        # 关闭期间提交的打开（已接纳的事务照常提交）不再起信箱：来源已经接不上，发给它的消息
        # 与发给既有对象的一样不再交付，对象随这次关闭结束。
        if record.receive is not None and self._entered and self._phase == "open":
            self._attach_mailbox(record)
        if group is not None:
            group._adopt(record.object_id, record.instance)

    def send(self, object_id: ObjectId, message: object) -> None:
        """从任何事务之外向对象投递一条消息，例如应用装配或测试。

        事务之内使用 :meth:`hypermorph.LiveObject.send`，使消息随提交投递。
        Runtime 进入之前投递的消息记在对象上，进入时按投递顺序先交给对象，
        排在进入以后投递的消息前面。

        :param object_id: 接收对象的身份。
        :param message: 交给接收方 ``_receive`` 的值。
        :raises ObjectNotFoundError: 对象没有打开。
        :raises UndeliverableMessageError: 对象没有 ``_receive`` 入口。
        :raises RuntimeClosedError: Runtime 已经关闭。
        """

        self._record(object_id)
        for deliver in self._route(None, ((object_id, message),)):
            deliver()

    def _route(self, sender: ObjectId | None, messages: Sequence[tuple[ObjectId, object]], opening: Sequence[PendingOpen] = ()) -> list[Delivery]:
        """在提交前解析全部接收方；任何一条无法投递，整组都不投递。

        ``opening`` 是发送方这次事务里打开、等提交的对象：它们在投递之前装入（见 :ref:`live::对象之间的消息`），
        同一事务发给它们的消息有收件人。

        信箱不设容量上限：投递发生在发送方的事务里，事务里不能等待，有界
        信箱满了只能阻塞发送方或丢掉一条已经提交的消息。消息量由领域规则
        约束。

        这里不检查 Runtime 是否仍在接纳工作。关闭会排空已接纳的命令，这些
        命令照常提交；它们发出的消息进入的信箱已经没有消费者，投递时被丢弃，
        而不是让一条已接纳的命令因为关闭而失败。
        """

        deliveries: list[Delivery] = []
        waiting = {pending.object_id: pending.record for pending in opening if pending.runtime is self and pending.record is not None}
        for target, message in messages:
            record = self._records.get(target) or waiting.get(target)
            if record is None:
                raise UndeliverableMessageError(f"message receiver is not open: {target}")
            if record.receive is None:
                raise UndeliverableMessageError(f"{target} has no _receive entry for messages")
            deliveries.append(partial(_post, record, (message, sender)))
        return deliveries

    def _attach_mailbox(self, record: OpenedObject) -> None:
        """建对象的信箱，先放进进入之前投递的消息，再作为对象来源交给 Runtime；消费、顺序和关闭随之由来源承担。"""

        assert record.receive is not None
        record.mailbox, receive = anyio.create_memory_object_stream[object](math.inf)
        for letter in record.early_mail:
            record.mailbox.send_nowait(letter)
        record.early_mail.clear()
        # 信箱逐封交出 (消息, 发件人)，入口以两个参数接收；其余与使用者接上的来源相同。
        self._attach(receive, record.receive, on_complete=None, on_failure=None, spread=True)

    def describe(self, object_id: ObjectId) -> ObjectDescriptor:
        """返回已打开对象的公开描述。"""

        return self._record(object_id).descriptor

    def objects(self) -> tuple[ObjectDescriptor, ...]:
        """按对象身份排序返回所有已打开对象的描述。"""

        self._check_open()
        return self._directory()

    def _directory(self) -> tuple[ObjectDescriptor, ...]:
        return tuple(self._records[object_id].descriptor for object_id in sorted(self._records))

    def _publish_directory(self) -> None:
        # 打开与结束都在这里同步发布，不检查生命周期：关闭期间排空的事务里打开的对象也要让读者看见。
        # 纳入目录的观察与目录的读者一样跟上：它把目录排进同一条通道（:ref:`目录在同一份观察里`）。
        watching = [watch for watch in self._watches if watch.directory]
        if self._directory_readers or watching:
            current = self._directory()
            for reader in self._directory_readers:
                reader.publish(current)
            for watch in watching:
                watch._publish_directory(current)

    async def directory(self) -> AsyncGenerator[tuple[ObjectDescriptor, ...]]:
        """产生此刻开着的对象的描述，先是当前的目录，之后每次有对象打开或结束以后的目录。

        目录是一份最终一致的值（见 :ref:`目录也是一份最终一致的值`）：读得慢的读者直接拿到最新的一份，
        一个对象在两份之间打开又结束，可以不出现。命令里打开的对象随提交出现，失败的事务里
        打开的从不出现。一个对象结束、又以同一个身份打开，两件事之间读者没来得及读，产出的
        目录列着与上一份同样的身份，也照样产出：每一项带着它的一生（:ref:`同一个身份，先后几生`），看的人
        比一生就知道那是新的一个。每一项按身份排序，与 :meth:`objects` 相同。

        Runtime 关闭时，读者取走最后一份目录以后结束。

        :raises RuntimeClosedError: Runtime 已经开始关闭，在第一次读取时抛出。
        :raises RuntimeReentrancyError: 在事务里读取：等待的目录变化可能正等这次事务提交。
        """

        self._bind_context()
        self._check_reentry()
        self._check_open()
        reader = _DirectoryChannel(self._directory())
        self._directory_readers.add(reader)
        try:
            while (current := await reader.receive()) is not None:
                yield current
        finally:
            self._directory_readers.discard(reader)

    def statistics(self, object_id: ObjectId) -> ObjectStatistics:
        """返回对象此刻的观察者与来源计数。

        与 AnyIO、Trio 同步原语的 ``statistics()`` 一样，这是给调试与测试的此刻读数：要等计数
        变化时在 ``fail_after`` 里轮询，Runtime 不为计数的变化另发通知。

        Runtime 关闭以后仍可读：关闭以最终状态结束每个观察、取消每个来源，对象记录留着，
        读到的是零。``close_object`` 结束的对象离开目录，不再可读。

        事务里接上、那次事务还没提交的来源不算：它还没开始消费（见 :meth:`attach`）。

        :param object_id: 对象身份。
        :raises ObjectNotFoundError: 没有以这个身份打开的对象，或它已由 ``close_object`` 结束。
        """

        # 不经 _record：那里先检查 Runtime 仍在接纳，关闭以后的读数就读不到了。
        try:
            record = self._records[object_id]
        except KeyError as error:
            raise ObjectNotFoundError(f"unknown object ID: {object_id}") from error
        return ObjectStatistics(observers=len(record.observers), sources=len(record.sources))

    async def snapshot(self, object_id: ObjectId) -> Snapshot:
        """返回对象最近一次提交的完整状态。"""

        self._bind_context()
        record = self._record(object_id)
        self._check_reentry(object_id)
        completion = self._admit(record)
        try:
            async with record.lock.shared():
                return record.snapshot
        finally:
            self._complete(completion, record)

    async def invoke(self, command: Command) -> CommandResult:
        """接纳公开命令，由 Runtime 执行，调用方领取完整提交结果。

        参数绑定与取消检查先于接纳。接纳后排队和执行属于 Runtime；
        调用方取消自己的等待，完成凭据继续保存结果，宿主接手未领取失败。

        描述是公开调用的边界：名字先在描述里查，描述之外的名字在碰实例之前
        以同一句拒绝。按名字先取实例属性会让远端给出的任意字符串求值 property，
        报错也会随名字在实例上的样子而不同，调用方借此就能试探实例上有哪些名字。
        描述里的命令按描述解析参数和返回值（见 :ref:`公开值：类型与交付阶段相接`）。

        :raises CommandNotFoundError: 名字不在对象的描述里。
        """

        self._bind_context()
        record = self._record(command.object_id)
        contract = next((c for c in record.descriptor.commands if c.name == command.name), None)
        if contract is None:
            raise CommandNotFoundError(f"{command.object_id!r} does not expose command {command.name!r}")
        method = cast(Invokable, getattr(record.instance, command.name))
        args, kwargs = command.arguments()
        if contract.caller is not None:
            kwargs = _with_caller(command, contract.caller, kwargs)
        return await self._invoke_callable(command.object_id, method, args, kwargs, contract=contract)

    async def _invoke_callable(
        self,
        object_id: ObjectId,
        method: Invokable,
        args: tuple[object, ...],
        kwargs: Mapping[str, object],
        *,
        contract: CommandDescriptor | None = None,
    ) -> CommandResult:
        """在对象锁内执行一个方法，并原子提交它造成的公开状态变化。

        只读命令（``@modifies()``）与其他只读事务共享对象锁，其余命令与私有入口
        独占；请求按到达顺序生效（见 :ref:`只读事务与写事务`）。

        ``contract`` 是方法对应的命令描述。给出时，参数在接纳之前按描述解析，
        返回值在提交之前按描述解析（见 :ref:`公开值：类型与交付阶段相接`）。私有入口没有
        描述，它们的参数来自应用自己的装配而不是公开调用方；它们造成的状态
        变化仍在提交前按字段注解检查。

        :raises CommandArgumentsError: 参数无法按方法签名绑定。
        :raises CommandUnavailableError: 取得对象锁时，命令在已提交的不可用表里。
        :raises PublicValueError: 参数不满足注解（``input``），或者交出的状态、
            返回值不满足注解（``execution``，事务已回滚）。
        """

        self._bind_context()
        record = self._record(object_id)
        self._check_reentry(object_id)
        method_signature = _signature(method)
        try:
            bound = method_signature.bind(*args, **dict(kwargs))
        except TypeError as error:
            raise CommandArgumentsError(str(error)) from error
        if contract is not None:
            # 参数的形状不依赖对象状态，所以在接纳前判断：不合格的命令不进入
            # 排队，也不占用关闭时的排空责任。
            bound = parse_arguments(contract, bound)
            args, kwargs = bound.args, bound.kwargs
        await anyio.lowlevel.checkpoint_if_cancelled()
        completion = self._admit(record)
        work = CommandWork(completion, anyio.Event())
        self._commands.add(work)

        async def execute() -> None:
            # 任务组持有执行的取消范围；调用者等待的 CancelScope 不成为执行
            # 所有者。执行失败先写凭据，独立命令因此仍能继续运行和提交。
            token = _invocations.set(((self, object_id, completion),))
            try:
                held = record.lock.shared() if contract is not None and contract.read_only else record.lock.exclusive()
                async with held:
                    work.result = await record.execute(method, args, kwargs, self._route, contract=contract, arguments=bound.arguments)
            except BaseException as error:
                work.error = error
            finally:
                _invocations.reset(token)
                self._complete(completion, record)

        assert self._task_group is not None
        work.task = self._task_group.start_soon(execute, name=f"hypermorph-{object_id}")
        try:
            await completion.wait()
            work.claimed = True
            if work.error is not None:
                raise work.error
            assert work.result is not None
            return work.result
        finally:
            work.disposition.set()
            if work.claimed:
                self._commands.discard(work)

    def attach(
        self,
        source: Source,
        *,
        into: Invokable,
        on_complete: Invokable | None = None,
        on_failure: Invokable | None = None,
    ) -> SourceTask:
        """将异步来源接到对象的入口上，由 Runtime 任务组逐项通过对象事务提交。

        ``into`` 是已打开对象的绑定方法，可以用 ``functools.partial`` 预先绑定
        参数（例如来源的身份）；Runtime 从方法找到对象，方法不属于本 Runtime 中
        已打开的对象时拒绝。来源仍由应用创建；
        Runtime 的任务组持有消费任务，SourceTask 交付其结束结果。正常耗尽并完成
        来源清理后才调用 ``on_complete``。AnyIO 取消可能在 ``__anext__()`` 的
        等待中展开来源生成器；来源若在自己的 ``finally`` 中异步清理，应当用
        ``CancelScope(shield=True)`` 保护该清理。SDK 会屏蔽显式 ``aclose()``
        调用，来源生成器自身的清理作用域由来源负责。

        来源也可以是交出异步可迭代对象的异步上下文管理器，例如
        :func:`~hypermorph.clients.remote_views`：消费任务进入它、迭代它交出的值、
        再退出它，连接随来源结束（:ref:`交出迭代器的上下文也是来源`）。

        来源执行或清理以错误结束时，失败作为唯一参数提交给 ``on_failure``，由领域
        解释它；那一刻没有等待者的失败，Runtime 当场写进日志。两者的规则见
        :ref:`失败当场被看见，解释在接线时声明`。

        在事务里（命令、来源的入口、``on_complete`` 与 ``on_failure``）接上的来源与消息一样随提交
        生效（见 :ref:`live::对象之间的消息`）：调用时照常检查并当场交回句柄，入口可以属于同一事务里打开的
        对象；提交以后才开始消费。事务失败时来源从没开始消费：句柄以 ``CANCELLED`` 结束，Runtime 照
        开始之前就被取消的来源关闭它的迭代器，两个回调都不调用。所以同一事务里等不到来源产出任何
        东西，在事务里等来源正文造成的事件或连接会一直等下去；``wait()`` 因同样的道理以
        ``RuntimeReentrancyError`` 拒绝。提交前那一遍解析发现入口的对象已经结束时，这次事务失败。
        事务属于这个 Runtime 时，接上不因 Runtime 开始关闭而失败：关闭排空这次事务，来源一项也不
        消费，句柄以 ``CANCELLED`` 结束。

        :param source: 产生对象输入的异步来源，或交出它的异步上下文管理器。
        :param into: 接收每项输入的入口。
        :param on_complete: 来源及其迭代器清理成功后提交的入口，属于同一个对象。
        :param on_failure: 来源以错误结束时接收这份失败的入口，属于同一个对象。
        :returns: 可取消或等待的来源句柄。
        :raises TypeError: 入口不是 LiveObject 的绑定方法。
        :raises ObjectNotFoundError: 入口所属的对象没有在本 Runtime 中打开；在事务里，同一事务打开的
            对象也算。
        :raises PublicValueError: 在只读命令（``@modifies()``）里接上来源。
        :raises RuntimeClosedError: Runtime 已经关闭；属于这个 Runtime 的事务里不抛。
        """

        self._bind_context()
        transaction = current_transaction()
        if transaction is None:
            return self._attach(source, into, on_complete=on_complete, on_failure=on_failure, spread=False)
        pending = cast(list[PendingAttach], transaction.attaches)
        if transaction.view is not None:
            # 先记下再拒绝：命令吞掉这个异常，提交前照样看见它（与 open 同一条规则）。
            pending.append(_RefusedAttach())
            raise PublicValueError("a read-only command (@modifies()) cannot attach a source", phase="execution", committed=False)
        own = self._admits(transaction.owner)
        opening = cast(list[PendingOpen], transaction.opens)
        attachment = _Attachment(self, into, on_complete=on_complete, on_failure=on_failure, spread=False, opening=opening, check_lifecycle=not own)
        # 关闭已经开始时（只可能是这个 Runtime 自己的事务）句柄带着取消意图，提交时一项也不消费。
        state = _SourceState(anyio.Event(), anyio.Event(), attachment.object_id, owner=None, cancel_requested=self._phase != "open")
        handle = SourceTask(self, state)
        # 句柄从这一刻属于 Runtime：关闭的取消意图写给它，关闭也等它结束。提交以后才属于对象。
        self._sources.add(handle)
        pending.append(_PendingAttach(self, handle, attachment, source, own=own))
        return handle

    def _attach(
        self,
        source: Source,
        into: Invokable,
        *,
        on_complete: Invokable | None,
        on_failure: Invokable | None,
        spread: bool,
    ) -> SourceTask:
        attachment = _Attachment(self, into, on_complete=on_complete, on_failure=on_failure, spread=spread)
        owner = self._record(attachment.object_id)
        state = _SourceState(anyio.Event(), anyio.Event(), owner.object_id, owner=owner)
        handle = SourceTask(self, state)
        self._sources.add(handle)
        owner.sources.add(handle)
        try:
            state.task = self._start_source(_consumer(handle, attachment, source))
        except BaseException:
            self._sources.discard(handle)
            owner.sources.discard(handle)
            raise
        return handle

    async def submit(self, entry: Invokable, /, *args: object, **kwargs: object) -> CommandResult:
        """通过入口所属对象的事务调用一次入口，私有入口也可以。

        应用用它在事务外把结论交回对象，例如观察线断开后让信号机落回停车。
        返回之前，这次提交已经进了这个对象这一生上每一份已登记观察的槽：在同一个 Runtime 里，等到它返回的一方
        此后才发起的读取读到的这个对象不早于这次提交（:ref:`提交返回以后读到的版本`）。

        :param entry: 已打开对象的绑定方法，可以是 ``functools.partial``。
        :raises TypeError: 入口不是 LiveObject 的绑定方法。
        :raises ObjectNotFoundError: 入口所属的对象没有在本 Runtime 中打开。
        :raises RuntimeClosedError: Runtime 已经关闭。
        """

        self._bind_context()
        return await submit_entry(self, entry, args, kwargs)

    async def evict(self, object_id: ObjectId, field: str, count: int) -> None:
        """把常驻字段 ``field`` 头上的 ``count`` 条移出内存。

        只对声明了 :class:`~hypermorph.objects.fields.Resident` 的字段有效；只从头上移；移完以后至少还留
        ``last`` 条。它是那个对象上的一次短事务，交给观察者的是头上的 ``remove``。哪几条已经落盘，
        Runtime 不知道，由调用方担保：只有在条目写下以后才调用它（见 :ref:`常驻与冷`）。
        领域自己不能删改常驻字段里的条目，提交时拒绝；离开内存只有这一条路。

        :param object_id: 对象身份。
        :param field: 声明了 ``Resident`` 的状态字段。
        :param count: 移出几条，至少一条。
        :raises TypeError: 字段没有声明 ``Resident``，或对象没有这个字段。
        :raises ValueError: ``count`` 小于 1，或会让内存里少于 ``last`` 条；此时什么都没有移出。
        :raises RuntimeReentrancyError: 在事务里调用：它要进入那个对象的事务。
        :raises ObjectNotFoundError: 对象没有打开。
        """

        self._bind_context()
        self._check_reentry(object_id)
        record = self._record(object_id)
        described = next((item for item in record.descriptor.fields if item.name == field), None)
        if described is None or described.resident is None:
            raise TypeError(f"{object_id!r}.{field} is not a resident record (Resident): only resident entries leave memory")
        last = described.resident.last
        if isinstance(count, bool) or not isinstance(count, int) or count < 1:
            raise ValueError(f"evict moves at least one entry, got count={count!r}")

        def evict_in_transaction() -> None:
            # 在对象锁里按已提交的长度判断：等锁期间可能又追加了条目，调用方算的是它看到的那一份。
            present = len(cast(list[object], record.snapshot._state[field]))
            if present - count < last:
                raise ValueError(f"evicting {count} of {present} entries from {object_id!r}.{field} would leave fewer than last={last} in memory")
            evict_head(record.instance, field, count)

        await self._invoke_callable(object_id, evict_in_transaction, (), {})

    def _start_source(self, function: Callable[[], Coroutine[Any, Any, None]]) -> anyio.TaskHandle[None]:
        """在 Runtime 所有的任务组中启动一个来源工作项。"""

        self._bind_context()
        self._check_open()
        if self._task_group is None:
            raise RuntimeContextError("Runtime task group is not active")
        return self._task_group.start_soon(function)

    def _spawn(self, handle: SourceTask, attachment: _Attachment, source: Source) -> None:
        """为事务里接上的来源起消费任务，不检查生命周期：事务在提交那一刻或失败时调用它，此后不再有失败点。"""

        assert self._task_group is not None
        handle._state.task = self._task_group.start_soon(_consumer(handle, attachment, source))

    async def watch(self, object_id: ObjectId, *, catch_up: bool = False) -> AsyncGenerator[ObservationFrame]:
        """先产生完整 Snapshot，再产生已提交的更新或替代基线。

        每个观察者拥有一个槽。读取速度低于提交速度时，读者下一次取到的直接接到此刻：
        默认读法是最新的完整 Snapshot，``catch_up=True`` 时是一份从它手里的版本接到此刻的
        追赶更新，近期增量接不上才是 Snapshot（:ref:`跟不上的读者：近期增量与基线`）；关闭过程
        不等待它消费已经过时的中间帧。对象或 Runtime 结束时，最后一项
        是最终状态。这是 :meth:`watch_objects` 只加入一个对象、在它结束时停止
        的情形。

        :param catch_up: 用追赶读法：读者在线的另一头，一份基线要按它的全部字节付钱。
        :raises ObjectNotFoundError: 对象没有打开，在第一次读取时抛出。
        """

        with self.watch_objects(catch_up=catch_up) as watch:
            await watch.add(object_id)
            async for item in watch:
                # 只加入了一个对象，没有纳入目录：每一项都是这个对象的。
                assert isinstance(item, ObjectItem)
                if isinstance(item.content, WatchEnd):
                    return
                yield item.content

    @contextmanager
    def watch_objects(self, *, catch_up: bool = False) -> Iterator[ObjectWatch]:
        """建立一份对象组可以变化的观察，上下文结束时注销全部对象。

        观察开始时组是空的，由 :meth:`ObjectWatch.add` 加入对象。Runtime 关闭时
        先以最终基线结束每个对象，再结束这份观察（见 :ref:`一份观察里的对象会变化`）。
        注销只是同步登记，所以这是普通上下文管理器。

        :param catch_up: 用追赶读法（:ref:`两种读法，由建观察的一方说`）：编码过线的读者落后时
            拿一份追赶更新，不拿整份基线。进程内的读者用默认读法，拿基线只是一个引用。
        :raises RuntimeClosedError: Runtime 已经开始关闭。
        """

        self._check_open()
        watch = ObjectWatch(self, catch_up=catch_up)
        self._watches.add(watch)
        try:
            yield watch
        finally:
            self._watches.discard(watch)
            watch._close()

    @overload
    def observe(self, object_id: ObjectId, *, as_type: None = None) -> AsyncGenerator[Snapshot]: ...

    @overload
    def observe[S: Mapping[str, Any]](self, object_id: ObjectId, *, as_type: type[ObjectHandle[S]]) -> AsyncGenerator[Snapshot[S]]: ...

    async def observe(self, object_id: ObjectId, *, as_type: type[ObjectHandle[Any]] | None = None) -> AsyncGenerator[Snapshot[Any]]:
        """产生对象的完整状态：先是当前基线，之后每次提交后的状态。

        :meth:`watch` 交付原始帧，观察者要自己把更新应用到基线上；对象之间
        观察彼此时，需要的通常是完整状态。本方法在 Runtime 一侧完成这一步，
        客户端的 ``ObjectHandle.observe`` 是同一种视图。读者慢时中间状态被
        合并（见 :ref:`跳过中间提交后的基线`），产生的状态可能跳过版本，
        但不会倒退；Runtime 或对象关闭时，最后一项是最终状态。

        ``as_type`` 给出应用生成的具体句柄时，Snapshot 的状态类型是句柄的 ``State``，
        第一次取值前按 ``client.get(as_type=...)`` 的同一份契约核对。

        :param object_id: 被观察对象的身份。
        :param as_type: 应用生成的具体句柄类型，见 :meth:`views`。
        :raises ContractMismatchError: 对象的公开定义与 ``as_type`` 声明的契约不同。
        """

        if as_type is not None:
            self._require_contract(object_id, as_type)
        current: Snapshot | None = None
        async with aclosing(self.watch(object_id)) as frames:
            async for frame in frames:
                current = apply_frame(current, frame)
                yield current

    @overload
    def views[T](self, object_id: ObjectId, project: Callable[[Mapping[str, Any]], T], *, as_type: None = None) -> AsyncGenerator[T]: ...

    @overload
    def views[S: Mapping[str, Any], T](self, object_id: ObjectId, project: Callable[[S], T], *, as_type: type[ObjectHandle[S]]) -> AsyncGenerator[T]: ...

    async def views(self, object_id: ObjectId, project: Callable[[Any], object], *, as_type: type[ObjectHandle[Any]] | None = None) -> AsyncGenerator[object]:
        """产生对象完整状态的投影，只在投影变化时产出。

        一个对象观察另一个对象时，关心的通常只是对方状态的一部分。投影取出
        这一部分，只有它变化时才产出，观察者的入口因此不会被无关字段的提交
        唤醒。这与 React 的 ``useEffect(effect, deps)`` 是同一种关系：投影是
        依赖数组。把产出交给 :meth:`hypermorph.runtime.Runtime.attach`，
        就是一根“看”的线：源对象投影的每次变化成为观察者的一次提交。

        投影读取的是 :meth:`observe` 交付的完整状态，可能比源对象晚，但不会
        倒退，也不会看到半次提交；源对象或 Runtime 结束时，产出随之结束。
        等到一次 :meth:`submit` 返回的一方，此后才发起的读取读到的投影不早于那次提交，所以串行地办
        待办、交回的结论把那一件移出待办的循环，不会再看见它（:ref:`提交返回以后读到的版本`）。

        同一进程里投影收到的就是领域值。省略 ``as_type`` 时投影的参数是
        ``Mapping[str, Any]``；给出应用生成的具体句柄时，参数类型是句柄的 ``State``，
        第一次取值前按 ``client.get(as_type=...)`` 的同一份契约核对。写法与
        :func:`~hypermorph.clients.remote_views` 相同，同一个投影因此可以在一座楼里的看与
        跨进程的看之间搬用，类型检查也在两边各核一次（见 :ref:`值的形状`）。

        :param object_id: 被观察对象的身份。
        :param project: 从状态 mapping 取出观察者关心的部分；mapping 只读，读出的值是副本。
        :param as_type: 应用生成的具体句柄类型。
        :raises ContractMismatchError: 对象的公开定义与 ``as_type`` 声明的契约不同。
        """

        seen: object = _NOTHING
        async with aclosing(self.observe(object_id, as_type=as_type)) as states:
            async for state in states:
                # 只读视图：投影读到哪个字段才复制哪个，看一个字段的投影不为整份状态付费。
                view = project(state.state)
                if view != seen:
                    seen = view
                    yield view

    def _require_contract(self, object_id: ObjectId, as_type: type[ObjectHandle[Any]]) -> None:
        # 与 client.get(as_type=) 同一份核对：同一个具体句柄在本地与 remote_views 之间搬用时，契约在两边成立。
        # 只有给了 as_type 才需要客户端的契约模块，在这里导入，Runtime 层其余部分不依赖客户端。
        from hypermorph.clients.contracts import require_contract
        from hypermorph.clients.handle import handle_descriptor

        require_contract(handle_descriptor(as_type), self.describe(object_id))

    async def close_object(self, object_id: ObjectId) -> None:
        """结束一个对象：离开目录，取消它的来源，排空它的工作，以最终状态结束观察。

        这是 :meth:`aclose` 作用于单个对象的形式。顺序与 Runtime 关闭相同::

            取消意图写入这个对象的全部来源，身份离开目录
                → 新的命令、观察、消息和来源以 ObjectNotFoundError 拒绝
            → 来源完成清理
            → 已接纳、仍在锁前排队的命令与观察照常完成
            → 每个观察者收到最终状态，观察流结束

        取消意图在身份离开目录之前同步写入：来源在每次提交前检查取消意图，
        因此不会撞上已经不在目录里的对象，以取消而不是错误结束。最终状态在
        排空之后发布，正在排队建立的观察也能收到它。

        观察者的流结束，对应 Erlang 中监视者收到的 ``DOWN`` 与 XState 中
        订阅者收到的 ``complete``：观察方据此知道这个对象已经不在了。

        关闭会等待这个对象的命令完成，所以不能在任何事务里调用，否则事务
        持有的锁可能正是要等待的那一把。

        Runtime 已经结束时直接返回，正在关闭时屏蔽地等到关闭完成再返回：Runtime 的关闭
        已经让每个对象以最终状态结束，这次清理要的终态已经成立或即将成立；关闭的失败归
        关闭它的一方领取，这里不交付。调用者是这个 Runtime 的来源时不等：关闭要等来源
        结束，来源再等关闭就互相等住了。

        结束这一生是调用者拥有的收尾：asyncio 的原生 ``Task.cancel()`` 打断不了它，等完以后
        才交出取消（:ref:`拥有者的退出等收尾做完`）。

        :param object_id: 要结束的对象。
        :raises ObjectNotFoundError: Runtime 还在接纳，而对象没有打开。
        :raises RuntimeReentrancyError: 在事务里调用，或来源结束它自己喂的这一生。
        """

        self._bind_context()
        self._check_reentry(object_id)
        if self._phase != "open":
            await self._closed_by_runtime()
            return
        record = self._record(object_id)
        self._refuse_feeding_source(record)
        sources = tuple(record.sources)
        for handle in sources:
            handle._request_cancel()
        record.closing = anyio.Event()
        del self._records[object_id]
        del self._owned_instances[id(record.instance)]
        self._publish_directory()
        # 记录已经摘出目录：被打断以后只能接着等这一生的完成，重调 close_object 可能撞上以同名打开的下一生。
        ending = OwnedExit(None)
        try:
            for handle in sources:
                await ending.wait(handle._wait_finished)
            for completion in tuple(record.admitted):
                await ending.wait(completion.wait)
            record.mark_ended()
            for observer in tuple(record.observers):
                observer.close(record.snapshot)
            record.observers.clear()
            if record.mailbox is not None:
                record.mailbox.close()
        finally:
            record.closing.set()
        ending.deliver("object close")

    def _refuse_feeding_source(self, record: OpenedObject) -> None:
        """当前上下文里的来源正喂着 ``record`` 这一生时拒绝结束它。

        结束要等这一生的来源收尾，而这个来源在等结束返回；结束屏蔽取消，外层期限也打不断，所以只能在
        取消任何来源、摘掉任何登记之前认出这个环。按同一生（``OpenedObject``）认，不按身份：同名重开的
        下一生不是它喂的。
        """

        source = _source_owner.get()
        if source is not None and source[0] is self and source[1].owner is record and not source[1].finished:
            raise RuntimeReentrancyError(f"a source cannot close the object it feeds: {record.object_id!r}")

    async def _closed_by_runtime(self) -> None:
        source = _source_owner.get()
        if self._phase == "closed" or (source is not None and source[0] is self):
            return
        assert self._closed_event is not None
        ending = OwnedExit(None)
        await ending.wait(self._closed_event.wait)
        ending.deliver("object close")

    def object_group(self) -> ObjectGroup:
        """返回一个对象组：在 ``async with`` 里打开的对象由组的退出结束（见 :ref:`对象由打开它的块结束`）。"""

        return ObjectGroup(self)

    def _record(self, object_id: ObjectId) -> OpenedObject:
        """读取对象记录，并统一检查 Runtime 生命周期和对象身份。"""

        self._check_open()
        try:
            return self._records[object_id]
        except KeyError as error:
            raise ObjectNotFoundError(f"unknown object ID: {object_id}") from error

    async def aclose(self) -> None:
        """停止接纳、取消来源、排空命令并以最终基线结束观察。"""

        self._request_close()
        assert self._closed_event is not None
        await self._closed_event.wait()
        if self._close_failure is not None:
            self._close_failure_claimed = True
            self._close_failure.deliver()

    def _request_close(self) -> None:
        """检查调用者能否关闭；第一位请求者开始关闭：同步记下来源的取消意图，再起关闭监督。"""

        self._bind_context()
        self._check_reentry()
        source = _source_owner.get()
        if source is not None and source[0] is self and not source[1].finished:
            raise RuntimeReentrancyError("a source cannot close its own Runtime")
        assert self._task_group is not None
        # No await occurs between the phase check and starting the supervisor. Cooperative
        # task scheduling therefore lets the first closer claim the transition without a
        # second lock whose only purpose would be to protect this synchronous section.
        if self._phase == "open":
            self._phase = "closing"
            # 关闭阶段与来源任务可能在同一调度点竞争。先同步记录取消意图，
            # 再启动监督任务，避免来源因看见 closing 而自行结束并被误报为完成。
            for handle in tuple(self._sources):
                handle._request_cancel()
            self._task_group.start_soon(self._finish_close, name="hypermorph-close")

    async def shutdown(self) -> None:
        """从宿主边界收束 Runtime，汇合已进入和待进入的上下文路径。

        应用通常通过 ``async with Runtime()`` 拥有上下文，并由宿主在结束时请求
        ``aclose()``。HTTP 等外部宿主还需要处理 Runtime 尚未进入上下文的启动
        失败路径；这个入口把已进入和待进入两种状态统一为同一个关闭动作。
        """

        if self._entered:
            await self.aclose()
        elif self._phase == "open":
            async with self:
                await self.aclose()

    async def _finish_close(self) -> None:
        """在 Runtime 任务组中收束工作，并保留全部清理错误。"""

        errors: list[BaseException] = []
        try:
            with anyio.CancelScope(shield=True):
                errors.extend(await self._close_sources())
                errors.extend(await self._drain_work())
                # 排空的事务里接上的来源（它们不因关闭而失败，见 attach）可能是在上面那一遍之后才登记的：
                # 再等一遍，它们的清理失败也随这次关闭交付。
                errors.extend(await self._close_sources())
        except BaseException as error:
            # 监督自己意外失败，完成也照样交出：关闭者在等这个事件，进入者的退出更是屏蔽地等它，不交就永远等下去。
            # 失败随关闭交付，不再抛进任务组，否则同一份失败经任务组的退出又交一遍。
            errors.append(error)
        finally:
            # 观察者、目录读者与信箱的另一头正在等这几步的结束：上面哪一步意外失败了都照做（:ref:`拥有者的退出等收尾做完`
            # 的交付几条）。它们不 await，屏蔽作用域外做也不会被取消打断。
            errors.extend(self._end_for_waiters())
            self._phase = "closed"
            if errors:
                self._close_failure = Failure.of(BaseExceptionGroup("Runtime close failures", errors))
            assert self._closed_event is not None
            self._closed_event.set()

    def _end_for_waiters(self) -> list[BaseException]:
        """关闭里有人在等的结束：对象标为结束、观察与目录读者以最终状态结束、信箱关上、来源的失败汇入；一段失败不挡下一段。"""

        errors: list[BaseException] = []
        for record in self._records.values():
            record.mark_ended()
        try:
            errors.extend(self._end_observations())
        except BaseException as error:
            errors.append(error)
        try:
            self._close_mailboxes()
        except BaseException as error:
            errors.append(error)
        errors.extend(self._source_failures.values())
        self._source_failures.clear()
        return errors

    def _close_mailboxes(self) -> None:
        # 与 close_object 相同，发送端在最终帧之后关；接收端是信箱这条来源的迭代器，来源结束时已经关了。
        # Runtime 整体结束时对象不经过 close_object，不关就只剩 __del__ 兜底。
        for record in self._records.values():
            if record.mailbox is not None:
                record.mailbox.close()

    async def _close_sources(self) -> list[BaseException]:
        errors: list[BaseException] = []
        handles = tuple(self._sources)
        for handle in handles:
            handle._request_cancel()
        for handle in handles:
            try:
                await handle._wait_finished()
            except BaseException as error:
                errors.append(error)
        return errors

    async def _drain_work(self) -> list[BaseException]:
        errors: list[BaseException] = []
        for completion in tuple(self._active):
            try:
                await completion.wait()
            except BaseException as error:
                errors.append(error)
        for work in tuple(self._commands):
            await work.completion.wait()
            # 等待者只完成自己的调用领取，其之后的应用工作仍归调用者。
            await work.disposition.wait()
            if work.error is not None and not work.claimed:
                errors.append(work.error)
        self._commands.clear()
        return errors

    def _end_observations(self) -> list[BaseException]:
        errors: list[BaseException] = []
        for record in self._records.values():
            for observer in tuple(record.observers):
                try:
                    observer.close(record.snapshot)
                except BaseException as error:
                    errors.append(error)
            record.observers.clear()
        # 组可以为空，观察不能由“所有对象都结束”推断结束；对象的最终状态已经
        # 放进各自的槽，读者取完以后观察结束。一份观察、一个目录读者的结束失败，不挡后面的读者等到结束。
        for ending in (*(watch._finish for watch in tuple(self._watches)), *(reader.finish for reader in tuple(self._directory_readers))):
            try:
                ending()
            except BaseException as error:
                errors.append(error)
        return errors

    async def __aenter__(self) -> Runtime:
        """进入并拥有 Runtime 的 AnyIO 任务组。

        内部任务组的作用域跨越本方法、调用者的上下文正文与 ``__aexit__()``，
        因此这两个上下文方法成对管理它。所有权见 :ref:`资源跟随上下文::Runtime 的资源作用域`。
        """

        if self._entered or self._phase != "open":
            raise RuntimeContextError("Runtime can only be entered once while open")
        try:
            self._backend_token = anyio.lowlevel.current_token()
            self._owner_task_id = anyio.get_current_task().id
        except RuntimeError as error:
            raise RuntimeContextError("Runtime requires an active AnyIO backend") from error
        task_group = anyio.create_task_group()
        await task_group.__aenter__()
        self._task_group = task_group
        self._closed_event = anyio.Event()
        self._entered = True
        for record in self._records.values():
            if record.receive is not None:
                self._attach_mailbox(record)
        return self

    async def __aexit__(self, exc_type: object, exc: object, traceback: object) -> bool:
        """关闭工作后在进入上下文的任务内结束任务组。"""

        if not self._entered or self._task_group is None:
            return False
        if anyio.get_current_task().id != self._owner_task_id:
            raise RuntimeContextError("Runtime context must exit in its owning task")
        ending = OwnedExit(exc if isinstance(exc, BaseException) else None)
        await self._exit_resources(ending)
        ending.deliver("Runtime exit failures")
        return False

    async def _exit_resources(self, ending: OwnedExit) -> None:
        """进入者等关闭完成、退出任务组；关闭的失败与作用域清理的失败、途中的原生取消都记进 ``ending``。"""

        assert self._task_group is not None
        task_group = self._task_group
        # 屏蔽待退出的任务组自身，清理仍在原作用域内执行；若另建内层作用域，
        # 直接退出任务组便会跳过内层，破坏取消作用域的栈顺序。
        task_group.cancel_scope.shield = True
        try:
            if self._phase != "closed":
                try:
                    self._request_close()
                except BaseException as error:
                    ending.add(error)
                else:
                    assert self._closed_event is not None
                    # 等的是关闭监督交出的完成，不是 aclose() 的等待：原生取消打断以后接着等同一个关闭，监督只起一次。
                    await ending.wait(self._closed_event.wait)
            # 不论进入者到来时关闭结束没有：aclose() 的等待者可能在失败交出之前就走开了，这份失败只剩进入者能交。
            # 已经交到一位等待者手里的不再交，那位等待者已经接手（正文里 await runtime.aclose() 是常见的写法）。
            if self._close_failure is not None and not self._close_failure_claimed:
                self._close_failure_claimed = True
                ending.add(self._close_failure.error.with_traceback(self._close_failure.traceback))
            # 任务组只退出一次。到这里它的子任务都已收尾，原生取消落在汇合上时同样记下，等任务组退出完再交。
            try:
                await task_group.__aexit__(None, None, None)
            except asyncio.CancelledError as cancel:
                ending.cancelled(cancel)
            except BaseException as error:
                ending.add(error)
        finally:
            self._entered = False


def _with_caller(command: Command, parameter: ParameterDescriptor, kwargs: Mapping[str, object]) -> Mapping[str, object]:
    """把请求的调用者填进命令声明的调用者参数（见 :class:`~hypermorph.objects.fields.Caller`）。

    调用者是请求的事实，不是客户端可以填写的参数：客户端在参数里写它，与连接声明的
    调用者就成了两个说法，所以拒绝。请求没有调用者时，参数有默认值就取默认值，没有
    默认值的命令在接纳之前被拒绝，领域方法不会以一个空名字执行。

    :raises CommandArgumentsError: 参数里写了调用者参数，或者命令要知道调用者而请求没有。
    """

    if parameter.name in kwargs:
        raise CommandArgumentsError(f"{command.name!r}: {parameter.name!r} is filled by the caller of the request, not passed as an argument")
    if command.caller is None:
        if not parameter.has_default:
            raise CommandArgumentsError(f"{command.name!r} records who invokes it: declare a caller on the connection")
        return kwargs
    return {**kwargs, parameter.name: command.caller}


def _post(record: OpenedObject, message: object) -> None:
    """把消息放进对象的无界信箱；Runtime 还没进入、信箱还没建时记在对象上；接收端已随关闭结束时丢弃消息。"""

    if record.mailbox is None:
        record.early_mail.append(message)
        return
    try:
        record.mailbox.send_nowait(message)
    except (anyio.BrokenResourceError, anyio.ClosedResourceError):
        pass


def _require_receive_signature(object_id: ObjectId, entry: Invokable) -> None:
    """信箱以 ``(message, sender)`` 调用入口；签名不符在打开时报告，而不是等第一条消息。"""

    try:
        inspect.signature(entry).bind(None, None)
    except TypeError as error:
        raise TypeError(f"{object_id}: _receive must accept (message, sender): {error}") from None


# describe_type 在打开对象时已把接收者的类留在进程级缓存里。同一类、同一名字至多留一个函数：
# 下次查找会放下已经替换或删除的旧函数；删除后若无人再查，此条目仍留在缓存里。
_BOUND_SIGNATURES: dict[tuple[type[LiveObject], str], tuple[FunctionType, inspect.Signature]] = {}


def _signature(method: Invokable) -> inspect.Signature:
    """只缓存能从 LiveObject 的类上静态认出的绑定方法；其他入口现场取。"""

    if isinstance(method, MethodType) and isinstance(method.__self__, LiveObject) and isinstance(method.__func__, FunctionType):
        return _method_signature(type(method.__self__), method, method.__func__)
    return inspect.signature(method)


def _method_signature(cls: type[LiveObject], method: MethodType, function: FunctionType) -> inspect.Signature:
    name = function.__name__
    key = (cls, name)
    current = inspect.getattr_static(cls, name, None)
    cached = _BOUND_SIGNATURES.get(key)
    if cached is not None:
        if cached[0] is not current:
            _BOUND_SIGNATURES.pop(key, None)
        elif current is function:
            return cached[1]
    signature = inspect.signature(method)
    # 临时绑定的入口不归类持有，即使它与某个类方法同名也不能进进程级缓存。
    if current is function:
        _BOUND_SIGNATURES[key] = (function, signature)
    return signature


def _consumer(handle: SourceTask, attachment: _Attachment, source: Source) -> Callable[[], Coroutine[Any, Any, None]]:
    """消费任务的正文：消费来源，再把结果存进句柄。"""

    state = handle._state

    async def deliver() -> None:
        # 先登记任务已进入消费函数；预启动取消只设置意图，避免 AnyIO
        # 在任务首次运行前取消它，使来源迭代器永远没有机会执行 aclose()。
        state.started_event.set()
        error: BaseException | None = None
        cancelled = False
        cancelled_class = anyio.get_cancelled_exc_class()
        try:
            await attachment.consume(source, state)
        except cancelled_class:
            cancelled = True
        except BaseException as failure:
            error = failure
        # 结果保存在来源凭证中，任务组可继续持有其他来源；领取与未领取失败
        # 的归属由 SourceTask 和 Runtime 处理，见 :ref:`消费任务与来源结果`。
        handle._finish(
            error,
            cancelled=cancelled or (state.cancel_requested and error is None),
        )

    return deliver


@dataclass(eq=False)
class _PendingOpen:
    """事务里打开、等这次提交的对象（见 :ref:`live::对象之间的消息`）：调用时检查过，提交前再检查一遍，提交时装入。"""

    runtime: Runtime
    object_id: ObjectId
    instance: LiveObject
    group: ObjectGroup | None
    # 这次事务是不是 runtime 自己接纳的工作；是，就不因它开始关闭而失败（见 Runtime.open）。
    own: bool
    # 提交前那一遍检查建好的记录：提交时装入的就是它，路由也据此把它当作收件人。
    record: OpenedObject | None = None

    def prepare(self, earlier: Sequence[PendingOpen]) -> None:
        """提交前再检查一遍：调用之后，身份或实例可能已被别处占用，实例可能被配置过，组可能已经退出。"""

        if self.group is not None and not self.group._accepting:
            raise RuntimeError(f"the object group ended before this transaction committed; {self.object_id!r} would have nobody to end it")
        self.record = self.runtime._prepare(self.object_id, self.instance, earlier=earlier, check_lifecycle=not self.own, phase="execution")

    def install(self) -> None:
        assert self.record is not None
        self.runtime._install(self.record, self.group)


@dataclass(eq=False)
class _PendingAttach:
    """事务里接上、等这次提交才开始消费的来源（见 :meth:`Runtime.attach`）：句柄已经交出，提交前再解析入口。"""

    runtime: Runtime
    handle: SourceTask
    attachment: _Attachment
    source: Source
    # 这次事务是不是 runtime 自己接纳的工作；是，就不因它开始关闭而失败（见 Runtime.attach）。
    own: bool
    # 提交前那一遍解析找到的对象记录：目录里的，或同一事务里打开、刚准备好的。
    owner: OpenedObject | None = None

    def prepare(self, opening: Sequence[PendingOpen]) -> None:
        """调用之后入口的对象可能已经结束；同一事务里打开的对象此刻才有记录。"""

        object_id = entry_call(self.runtime, self.attachment._into, (), {}, opening=opening, check_lifecycle=not self.own)[0]
        owner = self.runtime._records.get(object_id)
        if owner is None:
            owner = next(opened.record for opened in opening if opened.runtime is self.runtime and opened.object_id == object_id)
        self.owner = owner

    def install(self) -> None:
        assert self.owner is not None
        state = self.handle._state
        state.owner = self.owner
        self.owner.sources.add(self.handle)
        if self.runtime._phase != "open":
            # 关闭期间提交（已接纳的事务照常提交）：来源不再开始消费，与不再起信箱同一条。
            state.cancel_requested = True
        self.runtime._spawn(self.handle, self.attachment, self.source)

    def discard(self) -> None:
        # 事务没有提交：来源没开始过，但可能需要收尾，Runtime 照开始之前就被取消的来源关闭它。
        self.handle._state.cancel_requested = True
        self.runtime._spawn(self.handle, self.attachment, self.source)


class _RefusedAttach:
    """只读事务里被拒绝的 attach 留下的记号：提交前据此判违规；没有句柄，什么也不用做。"""

    def prepare(self, opening: Sequence[PendingOpen]) -> None:
        pass

    def install(self) -> None:
        pass

    def discard(self) -> None:
        pass
