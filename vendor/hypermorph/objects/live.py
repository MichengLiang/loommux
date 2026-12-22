"""领域对象保存公开 Python 字段；显式状态操作物化值并留下增量，Runtime 提交方法的结果。

# 对象之间的消息

一个对象的方法不能等待另一个对象：方法持有自己的对象锁，再进入另一份
事务就会形成嵌套，两个对象互相等待时成为锁环，Runtime 以
``RuntimeReentrancyError`` 拒绝。对象之间的请求因此用消息表达。

方法调用 :meth:`LiveObject.send` 时，消息先记录在本次事务里。Runtime 在
提交成功后按记录顺序投递，事务失败或公开状态回滚时一并丢弃。消息与状态
变化因此同生共死：接收方不会收到一条来自“没有发生过”的事务的消息，
提交成功的事务也不会少发一条消息。分布式系统称这种安排为事务发件箱。

在事务里打开一个对象（:meth:`hypermorph.runtime.Runtime.open`、对象组的 ``open``）与发一条
消息是同一类事：事务在自己之外造成的、别人看得见的作用。打开因此也记在本次事务里：调用时
照常检查，身份重复、初始状态不满足注解、``_receive`` 签名不对都在写错的那一行报错；提交前
在同一份记录上再检查一遍，其间身份或实例被别处占用、对象组已经退出，就让这次事务失败；提交
时对象与这次提交同时出现在目录里，然后才投递消息，同一事务发给新对象的消息因此有收件人。
事务失败时这次打开随记录一起丢弃，目录、``/objects`` 与观察都不曾见到它，也没有留下要释放
的身份。提交之前它仍是普通的 Python 实例：同一事务里可以配置它，配置的值成为初始基线。

接上一个来源（:meth:`hypermorph.runtime.Runtime.attach`）也是这一类事：来源向对象的入口提交状态，
``Runtime.statistics`` 也数得到它。事务里的 ``attach`` 因此同样记在本次事务里：调用时照常检查入口，
写错在那一行报错，并当场交回 ``SourceTask``；入口可以属于同一事务里打开的对象；提交前在同一份记录上
再解析一遍入口；提交时先装入打开的对象，再开始消费，最后投递消息。事务失败时来源从没开始消费：
句柄以 ``CANCELLED`` 结束，Runtime 照开始之前就被取消的来源关闭它的迭代器，``on_complete`` 与
``on_failure`` 都不调用。

取消一个来源（``SourceTask.cancel()``）也是这一类事：来源停下，对象从此收不到它的输入。事务里的取消
因此记在本次事务里，提交时执行：排在开始消费接上的来源之后、投递消息之前，同一事务里接上又取消的来源
于是一项也不消费。事务失败时取消随记录丢弃，来源照常在跑。Runtime 自己的取消（关闭、``close_object``）
不经任何事务：它们可能恰好发生在另一个 Runtime 的事务里，不能随那次事务的失败作废。

接收方定义 ``_receive(message, sender)`` 入口。``sender`` 是发出消息的对象
身份；应用或测试在事务之外经 :meth:`hypermorph.runtime.Runtime.send` 投递时为
``None``。需要回复的请求直接回信给 ``sender``，回复是另一条消息，发送方不必在
消息里写自己的名字。Runtime 为接收方维护一只信箱，按到达顺序逐条提交，每条
消息是一次普通事务，接收方在其中也可以继续发送。打开对象时 Runtime 检查
``_receive`` 能否以这两个参数调用，写错立即报错，而不是等第一条消息到达。

# 记录属于事务，不属于实例

消息、``self.state`` 的原生操作、事务里打开的对象、接上的来源与取消记在本次事务自己的记录里（Runtime 用
``recording()`` 开启），而不是实例上。同一对象的只读命令可以同时执行（见 :ref:`只读事务与写事务`），记在实例
上的记录会被另一条命令取走，一条命令的违规就会算到另一条头上。方法在事务里派生
的子任务继承同一份记录，但只在事务进行期间：事务结束时记录随之失效，活得更久的
子任务此后的写入不再算作这次事务的，它此后的打开、接来源与取消也就是事务之外的，当场生效。只读命令
不发送消息、不打开对象，也不接上或取消来源：它陈述自己什么都不提交，Runtime 按执行失败拒绝发了消息的只读
命令；打开、接来源与取消在那一行就被拒绝，命令吞掉了那个异常也照样失败。来源的消费任务不属于派出它的
事务：来源正文写对象的字段，与别的任务一样在对象自己的事务之外。

打开之前，对象只是一个普通的 Python 实例：测试与本地试用直接调用它的方法。
``self.state`` 操作就地生效，不留记录：本地没有谁读它们，打开时也只会被丢弃，记下来只会
随调用次数增长。事务之外发出的消息记在实例上，Runtime 打开对象时丢弃。要看对象这一步
发出了什么，用 :func:`take_sent` 取出记下的消息：按发出顺序，取过即清空，与 Runtime 在
提交时取走它们是同一个语义。对象打开以后它拒绝：消息属于发出它的那次事务，提交后由
Runtime 投递，在事务之外或事务里面取走，都会让一次提交少发消息。打开以后，
Runtime 是公开状态唯一的提交边界。这时在对象自己的事务之外 ``send``、做
``self.state`` 操作或给公开字段赋值，不会成为一次提交，却会留在实例上，被下一条
无关命令的物化当作它的改动交付出去，或被它的失败回滚无声抹掉；所以这三条路都以
:class:`OutsideTransactionError` 当场拒绝，实例不被改动。在别的对象的事务里改它也
属于这种情形，对象之间用消息。对象结束（``close_object`` 或 Runtime 关闭）以后，
实例回到本地使用。

原地修改公开字段里的嵌套容器（``self.items.append(...)``）不经过赋值，在事务之外
拦不住；它留在实例上，被下一条经 ``self.<字段>`` 读写过这个字段的命令的物化当作它的
改动交付，或被碰过这个字段的命令失败时的回滚抹掉。只用 ``self.state`` 操作这个字段的
命令从已提交值出发，看不见它。

写事务只看它碰过的字段。领域代码经 ``self.<字段>`` 读或写一个公开字段，或者对它做
``self.state`` 操作，这个字段就算这条事务碰过；读也算，读出的容器可能被原地改。物化只
比较、复制碰过的字段，失败也只恢复它们；没碰过的字段与上一次提交共享，一次提交的成本
因此跟着这次改动走，不跟着状态大小走。SDK 自己为检查参数、物化而做的读取不算碰过。
``self.state`` 操作就地改实例上的那个字段，不复制整个字段；物化时这个字段的新值由已提交
值加上这些操作得到（只复制路径上的容器），有没有变只比较操作改到的位置，所以 Snapshot
与实例从不共享对象。一条事务里改了又改回的字段不进更新，它的原生操作也不交付。
由此有一条合同：公开字段的改动以经过这个字段为准。经私有属性、或经别住同一个对象的
另一个公开字段去改（例如 ``self._by_id[k]`` 就是 ``self.items`` 里的那个元素），Runtime
看不见：不提交，失败也不回滚。这种写法在此之前也不可靠：任何一次 ``self.state`` 操作
或回滚都把公开字段换成新的对象，别名从此指向孤儿。经 ``self.<字段>`` 原地改嵌套容器
照常提交，因为读这个字段就碰过了它。

只读事务看到的公开视图也属于事务。只读命令与其他只读事务同时执行，若都读写同一个
实例，一条命令的违规写入会被另一条读到，结束时比较实例也分不清是谁改的，被点名的
可能是无辜的那条。所以在只读事务里，公开字段读到的是这条事务自己的已提交状态副本，
第一次读到某个字段时从已提交的 Snapshot 复制；赋值与原地修改都只落在副本上，
``self.state`` 被拒绝。结束时只比较这条事务碰过的副本：改过任何一个，就是这条命令
违规，按执行失败拒绝，命令自己吞掉了异常也一样。共享实例没有被碰过，失败也不恢复它，
同时执行的读者读到的始终是已提交状态。剩下一处看不见：私有属性与公开容器指向同一个
对象时（例如 ``self._by_id[k]`` 就是 ``self.items`` 里的那个元素），经私有别名的写入
落在共享实例上，副本的比较查不出来。
"""

