"""每个观察者持有一条通道：每个被观察对象一个槽，跟不上的读者直接接到此刻。

# 各观察者独立持有待处理状态

观察者的读取进度不同，因此各自拥有一条通道。多个消费者共用一条通道会在
它们之间分配帧，不能使每个观察者都取得对象状态。

一条通道可以同时观察多个对象，每个对象只占一个槽，停顿的观察者不会在槽里积累提交。槽里有一份
更新没取走又来了提交时，怎样接到此刻由读法决定（:ref:`跟不上的读者：近期增量与基线`）：默认读法
换成这次提交的完整 Snapshot，进程内拿它只是一个引用；追赶读法在槽里记下“落后了”，读者取的那一刻
从对象的近期增量切出一份接到此刻的追赶更新，接不上才给基线。结束时的最终状态见
:ref:`最终基线与结束各有位置`。

# 多个对象共用一条读取顺序

浏览器在 HTTP/1.1 下对同一来源只保持约六条并发连接，一条 EventSource 占用
一条。页面若为每个对象各开一条观察，观察到第七个对象时后面的连接永远排队。
因此一条通道可以登记多个对象，读者按帧到达的顺序取得 ``(对象, 帧)``；每个
对象的槽仍然独立，背压与最终基线的规则按对象成立，单对象观察只是只登记
一个对象的情形。跨对象的到达顺序在合并与暂停时有例外，合同见
:ref:`一条观察的时间线`。

登记的对象可以在观察期间变化（见 :ref:`一份观察里的对象会变化`）。加入时基线放进
这个对象的槽，与后续帧走同一条路；移除与关闭在槽里留下各自的结束标记；
暂停的对象留在通道里继续合并，只是读者暂不取它。

# 槽按身份与一生分

同一个身份可以先后属于几个对象，每一次打开有自己的一生（:ref:`同一个身份，先后几生`）。槽的键是身份与一生：
同一生移除以后再加入，新基线替换槽里的 ``removed``，读者只看到新的开始；新的一生另占一个槽，它的帧要等
这个身份更早的一生交出最终状态与 ``closed`` 以后才取。旧一生在关闭排空时仍登记着，同一身份已经可以再打开，
读者那时加入的是新的一生，两生同时登记；槽若只按身份分，新基线会顶掉旧一生还没交出的最后提交、最终状态与
结束（Hypermorph#079）。暂停只挡这个身份最新登记的那一生，旧一生的收尾不等读者恢复。

合并发生在发布处：对象提交时把帧放进这条通道里属于自己的槽并唤醒读者。
读者不需要为每个对象各起一个转发任务，也就没有跨越 ``yield`` 的任务组。

槽保留入队序号，另有只索引可取槽的堆。这样暂停和等待旧一生的槽不会在每次读取时被重查，
恢复也不必在队尾重新排队。读者取走旧一生的最终状态后，通道先交出 ``closed``，再从堆中取下一项。

# 目录在同一个通道里占一个槽

一份观察可以把目录也纳入（:ref:`目录在同一份观察里`）。目录在这条通道里另占一个槽，只留最新的一份；每次变化都先
取出再放入，排到队尾，与各对象的帧按放入的先后被读到。它不另起一条通道、一个转发任务：读者从同一次读取里拿到
帧与目录，页面的一条流因此够用。目录不是对象，没有一生，也没有结束标记：移除时丢掉槽里还没取走的那一份。

# 目录也是一份最终一致的值

此刻开着哪些对象，同样是看的人要跟上的状态：检查器的页面要列出它们，存储对象要知道新开的对象
归不归自己管。目录的每位读者也持有一个槽，只留最新的一份目录；读得慢的读者直接拿到最新的，
中间几份被跳过，不倒退（:meth:`~hypermorph.runtime.Runtime.directory`）。
"""

from __future__ import annotations

from bisect import insort
from collections import OrderedDict
from dataclasses import dataclass, field
from enum import StrEnum
from heapq import heapify, heappop, heappush
from itertools import count
from typing import TYPE_CHECKING, cast

import anyio

from hypermorph.commands import ObjectId
from hypermorph.objects.descriptors import ObjectDescriptor, ObjectLife
from hypermorph.state import ObservationFrame, Snapshot, StateUpdate

from .tail import Tail

if TYPE_CHECKING:
    from .object import OpenedObject
    from .runtime import Runtime