from __future__ import annotations

import copy
import weakref
from collections.abc import Iterable, Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from functools import cache
from typing import ClassVar, Protocol

from hypermorph.state import Snapshot, StateOperation
from hypermorph.state.patch import apply_operation
from hypermorph.state.values import values_equal

from .descriptors import ObjectDescriptor
from .fields import PublicField, read_field
from .public_values import PublicValueError
from .reflection import RESERVED_PUBLIC_METHODS, _class_attribute, _declared_annotations, describe_type


class OutsideTransactionError(Exception):
    """对象已经打开，却在它自己的事务之外 ``send``、操作 ``self.state`` 或给公开字段赋值时抛出。

    抛出时实例没有被改动。消息说明是哪种情形、该改走哪条路：打开以后在事务之外
    调用，经 ``runtime.submit`` 或客户端句柄；在另一个对象的事务里，用 ``self.send``；
    启动这个任务的事务已经结束，同样经 ``runtime.submit``（见 :ref:`记录属于事务，不属于实例`）。
    """


@dataclass(eq=False)
class _ReadOnlyView:
    """只读事务看到的公开状态：已提交状态的私有副本，按字段在第一次读到时复制。

    只读命令与其他只读事务同时执行。它们若都读写同一个实例，一条命令的违规写入会被
    同时执行的另一条读到，结束时的比较也分不清是谁改的。副本取自已提交的 Snapshot，
    不取自实例，所以读者看到的正是已提交状态；赋值与原地修改都只落在这条事务自己的
    副本上，比较副本就知道是不是这条命令改的。
    """

    committed: Snapshot
    copies: dict[str, object] = field(default_factory=dict)
    # self.state 在只读事务里被拒绝；命令吞掉那个异常，违规仍记在这里。
    refused: set[str] = field(default_factory=set)

    def read(self, name: str) -> object:
        if name not in self.copies:
            self.copies[name] = self.committed[name]
        return self.copies[name]

    def write(self, name: str, value: object) -> None:
        self.copies[name] = value

    def changed(self) -> list[str]:
        """这条事务改过的公开字段：副本与已提交状态不同的，加上用过 ``self.state`` 的。"""

        differing = {name for name, value in self.copies.items() if not values_equal(self.committed[name], value)}
        return sorted(differing | self.refused)


@dataclass(eq=False)
class _Records:
    owner: object
    operations: list[StateOperation] = field(default_factory=list)
    messages: list[tuple[str, object]] = field(default_factory=list)
    # 写事务里领域代码经 self.<字段> 读写过的公开字段：物化看实例上的值（见 :ref:`记录属于事务，不属于实例`）。
    touched: set[str] = field(default_factory=set)
    # 经 self.state 操作就地改过的公开字段：物化时从已提交值加上这些操作得到新值。
    native: set[str] = field(default_factory=set)
    # 事务里打开、等这次提交的对象；元素由 Runtime 建（它知道怎样检查与装入），这一层只保管与交出。
    # 只读事务里被拒绝的打开也记在这里，提交前据此判它违规。
    opens: list[object] = field(default_factory=list)
    # 事务里接上、等这次提交才开始消费的来源；与 opens 一样由 Runtime 建，只读事务里被拒绝的也记下。
    attaches: list[object] = field(default_factory=list)
    # 事务里取消、等这次提交才执行的来源句柄（SourceTask）；只读事务里被拒绝的也记下，提交前据此判它违规。
    # 不并进 attaches：那份记录说的是接上的来源，取消一个已有的来源不是接上。
    cancels: list[object] = field(default_factory=list)
    # Runtime.evict 在这次事务里从常驻字段头上移出的条数：只许追加的检查据此放过头上这几条。
    # 领域自己的 self.state.remove 不记在这里，所以领域删头上的条目照样被拒绝。
    evicted: dict[str, int] = field(default_factory=dict)
    active: bool = True
    view: _ReadOnlyView | None = None


@dataclass(eq=False)
class _Outbox:
    """对象没有打开时，事务之外发出的消息；由 :func:`take_sent` 读出。

    只有消息：本地的 ``self.state`` 操作已经就地生效，它们的记录没有读者。
    """

    owner: object
    messages: list[tuple[str, object]] = field(default_factory=list)