class WatchEnd(StrEnum):
    """一个对象在一份观察里结束的原因；值同时是 HTTP 观察流的事件名。"""

    CLOSED = "closed"
    """对象关闭了：它的最终 Snapshot 之后紧接着这个标记。"""

    REMOVED = "removed"
    """观察者移除了这个对象：标记之后不再有它的帧。"""


@dataclass(frozen=True, slots=True)
class ObjectItem:
    """一份观察交付的关于某个对象的一项：它这一生的一帧，或者它在这份观察里结束的标记。

    :ivar object_id: 对象身份。
    :ivar life: 这一项属于这个身份的哪一生（:ref:`同一个身份，先后几生`）。
    :ivar content: 一帧，或者 :class:`WatchEnd`。
    """

    object_id: ObjectId
    life: ObjectLife
    content: ObservationFrame | WatchEnd


@dataclass(frozen=True, slots=True)
class DirectoryItem:
    """一份观察交付的目录：此刻开着的对象的描述，按身份排序（:ref:`目录在同一份观察里`）。

    :ivar objects: 每个开着的对象的描述，带着它的一生。
    """

    objects: tuple[ObjectDescriptor, ...]


type WatchItem = ObjectItem | DirectoryItem
"""一份观察交付的一项。"""

type _Key = tuple[ObjectId, ObjectLife]


class _Behind:
    """读者有游标：取帧时才按近期增量兑现，不让槽留着已经裁掉的操作。"""


_BEHIND = _Behind()

type _Pending = ObservationFrame | WatchEnd | tuple[ObjectDescriptor, ...] | _Behind


class _DirectorySlot:
    """目录槽在待处理字典里的键：与对象的（身份，一生）共用一个插入顺序。"""


_DIRECTORY = _DirectorySlot()

type _SlotKey = _Key | _DirectorySlot
type _ReadyOwner = ObjectId | _DirectorySlot


@dataclass(slots=True)
class _Slot:
    position: int
    item: _Pending


@dataclass(order=True, slots=True)
class _ReadyTicket:
    position: int
    owner: _ReadyOwner = field(compare=False)
    key: _SlotKey = field(compare=False)


class _ReadySlots:
    """可取的槽按原入队位置排序；每个身份和目录各至多一张有效票。"""

    def __init__(self) -> None:
        self._current: dict[_ReadyOwner, _ReadyTicket] = {}
        self._heap: list[_ReadyTicket] = []

    def offer(self, owner: _ReadyOwner, key: _SlotKey, position: int) -> None:
        previous = self._current.get(owner)
        if previous is not None and previous.position == position:
            return
        ticket = _ReadyTicket(position, owner, key)
        self._current[owner] = ticket
        heappush(self._heap, ticket)
        self._compact()

    def discard(self, owner: _ReadyOwner) -> None:
        if self._current.pop(owner, None) is not None:
            self._compact()

    def _compact(self) -> None:
        # 暂停或换槽作废的票只处理一次。废票超过有效票时重建，长时间反复暂停也不会攒票，
        # 堆操作的规模只跟可取槽走，不跟暂停或排在旧一生后的槽走。
        if len(self._heap) > 2 * len(self._current):
            self._heap = list(self._current.values())
            heapify(self._heap)

    def first(self) -> _SlotKey | None:
        while self._heap:
            ticket = self._heap[0]
            if self._current.get(ticket.owner) is ticket:
                return ticket.key
            heappop(self._heap)
        return None


class _ObservationChannel:
    """为登记的每个对象的每一生保留一项待处理内容：一帧，或者一个结束标记。"""

    def __init__(self, *, catch_up: bool = False) -> None:
        self._pending: dict[_SlotKey, _Slot] = {}
        self._positions = count()
        self._ready = _ReadySlots()
        # 同身份只让最早的未交完一生竞争；按生命序号降序保存，最早的一生可从末端直接取或删。
        # 旧一生即使暂时没帧，只要还登记着，也要挡住新的；移除或关闭后，有结束项就还没交完。
        self._unfinished: dict[ObjectId, list[ObjectLife]] = {}
        # 暂停看登记顺序，不看生命序号：等对象锁期间，更晚打开的一生可能先登记。
        # OrderedDict 让取最后一次登记和删除指定一生都不必扫描。
        self.lives: dict[ObjectId, OrderedDict[ObjectLife, None]] = {}
        self.paused: set[ObjectId] = set()
        self.directory = False
        self.catch_up = catch_up
        # 追赶读法：每个登记着的（身份，一生）的近期增量，以及读者登记时声明或上次取帧时得到的版本。
        self._tails: dict[_Key, Tail] = {}
        self._cursors: dict[_Key, int] = {}
        self._closing: set[_Key] = set()
        self._ended: _Key | None = None
        self._finished = False
        self._arrived = anyio.Event()

    # 发布端只在对象登记期间挂在对象记录上：移除、离开和对象关闭都同步摘下
    # 它，所以 publish 与 close 到达时对象一定还在组里。

    def _put(self, key: _SlotKey, item: _Pending) -> None:
        slot = self._pending[key] = _Slot(next(self._positions), item)
        if isinstance(key, _DirectorySlot):
            self._ready.offer(key, key, slot.position)
        else:
            self._refresh_ready(key[0])
        self._arrived.set()

    def _refresh_ready(self, object_id: ObjectId) -> None:
        if unfinished := self._unfinished.get(object_id):
            life = unfinished[-1]
            lives = self.lives.get(object_id)
            if object_id not in self.paused or not lives or next(reversed(lives)) != life:
                key = (object_id, life)
                if (slot := self._pending.get(key)) is not None:
                    self._ready.offer(object_id, key, slot.position)
                    return
        self._ready.discard(object_id)

    def _take(self, key: _SlotKey) -> _Pending:
        slot = self._pending.pop(key)
        if isinstance(key, _DirectorySlot):
            self._ready.discard(key)
        else:
            object_id, life = key
            if not self.registered(object_id, life):
                unfinished = self._unfinished[object_id]
                unfinished.pop()
                if not unfinished:
                    del self._unfinished[object_id]
            self._refresh_ready(object_id)
        return slot.item

    def registered(self, object_id: ObjectId, life: ObjectLife) -> bool:
        return life in self.lives.get(object_id, ())

    def watch(self, object_id: ObjectId, life: ObjectLife, baseline: Snapshot, tail: Tail | None = None, *, cursor: int | None = None) -> _ObservationPort:
        """登记对象的这一生；返回登记在对象记录上的发布端。

        没有 ``cursor`` 时从基线开始；有游标时，取帧才按当时的尾巴决定能否接上，因为其他读者取基线也可能裁尾。
        同一生槽里尚未取走的移除标记被新登记替换；别的一生的槽不动：更早的一生还没交出的最终状态与结束
        照样先交付（:ref:`槽按身份与一生分`）。
        """

        key = (object_id, life)
        if key not in self._pending:
            insort(self._unfinished.setdefault(object_id, []), life, key=lambda each: -each.order)
        self.lives.setdefault(object_id, OrderedDict())[life] = None
        self._closing.discard(key)
        if tail is not None:
            self._tails[key] = tail
        if cursor is not None:
            self._cursors[key] = cursor
        self._put(key, baseline if cursor is None else _BEHIND)
        return _ObservationPort(self, object_id, life)

    def unwatch(self, object_id: ObjectId) -> None:
        """注销对象登记着的每一生：丢弃它们的待处理帧，各留下移除标记。"""

        self.paused.discard(object_id)
        for life in self.lives.pop(object_id):
            self._forget((object_id, life))
            self._put((object_id, life), WatchEnd.REMOVED)

    def _forget(self, key: _Key) -> None:
        # 这一生在这份观察里不再有帧：不再抓着它的近期增量（以及经它抓着的快照）。
        self._tails.pop(key, None)
        self._cursors.pop(key, None)

    def watch_directory(self, current: tuple[ObjectDescriptor, ...]) -> None:
        """纳入目录，当场放进此刻的一份。"""

        self.directory = True
        self._put(_DIRECTORY, current)

    def unwatch_directory(self) -> None:
        """不再看目录：槽里还没取走的那一份丢掉，没有结束标记。"""

        self.directory = False
        self._pending.pop(_DIRECTORY, None)
        self._ready.discard(_DIRECTORY)

    def publish_directory(self, current: tuple[ObjectDescriptor, ...]) -> None:
        """目录变了：最新的一份排到队尾，替换槽里还没取走的那一份（:ref:`目录在同一个通道里占一个槽`）。"""

        if self.directory:
            self._put(_DIRECTORY, current)

    def pause(self, object_id: ObjectId) -> None:
        self.paused.add(object_id)
        self._refresh_ready(object_id)

    def resume(self, object_id: ObjectId) -> None:
        self.paused.discard(object_id)
        self._refresh_ready(object_id)
        self._arrived.set()

    def publish(self, key: tuple[ObjectId, ObjectLife], update: StateUpdate, current: Snapshot) -> None:
        """发布一次提交：槽空时放进这次的更新，槽里已有一份更新时按读法接到此刻。

        假设消费者持有版本 3，槽内是 3 → 4 的更新，新提交带来 4 → 5 的更新。只留新的那份，消费者
        就缺少版本 4。默认读法因此改放完整 Snapshot 5；追赶读法记下“落后了”，读者取的那一刻从近期
        增量切出 3 → 5 的一份（:ref:`跟不上的读者：近期增量与基线`）。还没取走的基线换成此刻的基线。

        发布不等待，停顿的消费者不会阻塞领域事务。``update`` 与 ``current``
        来自同一次提交，分别供顺序读取与重新建立基线使用。暂停的对象照常
        发布：读者恢复时，槽里正是接得上它的那一帧。
        """

        if (slot := self._pending.get(key)) is None:
            self._put(key, update)
            return
        if not self.catch_up or isinstance(slot.item, Snapshot):
            slot.item = current
        elif isinstance(slot.item, StateUpdate):
            slot.item = _BEHIND
        self._arrived.set()

    def close(self, key: tuple[ObjectId, ObjectLife], final: Snapshot) -> None:
        """保留对象的最终状态，读者取走它之后再取得这个对象的结束标记。

        关闭用最终 Snapshot 替换槽内的待处理帧；读者取走它之后，下一项紧接着
        就是这个对象的结束标记，一个对象的收尾在读者看来是连续的两项。最终
        状态和结束因此无需同时占用缓冲，Runtime 也无需等待消费者读取最后
        一帧才完成收束。暂停随关闭解除，收束不等待读者恢复这个对象。
        """

        object_id, life = key
        lives = self.lives[object_id]
        del lives[life]
        if not lives:
            self.lives.pop(object_id, None)
            self.paused.discard(object_id)
        self._closing.add(key)
        self._forget(key)
        self._put(key, final)

    def finish(self) -> None:
        """Runtime 已经关闭：取完已有内容以后，读取结束。"""

        self._finished = True
        self._arrived.set()

    async def receive(self) -> WatchItem | None:
        """取得最早到达、没有暂停的一项；观察结束且取完时返回 ``None``。"""

        if (ended := self._ended) is not None:
            self._ended = None
            return ObjectItem(*ended, WatchEnd.CLOSED)
        while (key := self._ready.first()) is None:
            if self._finished:
                return None
            self._arrived = anyio.Event()
            await self._arrived.wait()
        item = self._take(key)
        if isinstance(key, _DirectorySlot):
            return DirectoryItem(cast(tuple[ObjectDescriptor, ...], item))
        if (tail := self._tails.get(key)) is not None:
            item = self._caught_up(key, tail, item)
        if key in self._closing:
            self._closing.discard(key)
            self._ended = key
        return ObjectItem(*key, cast(ObservationFrame | WatchEnd, item))

    def _caught_up(self, key: _Key, tail: Tail, item: _Pending) -> _Pending:
        """追赶读法交出的一帧：“落后了”在这一刻从近期增量切出，接不上就是此刻的基线；记下读者手里的版本。

        同步取完，没有等待：交出的帧终点就是这一刻已提交的版本。交出基线之前按它重定预算。
        """

        if isinstance(item, _Behind):
            caught = tail.since(self._cursors[key])
            item = tail.current if caught is None else caught
        if isinstance(item, Snapshot):
            tail.measure(item)
        if isinstance(item, Snapshot | StateUpdate):
            self._cursors[key] = item.version
        return item

    def aclose(self) -> None:
        """读者离开：不再接收任何对象的内容。"""

        self.lives.clear()
        self.paused.clear()
        self.directory = False
        self._tails.clear()
        self._cursors.clear()
        self._closing.clear()
        self._ended = None
        self._pending.clear()
        self._unfinished.clear()
        self._ready = _ReadySlots()
        self.finish()