_transaction: ContextVar[_Records | None] = ContextVar("hypermorph_transaction", default=None)


@contextmanager
def recording(owner: LiveObject, *, read_only: Snapshot | None = None) -> Iterator[None]:
    """在当前上下文里为 ``owner`` 开一份事务记录，退出时丢弃没有取走的部分。

    :param read_only: 只读事务的已提交状态；给出时公开字段的读写落在它的私有副本上
        （见 :ref:`记录属于事务，不属于实例`）。
    """

    records = _Records(owner, view=None if read_only is None else _ReadOnlyView(read_only))
    token = _transaction.set(records)
    try:
        yield
    finally:
        # 派生的子任务复制了这份上下文，可能活过事务；失效以后它的写入不再算作事务里的。
        records.active = False
        _transaction.reset(token)


@contextmanager
def outside_transaction() -> Iterator[None]:
    """在这段上下文里不属于任何事务。

    来源的消费任务用它：任务复制派出它的那份上下文，里面可能还有一份在进行的事务；来源正文的写入若算进
    那次事务，就会随别人的提交一起提交（见 :ref:`记录属于事务，不属于实例`）。
    """

    token = _transaction.set(None)
    try:
        yield
    finally:
        _transaction.reset(token)


class _Opening(Protocol):
    """Runtime 为打开的对象保存的那份记录；对象层只读这三项。"""

    @property
    def object_id(self) -> str: ...
    @property
    def instance(self) -> object: ...
    @property
    def ended(self) -> bool: ...


# SDK 写进实例字典的键用 LiveObject 的名字改编形式（类体里写 ``self.__opened`` 就是它），
# 这是 PEP 8 为“避免与子类撞名”给的写法：领域子类的单下划线名字归领域，SDK 不占。
# 不用以实例为键的 WeakKeyDictionary：dataclass 子类不可哈希，按值哈希的子类会让两个
# 相等的实例共用一份标记。
_OPENED = "_LiveObject__opened"
_OUTSIDE = "_LiveObject__outside"


def opened_as(instance: object) -> _Opening | None:
    """实例此刻被哪一份打开记录持有；没有被打开时为 ``None``。

    实例上只存记录的弱引用，三项都成立才算打开：记录还在、记录持有的正是这个实例、
    对象还没有结束。弱引用使被丢弃、从未进入的 Runtime 不会把实例永远锁住；比较
    ``instance`` 使 ``copy.copy`` 得到的副本不被当成已打开；``deepcopy`` 把弱引用当作
    原子值，不会顺着它复制整个 Runtime。
    """

    ref = vars(instance).get(_OPENED)
    record = ref() if isinstance(ref, weakref.ref) else None
    if record is None or record.instance is not instance or record.ended:
        return None
    return record


@cache
def _guard_public_fields(cls: type[LiveObject]) -> None:
    """给类的每个公开字段装上 :class:`~hypermorph.objects.fields.PublicField`。

    哪些名字是公开字段只由 ``describe_type`` 决定。打开时才装：只有打开的实例需要
    这道检查，打开之前描述器对读写都是透明的。
    """

    for described in describe_type(cls).fields:
        if isinstance(cls.__dict__.get(described.name), PublicField):
            continue
        inner = _class_attribute(cls, described.name)
        if isinstance(inner, PublicField):
            inner = inner.inner
        setattr(cls, described.name, PublicField(described.name, inner))