@dataclass(eq=False, frozen=True, slots=True)
class _ObservationPort:
    """对象记录持有的发布端；按身份比较，同一通道的多个端口互不相等。"""

    channel: _ObservationChannel
    object_id: ObjectId
    life: ObjectLife

    def publish(self, update: StateUpdate, current: Snapshot) -> None:
        self.channel.publish((self.object_id, self.life), update, current)

    def close(self, final: Snapshot) -> None:
        self.channel.close((self.object_id, self.life), final)


class _DirectoryChannel:
    """一位目录读者的槽：只留最新的一份目录，读者取走以后槽空着，直到目录再变。"""

    def __init__(self, current: tuple[ObjectDescriptor, ...]) -> None:
        self._pending: tuple[ObjectDescriptor, ...] | None = current
        self._finished = False
        self._arrived = anyio.Event()

    def publish(self, directory: tuple[ObjectDescriptor, ...]) -> None:
        self._pending = directory
        self._arrived.set()

    def finish(self) -> None:
        """Runtime 已经关闭：槽里还有的那一份取走以后，读取结束。"""

        self._finished = True
        self._arrived.set()

    async def receive(self) -> tuple[ObjectDescriptor, ...] | None:
        while (directory := self._pending) is None:
            if self._finished:
                return None
            self._arrived = anyio.Event()
            await self._arrived.wait()
        self._pending = None
        return directory