class StateAccess:
    """向一个 LiveObject 应用显式结构化状态更新。

    默认写普通 Python，由 Runtime 按位置推导操作。业务上是一件事、按位置推导会摊成许多条时（往头上插、
    重排、整个换掉一条嵌套记录），用 ``self.state.replace`` 等方法写明那一件事（见 :ref:`普通 Python 与 self.state`）。
    操作就地应用到实例上的字段，本地读取立刻看到结果；Runtime 提交时把同样的操作应用到已提交状态上，
    交给观察者的就是这些操作本身。
    """

    def __init__(self, owner: LiveObject) -> None:
        """绑定状态访问器所属的 LiveObject。

        :param owner: 持有实际状态字段的对象。
        """

        self._owner = owner

    def _apply(self, operation: StateOperation) -> None:
        """先确认能做，再把操作就地应用到它所在的那个字段；在事务里还记下原生更新。被拒绝或失败时实例不动。

        只读事务里拒绝：它陈述过自己什么都不提交，而操作会直接写共享实例。
        只处理路径的第一段那个字段，不复制它：一条操作要么整条成立、要么在改动之前失败
        （见 :func:`~hypermorph.state.patch.apply_operation`），所以失败时实例原样不动。字符串
        追加等会得到新对象，结果写回实例字典。对象没有打开时不记：本地的操作没有读者。

        路径的第一段不是公开字段时拒绝，对象有没有打开都一样：物化只看公开字段，收下它就没有落处，
        命令照报成功（:ref:`路径定位与字段表达`）。
        """

        records = _records(self._owner, f"self.state.{operation.kind}({'/'.join(operation.path)!r})")
        if records is not None and records.view is not None:
            records.view.refused.add(operation.path[0])
            raise PublicValueError(
                f"a read-only command (@modifies()) cannot use self.state.{operation.kind}({'/'.join(operation.path)!r})",
                phase="execution",
                committed=False,
            )
        name = operation.path[0]
        fields = [described.name for described in describe_type(type(self._owner)).fields]
        if name not in fields:
            given = name if len(operation.path) == 1 else operation.path
            raise PublicValueError(
                f"self.state.{operation.kind}({given!r}) names no public field of {type(self._owner).__name__} "
                f"(public fields: {', '.join(map(repr, fields)) or 'none'}); "
                "a path starts with a public field, and a nested one is written 'field.key' or ('field', 'key')",
                phase="execution",
                committed=False,
            )
        working: dict[str, object] = {}
        try:
            working[name] = read_field(self._owner, name)
        except AttributeError:
            pass
        apply_operation(working, operation)
        restore_fields(self._owner, working, (name,), copy_values=False)
        if records is not None:
            records.native.add(name)
            records.operations.append(operation)

    def replace(self, path: str | tuple[str, ...], value: object) -> None:
        """写入状态路径；缺失或为 None 的中间位置创建字典，数组位置按 JSON Pointer 定位。

        :param path: 公开字段的名字；嵌套路径写成 ``"jobs.a"`` 或 ``("jobs", "a")``，键里有点号时用元组。
        :param value: 替换后的值。
        :raises PublicValueError: 路径的第一段不是公开字段时抛出。
        :raises TypeError: 路径中间节点不是 mapping 时抛出。
        """

        self._apply(StateOperation.replace(path, value))

    def append(self, path: str | tuple[str, ...], value: object) -> None:
        """向字符串字段追加片段，或向列表字段追加一个元素。

        :param path: 公开字段的名字或嵌套路径，写法同 :meth:`replace`。
        :param value: 字符串片段或列表元素。
        :raises PublicValueError: 路径的第一段不是公开字段时抛出。
        :raises KeyError: 状态路径不存在时抛出。
        :raises TypeError: 当前值与追加值不符合字符串或列表语义时抛出。
        """

        self._apply(StateOperation.append(path, value))

    def set(self, path: str | tuple[str, ...], value: object) -> None:
        """设置状态路径，创建缺失或为 None 的中间字典；数组位置使用字符串段。

        :param path: 公开字段的名字或嵌套路径，写法同 :meth:`replace`。
        :param value: 写入该条目的值。
        :raises PublicValueError: 路径的第一段不是公开字段时抛出。
        :raises TypeError: 路径中间节点不是 mapping 时抛出。
        """

        self._apply(StateOperation.set(path, value))

    def remove(self, path: str | tuple[str, ...]) -> None:
        """删除状态路径定位的字段、mapping 条目或数组位置。

        :param path: 公开字段的名字或嵌套路径，写法同 :meth:`replace`。
        :raises PublicValueError: 路径的第一段不是公开字段时抛出。
        :raises KeyError: 路径不存在时抛出。
        """

        self._apply(StateOperation.remove(path))


class LiveObject:
    """自动物化公开状态的 Python 对象基类。

    公开注解属性构成 Snapshot 字段，公开方法构成命令候选。应用创建子类实例，
    再交由 Runtime 打开，由 Runtime 管理身份、顺序、提交和观察。

    单下划线名字归领域子类：Runtime 用到的对象层机制是本模块以实例为参数的函数，
    SDK 写在实例上的标记用名字改编后的键，都不占领域的命名空间。

    LiveObject 自带的公开成员 ``snapshot``、``describe``、``send`` 不能被子类占用
    （方法、类属性与字段注解都算）：Runtime 在实例上调用 ``snapshot``，领域方法靠
    ``send`` 发消息，三者也都不会成为命令；占用时 class 语句以 ``TypeError`` 拒绝，
    说出撞上的名字。``state`` 可以作公开字段名，这时 ``self.state`` 就是那个字段，
    ``self.state.set`` 等原生状态操作不可用。
    """

    public_errors: ClassVar[tuple[type[Exception], ...]] = ()

    def __init_subclass__(cls, **kwargs: object) -> None:
        # 不拒绝的话，同名方法会悄悄从命令里消失（反射跳过这几个名字），snapshot 还会让
        # Runtime.open 调到领域的东西而崩成看不懂的错误。class 语句执行时是最早能说出来的地方。
        super().__init_subclass__(**kwargs)
        taken = RESERVED_PUBLIC_METHODS & (set(vars(cls)) | set(_declared_annotations(cls)))
        if taken:
            names = ", ".join(repr(name) for name in sorted(taken))
            raise TypeError(f"{cls.__qualname__} defines {names}: LiveObject's own public members, which the Runtime and the object's own methods rely on; give the domain's member another name")

    def snapshot(self) -> dict[str, object]:
        """返回所有公开注解状态字段组成的独立完整视图。

        深拷贝使调用方能够独立编辑导出的嵌套列表和字典，实例保留自己的状态。
        HTTP 传输通过 wire 层把快照组织为 JSON 载荷。

        :returns: 与对象当前公开状态分离的字典。
        """

        descriptor = describe_type(type(self))
        return {field.name: copy.deepcopy(getattr(self, field.name)) for field in descriptor.fields}

    def describe(self) -> ObjectDescriptor:
        """返回此实例对应的确定性公开对象描述。

        :returns: 从实例所属类反射得到的字段与命令描述。
        """

        return describe_type(type(self))

    @property
    def state(self) -> StateAccess:
        """返回写明一次结构化更新的状态访问器；什么时候用它见 :ref:`普通 Python 与 self.state`。

        只有显式 ``self.state`` 操作会进入原生更新记录；普通属性赋值仍由
        Runtime 推导变化，只看这次事务经 ``self.<字段>`` 读写过的字段。
        """

        # 不缓存在实例上：StateAccess 只持有 owner，缓存省不下什么，却会被 copy.copy
        # 带进副本，副本的操作写回原对象。
        return StateAccess(self)

    def send(self, target: str, message: object) -> None:
        """记录一条发给另一个对象的消息，本次事务提交后投递。

        方法里调用 ``send`` 后立即返回，不等待接收方；接收方在自己的事务里通过
        ``_receive`` 处理。事务失败时消息不会发出。投递规则见
        :ref:`live::对象之间的消息`。对象没有打开时，消息记在实例上，用
        :func:`~hypermorph.objects.live.take_sent` 取出。

        :param target: 接收对象在 Runtime 中的身份。
        :param message: 交给接收方 ``_receive`` 的值。
        :raises OutsideTransactionError: 对象已经打开，而此刻不在它自己的事务里。
        """

        records = _records(self, f"send to {target!r}")
        (_outbox(self) if records is None else records).messages.append((target, message))


def mark_opened(instance: LiveObject, record: _Opening) -> None:
    """Runtime 打开对象的最后一步：装上字段检查，丢弃打开前发出的消息，记下持有它的记录。"""

    _guard_public_fields(type(instance))
    vars(instance).pop(_OUTSIDE, None)
    vars(instance)[_OPENED] = weakref.ref(record)