class ObjectWatch:
    """一位观察者对一组对象的观察；组里的对象可以加入、移除、暂停与恢复。

    由 :meth:`hypermorph.runtime.Runtime.watch_objects` 创建，上下文结束时注销
    全部对象。迭代产生 :data:`WatchItem`：各对象这一生的帧或它在这份观察里结束的 :class:`WatchEnd`
    （:class:`ObjectItem`），纳入目录时还有最新的目录（:class:`DirectoryItem`）。观察在 Runtime 关闭、
    全部对象交付最终状态之后结束；组为空
    并不结束观察，之后仍可加入对象。语义与时间线见 :ref:`一份观察里的对象会变化` 和
    :ref:`一条观察的时间线`。

    一份观察只有一位读者；``add`` 等控制可以来自其他任务，例如 HTTP 的声明请求。

    ``catch_up`` 说的是这位读者怎样付钱（:ref:`两种读法，由建观察的一方说`）：默认读法落后时拿此刻的
    Snapshot，进程内这只是一个引用；追赶读法给编码过线的读者，落后时拿一份从它手里的版本接到此刻的
    追赶更新，近期增量接不上才拿基线。
    """

    def __init__(self, runtime: Runtime, *, catch_up: bool = False) -> None:
        self._runtime = runtime
        self._channel = _ObservationChannel(catch_up=catch_up)
        self._registered: dict[_Key, tuple[OpenedObject, _ObservationPort]] = {}
        self._adding: set[_Key] = set()
        self._closed = False

    @property
    def objects(self) -> frozenset[ObjectId]:
        """正在观察的对象，包括暂停的；关闭或移除的对象已经离开。"""

        return frozenset(self._channel.lives)

    @property
    def paused(self) -> frozenset[ObjectId]:
        """正在观察而暂停的对象。"""

        return frozenset(self._channel.paused)

    @property
    def directory(self) -> bool:
        """这份观察纳入了目录（:meth:`add_directory`）。"""

        return self._channel.directory

    @property
    def catch_up(self) -> bool:
        """这份观察用追赶读法。"""

        return self._channel.catch_up

    def add_directory(self) -> None:
        """把目录纳入这份观察：当场交付此刻的目录，之后每次有对象打开或结束交付最新的一份。

        目录与各对象的帧从同一次读取里出来，按放入的先后（:ref:`目录在同一份观察里`）。已经纳入时没有作用。

        :raises RuntimeClosedError: Runtime 已经开始关闭。
        """

        if self._channel.directory:
            return
        self._runtime._check_open()
        self._channel.watch_directory(self._runtime._directory())

    def remove_directory(self) -> None:
        """不再看目录：槽里还没取走的那一份丢掉，之后不再交付目录。没有纳入时没有作用。"""

        self._channel.unwatch_directory()

    def _publish_directory(self, current: tuple[ObjectDescriptor, ...]) -> None:
        self._channel.publish_directory(current)

    async def add(self, object_id: ObjectId, *, since: tuple[ObjectLife, int] | None = None) -> None:
        """在对象锁内取得这个身份此刻开着的那一生的基线并登记；那一生已经在组里或正在加入时没有作用。

        同一身份更早的一生还在组里（它的关闭正在排空）时，新的一生也登记，它的帧排在旧一生的最终状态与
        结束后面（:ref:`槽按身份与一生分`）。

        ``since`` 是读者手里已有的（一生，版本），断线重连的读者给出它（:ref:`暂停恢复与断线重连`）。只有追赶读法
        的观察收它：一生相同且近期增量接得上时登记游标，第一帧按取帧时的尾巴决定；手里正是此刻的是空的续接确认，
        已经接不上的是基线。

        :raises ObjectNotFoundError: 对象没有打开。
        :raises RuntimeClosedError: Runtime 已经开始关闭。
        :raises RuntimeReentrancyError: 在事务里调用。
        :raises ValueError: 默认读法的观察给了 ``since``。
        """

        if since is not None and not self._channel.catch_up:
            # 默认读法的读者在同一个进程里，拿基线只是一个引用，没有“手里已有的一版”可接；给了就是用错了观察。
            raise ValueError("since needs a catch-up watch: watch_objects(catch_up=True)")
        runtime = self._runtime
        runtime._check_reentry(object_id)
        record = runtime._record(object_id)
        life = record.descriptor.life
        assert life is not None, "an opened object always has a life"
        key = (object_id, life)
        if self._channel.registered(object_id, life) or key in self._adding:
            return
        completion = runtime._admit(record)
        self._adding.add(key)
        try:
            # 登记只读取已提交的基线，与只读命令一起进入；写事务独占，不会漏掉提交。
            async with record.lock.shared():
                # 等锁期间这份观察可能已经结束；登记就会留下没有读者的发布端。
                if self._closed:
                    return
                tail = None
                cursor = None
                if self._channel.catch_up:
                    # 这一生的第一位追赶读者建起近期增量，此后随这一生（:ref:`近期增量住在对象上`）。
                    if record.tail is None:
                        record.tail = Tail(record.snapshot)
                    tail = record.tail
                    if since is not None and since[0] == life and tail.can_follow(since[1]):
                        cursor = since[1]
                port = self._channel.watch(object_id, life, record.snapshot, tail, cursor=cursor)
                record.observers.add(port)
                self._registered[key] = (record, port)
        finally:
            self._adding.discard(key)
            runtime._complete(completion, record)

    def remove(self, object_id: ObjectId) -> None:
        """注销对象登记着的每一生，读者随后取得它们各自的 :attr:`WatchEnd.REMOVED`。

        :raises KeyError: 对象不在组里。
        """

        self._require(object_id)
        for life in self._channel.lives[object_id]:
            record, port = self._registered.pop((object_id, life))
            record.observers.discard(port)
        self._channel.unwatch(object_id)

    def pause(self, object_id: ObjectId) -> None:
        """读者暂不取这个对象最新登记的那一生；提交照常合并进它的槽。

        :raises KeyError: 对象不在组里。
        """

        self._require(object_id)
        self._channel.pause(object_id)

    def resume(self, object_id: ObjectId) -> None:
        """恢复读取；槽里的内容按背压规则接得上读者已有的版本。

        :raises KeyError: 对象不在组里。
        """

        self._require(object_id)
        self._channel.resume(object_id)

    def _require(self, object_id: ObjectId) -> None:
        if object_id not in self._channel.lives:
            raise KeyError(object_id)

    def __aiter__(self) -> ObjectWatch:
        return self

    async def __anext__(self) -> WatchItem:
        item = await self._channel.receive()
        if item is None:
            raise StopAsyncIteration
        if isinstance(item, ObjectItem) and item.content is WatchEnd.CLOSED:
            # 这一生交完了：端口已随关闭从记录上摘下，登记表不再抓着它的记录（实例与快照）。存储对象一直看着
            # 一个身份，@cold 的对象请出又打开，不清的话每一生留一项。
            self._registered.pop((item.object_id, item.life), None)
        return item

    def _finish(self) -> None:
        self._channel.finish()

    def _close(self) -> None:
        self._closed = True
        for record, port in self._registered.values():
            record.observers.discard(port)
        self._registered.clear()
        self._channel.aclose()