def restore_fields(instance: LiveObject, state: Mapping[str, object], names: Iterable[str], *, copy_values: bool = True) -> None:
    """把 ``names`` 里的公开字段直接写成 ``state`` 里的值；``state`` 里没有的从实例上去掉。

    Runtime 在命令执行或状态物化失败时，用它把这次事务碰过的字段恢复成最后提交的值。
    恢复直接写入实例字典，使回滚保留私有状态，并且不会再次触发用户 setter 的作用。

    :param state: 要写回的公开状态，例如最后一次已提交的 Snapshot 的内部状态。
    :param names: 要恢复的公开字段名。
    :param copy_values: 写入前深拷贝；``state`` 是只归调用方所有、此后不再用的副本时不必。
    """

    for name in names:
        if name in state:
            vars(instance)[name] = copy.deepcopy(state[name]) if copy_values else state[name]
        else:
            vars(instance).pop(name, None)


def consume_state_operations(instance: LiveObject) -> tuple[StateOperation, ...]:
    """Runtime 在提交前取走并清空本次事务的原生更新记录。"""

    records = _own_records(instance)
    assert records is not None, "the Runtime takes state operations inside the object's own transaction"
    operations, records.operations = tuple(records.operations), []
    return operations


def consume_messages(instance: LiveObject) -> tuple[tuple[str, object], ...]:
    """Runtime 在提交前取走并清空本次事务记录的消息。

    只读事务自己的记录：事务之外记在本地实例上的消息由 :func:`take_sent` 读出，一份记录只有一个出口。
    """

    records = _own_records(instance)
    assert records is not None, "the Runtime takes messages inside the object's own transaction"
    messages, records.messages = tuple(records.messages), []
    return messages


def consume_opens(instance: LiveObject) -> tuple[object, ...]:
    """Runtime 在提交前取走并清空本次事务里打开、等这次提交的对象（见 :ref:`live::对象之间的消息`）。"""

    records = _own_records(instance)
    assert records is not None, "the Runtime takes pending opens inside the object's own transaction"
    opens, records.opens = tuple(records.opens), []
    return opens


def consume_attaches(instance: LiveObject) -> tuple[object, ...]:
    """Runtime 在提交前取走并清空本次事务里接上、等这次提交才开始消费的来源（见 :ref:`live::对象之间的消息`）。"""

    records = _own_records(instance)
    assert records is not None, "the Runtime takes pending sources inside the object's own transaction"
    attaches, records.attaches = tuple(records.attaches), []
    return attaches


def consume_cancels(instance: LiveObject) -> tuple[object, ...]:
    """Runtime 在提交前取走并清空本次事务里取消、等这次提交才执行的来源句柄（见 :ref:`live::对象之间的消息`）。"""

    records = _own_records(instance)
    assert records is not None, "the Runtime takes pending cancels inside the object's own transaction"
    cancels, records.cancels = tuple(records.cancels), []
    return cancels


def evict_head(instance: LiveObject, name: str, count: int) -> None:
    """在对象自己的事务里把常驻字段 ``name`` 头上的 ``count`` 条移出内存，并记下移出了几条。

    只由 :meth:`~hypermorph.runtime.Runtime.evict` 调用。交给观察者的是头上的 ``remove``，与值班的
    滑动窗口同一种写法（见 :ref:`普通 Python 与 self.state`）。不经 ``instance.state``：领域可以把一个公开字段
    叫作 ``state``，那时它不是状态访问器。
    """

    records = _own_records(instance)
    assert records is not None, "the Runtime evicts inside the object's own transaction"
    records.evicted[name] = records.evicted.get(name, 0) + count
    access = StateAccess(instance)
    for _ in range(count):
        access.remove((name, "0"))


def evicted_heads(instance: LiveObject) -> Mapping[str, int]:
    """这次事务里经 :func:`evict_head` 从各常驻字段头上移出的条数；不在这个对象自己的事务里时为空。"""

    own = _own_records(instance)
    return {} if own is None else dict(own.evicted)


def current_transaction() -> _Records | None:
    """此刻正在进行的事务的记录，不论它属于哪个对象；不在事务里，或启动这个任务的事务已经结束时为 ``None``。

    Runtime 据此判断一次打开、接来源或取消是不是发生在事务里（见 :ref:`live::对象之间的消息`）。
    """

    current = _transaction.get()
    return current if current is not None and current.active else None


def take_sent(instance: LiveObject) -> list[tuple[str, object]]:
    """取走一个没有在 Runtime 里打开的对象记下的消息，按发出顺序，取过即清空。

    不经 Runtime 试用对象时（测试、IPython、离散模拟），直接调用它的方法，再看这一步发出了什么。

    :returns: ``(接收方身份, 消息)`` 的列表。
    :raises RuntimeError: 对象此刻在 Runtime 里打开着，包括在它自己的事务里调用：它的消息属于发出
        它的那次事务，提交后由 Runtime 投递，在这里取走会让那次提交少发消息。对象结束以后
        （``close_object`` 或 Runtime 关闭）回到本地使用，可以再取。
    """

    # 拒绝在读记录之前：打开时 Runtime 已丢弃实例上的记录，先读会得到 []，让断言假通过。
    opening = opened_as(instance)
    if opening is not None:
        raise RuntimeError(
            f"{opening.object_id!r} is open in a Runtime: its messages belong to the transaction that sent them and are "
            "delivered after it commits; take_sent reads only objects used without a Runtime (after close_object the object is local again)"
        )
    outbox = _outbox(instance)
    sent, outbox.messages = outbox.messages, []
    return sent


def read_only_view(instance: LiveObject) -> _ReadOnlyView | None:
    """此刻在自己的只读事务里时，公开字段的读写落在这份视图上。"""

    own = _own_records(instance)
    return None if own is None else own.view


def field_access(instance: LiveObject, name: str, *, writing: bool = False) -> _ReadOnlyView | None:
    """领域代码读写一个公开字段时经过的一步，由 ``PublicField`` 调用。

    在自己的只读事务里返回它的视图，读写落在视图上；在自己的写事务里登记这个字段被碰过；
    对象打开以后、在它自己的事务之外赋值则拒绝。
    """

    own = _own_records(instance)
    if own is None:
        if writing:
            _refuse_outside_transaction(instance, f"assigning {name!r}")
        return None
    if own.view is None:
        own.touched.add(name)
    return own.view


def touched_fields(instance: LiveObject) -> frozenset[str]:
    """当前事务至此经 ``self.<字段>`` 读写过的公开字段；不在这个对象自己的事务里时为空。"""

    own = _own_records(instance)
    return frozenset() if own is None else frozenset(own.touched)


def native_fields(instance: LiveObject) -> frozenset[str]:
    """当前事务至此经 ``self.state`` 操作就地改过的公开字段；不在这个对象自己的事务里时为空。"""

    own = _own_records(instance)
    return frozenset() if own is None else frozenset(own.native)


def _own_records(instance: LiveObject) -> _Records | None:
    current = _transaction.get()
    if current is not None and current.owner is instance and current.active:
        return current
    return None


def _records(instance: LiveObject, action: str) -> _Records | None:
    """当前事务属于这个对象时返回事务的记录；对象没有打开（本地使用）时为 ``None``。

    :param action: 被拒绝时写进消息的动作。
    :raises OutsideTransactionError: 对象已经打开，而此刻不在它自己的事务里。
    """

    own = _own_records(instance)
    if own is None:
        _refuse_outside_transaction(instance, action)
    return own


def _outbox(instance: LiveObject) -> _Outbox:
    """本地使用时实例上事务之外发出的消息；第一次发出时才建。"""

    outbox = vars(instance).get(_OUTSIDE)
    # copy.copy 把原对象的记录带进副本的实例字典；副本是另一个本地对象，记它自己的。
    if not isinstance(outbox, _Outbox) or outbox.owner is not instance:
        outbox = _Outbox(instance)
        vars(instance)[_OUTSIDE] = outbox
    return outbox


def _refuse_outside_transaction(instance: LiveObject, action: str) -> None:
    opening = opened_as(instance)
    if opening is None:
        return
    current = _transaction.get()
    where = f"{opening.object_id!r} is open in a Runtime: {action}"
    if current is not None and current.owner is instance:
        raise OutsideTransactionError(f"{where} after the transaction that started this task has ended; submit the work through runtime.submit(...)")
    if current is not None:
        other = opened_as(current.owner)
        name = repr(other.object_id) if other is not None else type(current.owner).__name__
        raise OutsideTransactionError(f"{where} inside the transaction of {name}; objects reach each other with self.send(target, message)")
    raise OutsideTransactionError(f"{where} outside its transaction is not committed, and the next command would take it as its own; call the method through runtime.submit(...) or a client handle")
