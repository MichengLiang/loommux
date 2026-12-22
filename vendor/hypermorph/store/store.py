"""存储对象：照字段的生命周期声明去写、去恢复，坐在写者的位置上（:ref:`persistence-store-object`）。

它分两半。活对象这一半（:class:`Store`）住在对象锁里：私有入口一次处理一件事，读写 SQLite 都在入口里，经
``anyio.to_thread`` 离开事件循环；对象锁就是写者的队。要动 Runtime 的事（把对象加进观察、移出落了盘的条目、结束冷了的
对象）在事务里做不了，Runtime 在事务里拒绝它们，所以入口把它们写成一份待办（:class:`Duties`）交回。监督这一半住在
:func:`open_store` 的任务组里，在事务外：看目录，把归这份存储管的对象加进观察；看帧与拍子，交给入口，再执行交回的待办。

看帧与看拍子是同一个监督，待办也只由它执行。常驻字段里内存第 ``i`` 条的序号是“已经移出的条数加 ``i``”，这要求存储
处理的每一帧都与它知道的移出条数一致。移出由这个监督执行，成功以后先告诉存储（``_evicted``），再去取下一帧：那一次
移出提交时，槽里还没取走的帧已被换成移出以后的状态（:ref:`跳过中间提交后的基线`），所以此后取到的帧都在移出之后，
此前处理过的都在移出之前。存储在接上那一帧时才把这几条算进“已经移出的”：告诉它之后、那一帧到来之前，它手里还是移出
之前的帧，这时就算进去，读记录、写一行都会给内存里的每一条多算号（:ref:`常驻与冷` 的“序号怎样数”）。两个
监督各自执行时，一个刚取走一帧还没交给存储，另一个已经移出并记下了，这一帧就按错的条数编号：没写下的条目被当成已在
盘上，接着被移出内存，就丢了。
"""

from __future__ import annotations

import copy
import logging
import time
from collections.abc import AsyncIterator, Callable, Mapping
from contextlib import aclosing, asynccontextmanager, nullcontext, suppress
from dataclasses import dataclass, field, replace
from functools import partial
from pathlib import Path
from typing import Annotated, Any, ClassVar, cast

import anyio
import anyio.to_thread
import sqlalchemy
from sqlalchemy import Engine
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from hypermorph.commands import ObjectId
from hypermorph.content import ContentStore
from hypermorph.objects.contracts import contract_id
from hypermorph.objects.descriptors import FieldDescriptor, ObjectLife
from hypermorph.objects.fields import Description, state_field
from hypermorph.objects.live import LiveObject
from hypermorph.objects.public_values import parse, public_annotation, wire_value
from hypermorph.objects.reflection import describe_type
from hypermorph.objects.semantics import modifies
from hypermorph.runtime import ObjectItem, ObjectNotFoundError, ObjectWatch, Runtime, RuntimeClosedError, WatchEnd
from hypermorph.runtime.exits import OwnedExit, body_error
from hypermorph.state import ObservationFrame, Snapshot, apply_frame
from hypermorph.state.values import values_equal

from .contents import referenced_contents, row_references
from .database import backup_live, open_database
from .engine import EngineOptions
from .errors import DestinationExistsError, RelativeDestinationError, StoreFlushError, UnknownRecordError
from .projection import resident_table_name, table_name, table_projection
from .rows import encode_row, read_row
from .spec import StoreSpec

logger = logging.getLogger(__name__)

TICK = 0.25
"""看拍子的间隔（秒）。每一拍写下期限落在下一拍之前的行，窗口短于一拍的看见就写：``may_lose`` 是最多能晚多久的上限，
早写从不违背它，晚写才会。一拍越短，空转越多；四分之一秒对“最多丢最近几秒”的声明足够细。"""


@dataclass(frozen=True)
class Tracked:
    """存储管着的一个对象写到了哪里。

    :ivar kind: 属于哪个类（描述里的名字）。
    :ivar on_disk: 第几版已在盘上：存储看到的、留存字段与盘上那一行相同的最新一版。取回以后没改过的那一版算，只改了不留存
        字段的也算（最多晚一拍）；欠着没写时停在写下的那一版。还没看到第一帧，或已请出内存时为 ``None``。等第几版落盘的人
        等它不小于那一版（:ref:`存储对象自己也是一个活对象`）。
    :ivar owing_since: 欠着没写的从什么时候起（墙上时间，给人看）；不欠为 ``None``。
    :ivar resident: 常驻字段 → (盘上写到第几条, 内存头上移出了几条)。
    :ivar away: 冷了、被请出内存，行在盘上，等主人 ``load`` 回来。
    """

    kind: str
    on_disk: int | None = None
    owing_since: float | None = None
    resident: dict[str, tuple[int, int]] = field(default_factory=dict)
    away: bool = False


@dataclass(frozen=True)
class Duties:
    """私有入口交回的待办：要动 Runtime、只能在事务外做的事。私有入口不在描述里，返回值原样交回，不经解析。

    每一项带着产生它的那一生：同名的对象可能已经结束又新开，监督执行前与 Runtime 此刻的那一生比一比，不同就丢下
    （:ref:`存储对象::写`）。"""

    evict: tuple[tuple[ObjectId, ObjectLife, str, int], ...] = ()
    """(身份, 那一生, 常驻字段, 头上移出几条)：这几条已经落盘。"""

    close: tuple[tuple[ObjectId, ObjectLife], ...] = ()
    """(身份, 那一生)：要结束的对象，冷了、只有存储在看，请出内存。"""

    def __add__(self, other: Duties) -> Duties:
        return Duties(self.evict + other.evict, self.close + other.close)


@dataclass
class _Life:
    """一个对象在这一次打开里的一生：存储看到的当前状态与写到了哪里，只在存储对象的锁里改。"""

    cls: type[LiveObject]
    # 观察交来这一生的帧时带着的那一生（ObjectItem.life）：判断与待办只作用于它。
    life: ObjectLife
    latest: Snapshot | None = None
    written: Mapping[str, object] | None = None
    on_disk: dict[str, int] = field(default_factory=dict)
    evicted: dict[str, int] = field(default_factory=dict)
    # 交回了移出、还没确认执行的条数：算下一次移出时扣掉，免得同样的几条再交一次。
    evicting: dict[str, int] = field(default_factory=dict)
    # 执行了、还没在帧里看见的移出条数：latest 还是移出之前的那一帧，接上下一帧时才并进 evicted，两者说的是同一刻。
    unseen: dict[str, int] = field(default_factory=dict)
    fresh: bool = False
    ended: bool = False

    def see(self, frame: ObservationFrame) -> bool:
        """接上一帧。

        移出以后取到的第一帧就在移出之后（模块说明）：从这一帧起头上那几条不在内存里，执行了的移出这时才
        算进已经移出的条数。交回这一次有没有算进去。"""

        self.latest = apply_frame(self.latest, frame)
        if not any(self.unseen.values()):
            return False
        for name, count in self.unseen.items():
            self.evicted[name] += count
        self.unseen = dict.fromkeys(self.unseen, 0)
        return True


@dataclass(frozen=True)
class _Row:
    object_id: ObjectId
    cls: type[LiveObject]
    parent: dict[str, object]
    entries: dict[str, list[tuple[int, object]]]
    fresh: bool


class Store(LiveObject):
    """一份存储：照字段的生命周期声明，把归它管的对象写进库里（:ref:`persistence-store-object`）。

    由 :func:`open_store` 打开；它的状态写着管着哪些对象、各写到了哪里、最近一次写失败的原因。
    """

    objects: Annotated[dict[str, Tracked], Description("管着的对象 → 写到了哪里")] = state_field(default_factory=dict)
    stale: Annotated[int, Description("库里有、这一次开门以来没被取回的行")] = 0
    failure: Annotated[str | None, Description("最近一次写失败的原因；之后写成了就清掉")] = None

    public_errors: ClassVar[tuple[type[Exception], ...]] = (RelativeDestinationError, DestinationExistsError, UnknownRecordError)

    def __init__(
        self,
        runtime: Runtime,
        engine: Engine,
        spec: StoreSpec,
        unclaimed: set[ObjectId],
        watching: Mapping[ObjectId, type[LiveObject]],
        contents: ContentStore | None = None,
    ) -> None:
        self._runtime = runtime
        # 行里引用的字节住在这里：写一行之前让活过断电的落盘，备份时一起拷走，回收时问这份存储的行。
        self._contents = contents
        # 监督的名单：加进了观察、这一次加入的结束还没处理完的对象。_forget 据此知道还有没有帧排在后面。
        self._watching = watching
        self._engine = engine
        self._path = spec.path
        self._classes = spec.classes
        self._descriptors = {cls: describe_type(cls) for cls in spec.classes}
        self._tables = table_projection(*spec.classes)
        # 整份存储只有一条连接；只读命令与写事务、两条只读命令之间可能同时执行，库的调用一个一个来。
        self._database = anyio.CapacityLimiter(1)
        self._lives: dict[ObjectId, _Life] = {}
        self._owing: dict[ObjectId, float] = {}
        # 这一拍里来过帧、要留的一样没变的对象：盘上那一行就是它们此刻的样子，下一拍一起说出来（_settle_unchanged）。
        self._unchanged: set[ObjectId] = set()
        # 最近一次写入失败的异常：离开时还写不下去，它是交给关门的人的 StoreFlushError 的 cause。
        self._last_error: Exception | None = None
        self._restored: dict[ObjectId, tuple[Mapping[str, object], dict[str, int], dict[str, int]]] = {}
        self._putting_away: set[ObjectId] = set()
        self._forgotten: set[ObjectId] = set()
        self._unclaimed = unclaimed
        self.stale = len(unclaimed)
        # backup 先写欠着的行时交回的待办：命令的返回值交给按按钮的人，这些留到下一拍随 _tick 交给监督执行。
        self._deferred = Duties()

    @modifies()
    async def records(self, object_id: ObjectId, field: str, *, after: int = 0, limit: int = 100) -> list[Any]:
        """读一份常驻记录里序号大于 ``after`` 的条目，按序号排，最多 ``limit`` 条；包括还在内存里的。线上形状。

        读到的是存储看到为止的那一份：刚追加、存储还没从观察里读到的几条不在其中。存储在自己的事务里不能去取那个对象
        此刻的快照（那会在事务里再进 Runtime）；要补读的人缺的是更早的条目，最新的几条本来就在它手里。

        :raises UnknownRecordError: 这个字段不是这个对象的常驻记录，或库里没有这个对象。
        """

        _, items = await self._read_records(object_id, field, after, limit)
        return items

    async def backup(self, destination: str) -> str:
        """把这份存储的库此刻的样子拷进 ``destination``：独立的一个文件，单独拷走、打开都读得全（:ref:`存储对象::拷走一份`）。

        先写下欠着的行，再在存储连接上做 SQLite 的在线备份：拷到的是存储看到为止的全部，与停下服务再拷
        的那一份一样多；刚提交、存储还没从观察里读到的那一帧不在其中。写欠着的那一步失败时命令失败，不出一份缺东西的
        备份。目录还不在就建出来；目标上出现的文件总是完整的。

        存储登记了内容仓时（``open_store(contents=…)``），行里引用的字节一起拷进 ``destination.content/``，布局与
        内容仓相同（:ref:`二进制的值：大的挪到行外::拷走一份`）：两样都先写在临时的位置再挂上名字。

        :param destination: 备份文件的绝对路径，例如 ``/home/me/backups/studio-2026-11-01.db``。
        :returns: 写下的备份文件。
        :raises RelativeDestinationError: ``destination`` 不是绝对路径：它会按服务进程的工作目录解释。
        :raises DestinationExistsError: ``destination``（或 ``destination.content``）已经在了：已有的不覆盖。
        """

        target = Path(destination)
        if not target.is_absolute():
            raise RelativeDestinationError(destination)
        beside = None if self._contents is None else target.with_name(f"{target.name}.content")
        for path in (target, beside):
            if path is not None and path.exists():
                raise DestinationExistsError(path)
        if self._owing:
            self._deferred = self._deferred + await self._write(list(self._owing))
            if self.failure is not None:
                raise RuntimeError(f"the owed rows could not be written before the backup: {self.failure}")
        await self._in_database(self._back_up, target)
        return str(target)

    # 私有入口：只读写库、改自己的状态，要动 Runtime 的写成待办交回。

    async def _seen(self, object_id: ObjectId, life_of: ObjectLife, cls: type[LiveObject], item: ObservationFrame | WatchEnd) -> Duties:
        """观察交来一项（``life_of`` 是它属于的那一生）：接上当前状态，按窗口写下或记作欠着，冷了而只有存储在看时交回“结束它”。"""

        if object_id in self._forgotten:
            # forget 以后还排在观察里的帧与结束：一律不写，读到这一次加入观察的结束时标记清掉。
            if isinstance(item, WatchEnd):
                self._forgotten.discard(object_id)
            return Duties()
        if item is WatchEnd.CLOSED:
            if (life := self._lives.get(object_id)) is not None:
                life.ended = True
                # 对象结束只写下最终状态，不删行（:ref:`死亡与进程结束`）。
                await self._write([object_id])
            return Duties()
        if isinstance(item, WatchEnd):
            # REMOVED：存储离开时自己移出的，_final 已经试过写下最终状态：写成了由 _end 收掉；没写成的仍记作欠着，
            # 离开前“写完欠着的”那一步要找得到它（:ref:`打开与关闭`）。
            return Duties()
        life = self._life_for(object_id, life_of, cls)
        first = life.latest is None
        if life.see(item):
            self._track(object_id)
        current = cast(Snapshot, life.latest)
        duties = Duties()
        window = self._window(life, current)
        if window is not None and window < TICK:
            duties = await self._write([object_id])
        elif window is not None:
            self._owe(object_id, anyio.current_time() + window)
        elif first:
            # 取回以后的第一帧与盘上相同：那一版本来就在盘上。
            self._track(object_id, on_disk=current.version)
        else:
            # 这里不读 self.objects：读过就算碰过，提交时要把整张表比一遍，每一帧的成本就跟着管着几个对象走。
            self._unchanged.add(object_id)
        return duties + self._cold_duties(object_id, life)

    async def _evicted(self, object_id: ObjectId, life_of: ObjectLife, name: str, count: int) -> None:
        """监督执行了交回的移出：头上这几条已经离开内存，存储手里的帧还没看见，接上下一帧时再算进已经移出的条数。"""

        if (life := self._lives.get(object_id)) is None or life.life != life_of:
            return
        life.evicting[name] -= count
        life.unseen[name] += count

    async def _tick(self) -> Duties:
        """写下期限落在下一拍之前的行，成批进同一个 SQLite 事务；``backup`` 留下的待办一并交回。

        这一拍里只改了不留存字段的对象，说出它们此刻的那一版已在盘上。
        再对还开着、快照里冷了的对象重读一次 Runtime 的事实：别人离开、来源结束都不是提交，没有帧，冷了以后最后一位别人
        离开时只有拍子看得见（:ref:`常驻与冷` 的“请出内存”）。
        """

        deferred, self._deferred = self._deferred, Duties()
        horizon = anyio.current_time() + TICK
        due = [object_id for object_id, deadline in self._owing.items() if deadline < horizon]
        duties = deferred + (await self._write(due) if due else Duties())
        self._settle_unchanged()
        for object_id, life in tuple(self._lives.items()):
            if not life.ended:
                duties = duties + self._cold_duties(object_id, life)
        return duties

    def _settle_unchanged(self) -> None:
        """这一拍里来过帧、要留的一样没变的对象，它们此刻的那一版已在盘上；合成一次改动，不逐个提交。

        不逐帧说：流来的文字一轮几百次提交，存储自己与观察它的人会跟着多出几百版（:ref:`存储对象自己也是一个活对象`）。
        还欠着的不算：没写下的不说成在盘上。
        """

        unchanged, self._unchanged = self._unchanged, set()
        settled = {
            object_id: replace(self.objects[object_id], on_disk=life.latest.version)
            for object_id in unchanged
            if object_id not in self._owing and (life := self._lives.get(object_id)) is not None and not life.ended and life.latest is not None
        }
        if settled:
            self.objects = {**self.objects, **settled}

    async def _final(self, object_id: ObjectId, life_of: ObjectLife, cls: type[LiveObject], snapshot: Snapshot) -> None:
        """存储离开时对象还开着：写下它此刻的状态，这一生到此结束。交回的移出不再执行，存储正在离开。

        快照与帧一样接上：它取在执行了的移出之后，那几条这时才算进已经移出的条数（:ref:`常驻与冷` 的
        “序号怎样数”）。写成了由 ``_end`` 收掉；写不成的记作欠着，留给离开前的最后一次写。"""

        life = self._life_for(object_id, life_of, cls)
        if life.see(snapshot):
            self._track(object_id)
        life.ended = True
        await self._write([object_id])

    async def _flush_all(self) -> StoreFlushError | None:
        """存储离开前写完欠着的；仍写不下去，交回要交给关门的人的错误。

        交回而不在这里抛：私有入口抛出就是一次失败的方法，Runtime 回滚存储对象的状态；离开以后也没有下一拍了，失败只能
        由 ``open_store`` 在清理做完以后交出（:ref:`存储对象自己也是一个活对象`）。什么算没写下
        看欠账：``failure`` 只记最近一次失败，别的行后来写成了就清掉它。
        """

        if self._owing:
            await self._write(list(self._owing))
        return self._unwritten(list(self._owing))

    async def _load(self, object_id: ObjectId) -> tuple[type[LiveObject], dict[str, object]] | StoreFlushError | None:
        """``Storage.load`` 的这一半：读回一行与常驻字段最后 ``last`` 条，记下这个身份是取回的。

        上一生结束时写不下去、最终状态还欠着的，读库之前在这一次事务里再写一次：写下与读回之间插不进别的事。仍写不下去
        交回 ``StoreFlushError``（理由同 ``_flush_all``），不读旧行（:ref:`存储对象::恢复`）。
        """

        if object_id in self._owing:
            await self._write([object_id])
            if object_id in self._owing:
                return self._unwritten([object_id])
        found = await self._in_database(self._read, object_id)
        if found is None:
            return None
        cls, kept, on_disk = found
        # 移出了的条数 = 盘上写到的条数 − 取回内存的条数（:ref:`常驻与冷` 的“序号怎样数”）。
        evicted = {name: count - len(cast(list[object], kept[name])) for name, count in on_disk.items()}
        # 基线是“盘上那一版”，只归存储自己：kept 随后被装进对象，对象原地改一个容器，同一个容器做的基线也跟着变，
        # 存储就看不出它变过（:ref:`存储对象::恢复`）。
        self._restored[object_id] = (copy.deepcopy(kept), on_disk, evicted)
        self._claim(object_id)
        return cls, kept

    def _unwritten(self, object_ids: list[ObjectId]) -> StoreFlushError | None:
        """这几个身份再写一次仍写不下去：要交出去的错误，``__cause__`` 是最近那一次写入的异常；没有就是 ``None``。"""

        if not object_ids:
            return None
        unwritten = StoreFlushError(self._path, object_ids)
        unwritten.__cause__ = self._last_error
        return unwritten

    async def _forget(self, object_id: ObjectId) -> None:
        """``Storage.forget`` 的这一半：``Storage.forget`` 已在事务外查过它不再开着。"""

        await self._in_database(self._delete, object_id)
        self._lives.pop(object_id, None)
        if object_id in self._watching:
            # 它这一次加入观察的结束还没处理：排在后面的帧与结束不能把行写回。存储也许还一帧都没读到它，所以看
            # 监督的名单，不看存储有没有开始它的一生。
            self._forgotten.add(object_id)
        self._owing.pop(object_id, None)
        self._putting_away.discard(object_id)
        self._restored.pop(object_id, None)
        self._claim(object_id)
        self.objects = {name: tracked for name, tracked in self.objects.items() if name != object_id}

    async def _records(self, object_id: ObjectId, field: str, after: int, limit: int) -> tuple[FieldDescriptor, list[Any]]:
        """``Storage.records`` 的这一半：一并交回字段的描述，本地入口据此把线上形状还原成领域值。"""

        return await self._read_records(object_id, field, after, limit)

    async def _referenced(self) -> set[str]:
        """回收问这份存储的行引用了哪些内容：存储在自己的事务里读取，与自身写入排在同一条队上。"""

        return await self._in_database(referenced_contents, self._engine, self._classes)

    # 写入路径。

    def _life_for(self, object_id: ObjectId, life_of: ObjectLife, cls: type[LiveObject]) -> _Life:
        """一帧接在哪一生上：手里那一生还没结束就接着它，否则这一帧开始新的一生。"""

        life = self._lives.get(object_id)
        if life is not None and not life.ended:
            return life
        # 手里那一生已经结束、最终状态写不下去还欠着：同名新开的是新的一生，不接它的记账，上一生欠着的随之作废
        # （:ref:`存储对象::恢复`）。
        self._owing.pop(object_id, None)
        return self._begin(object_id, life_of, cls)

    def _begin(self, object_id: ObjectId, life_of: ObjectLife, cls: type[LiveObject]) -> _Life:
        """经 load 取回的，接着它的一生；没取回就打开的，是这个身份新的一生。"""

        resident = [item.name for item in self._descriptors[cls].fields if item.resident is not None]
        restored = self._restored.pop(object_id, None)
        if restored is None:
            # 新的一生从第 1 条数起；第一次写下时先删它在子表里的旧条目（:ref:`存储对象::恢复`）。
            life = _Life(cls, life_of, on_disk=dict.fromkeys(resident, 0), evicted=dict.fromkeys(resident, 0), fresh=True)
        else:
            kept, on_disk, evicted = restored
            life = _Life(cls, life_of, written=kept, on_disk=dict(on_disk), evicted=dict(evicted))
        life.evicting = dict.fromkeys(resident, 0)
        life.unseen = dict.fromkeys(resident, 0)
        self._lives[object_id] = life
        self._putting_away.discard(object_id)
        self._claim(object_id)
        # 新的一生不沿用上一生说过的：上一生的最终状态没写成、同名又新开时，它的记录还在。
        self._track(object_id, on_disk=None, owing_since=None)
        return life

    def _window(self, life: _Life, current: Snapshot) -> float | None:
        """自上次写下以后变过的留存字段里，最小的 ``may_lose``；没有留存字段变过时为 ``None``，不必写。"""

        return min((item.kept.may_lose for item in self._kept(life.cls) if item.kept is not None and self._changed(life, item, current)), default=None)

    def _changed(self, life: _Life, described: FieldDescriptor, current: Snapshot) -> bool:
        name = described.name
        if described.resident is not None:
            # 有序号大于盘上已写到的条目才算变过；头上 evict 移出的几条不是变化。
            return life.evicted[name] + len(_entries(current, name)) > life.on_disk[name]
        return life.written is None or not values_equal(current._state[name], life.written[name])

    def _owe(self, object_id: ObjectId, deadline: float) -> None:
        # 已经欠着时取较早的那个：期限只会提前。
        earlier = self._owing.get(object_id)
        self._owing[object_id] = deadline if earlier is None else min(earlier, deadline)
        if earlier is None:
            self._track(object_id, owing_since=time.time())

    def _cold_duties(self, object_id: ObjectId, life: _Life) -> Duties:
        """冷了而只有存储在看：记成请出中，交回“结束它”。收到帧时与每一拍都照这一条判断（:ref:`常驻与冷`）。

        冷不冷读快照里随提交物化的那一项，不重新执行 ``@cold``；别人在不在、来源在不在，读 Runtime 此刻的事实。
        """

        if life.latest is None or not life.latest.cold or object_id in self._putting_away or not self._only_store_watching(object_id, life.life):
            return Duties()
        # 先结束，最终状态随 CLOSED 交来再写下：决定之后、结束之前的提交一次不少。
        self._putting_away.add(object_id)
        return Duties(close=((object_id, life.life),))

    def _only_store_watching(self, object_id: ObjectId, life: ObjectLife) -> bool:
        """这一生仍是 Runtime 此刻的那一生，并且只有存储自己那一份观察、没有来源：``describe`` 与 ``statistics`` 都是同步的读数，事务里读得到。

        按身份读的 ``statistics`` 说的是此刻那一生：存储手里还是上一生的帧时，新一生恰好只有一位别人
        在看，读数也是 1（:ref:`存储对象::写`）。"""

        try:
            if self._runtime.describe(object_id).life != life:
                return False
            statistics = self._runtime.statistics(object_id)
        except ObjectNotFoundError:
            return False
        return statistics.observers == 1 and statistics.sources == 0

    async def _write(self, object_ids: list[ObjectId]) -> Duties:
        """一个 SQLite 事务写下这几个对象：父表 upsert，常驻字段还没落盘的条目追加进子表。

        先落盘，再离开内存：提交以后才交回头上多于 ``last`` 的几条。写失败时记进 ``failure``、写日志，这几行仍记作
        欠着，下一拍再试，不交回移出；业务对象不受牵连。
        """

        rows = [self._row(object_id) for object_id in object_ids]
        # 行里声明了活过断电的字段引用的字节，先于这一行落盘：行落了盘、字节还在页缓存里，断电以后行读得回来，字节没了。
        durable = set() if self._contents is None else {digest for row in rows for digest in row_references(row.cls, row.parent, _entry_values(row), durable=True)}
        try:
            await self._in_database(_commit, self._engine, self._tables, rows, self._sync(durable))
        except Exception as error:
            logger.exception("store %s could not write %s", self._engine.url.database, object_ids)
            self.failure = f"{type(error).__name__}: {error}"
            self._last_error = error
            now = anyio.current_time()
            for object_id in object_ids:
                self._owe(object_id, now)
            return Duties()
        self.failure = None
        duties = Duties()
        for row in rows:
            duties = duties + self._written(row)
        return duties

    def _row(self, object_id: ObjectId) -> _Row:
        life = self._lives[object_id]
        assert life.latest is not None
        entries: dict[str, list[tuple[int, object]]] = {}
        for described in self._kept(life.cls):
            if described.resident is not None:
                name = described.name
                first = life.evicted[name] + 1
                values = _entries(life.latest, name)
                entries[name] = [(first + index, wire_value(value)) for index, value in enumerate(values) if first + index > life.on_disk[name]]
        parent = encode_row(self._descriptors[life.cls], object_id, life.latest._state)
        return _Row(object_id, life.cls, parent, entries, life.fresh)

    def _written(self, row: _Row) -> Duties:
        object_id = row.object_id
        life = self._lives[object_id]
        assert life.latest is not None
        self._owing.pop(object_id, None)
        life.fresh = False
        life.written = {item.name: life.latest._state[item.name] for item in self._kept(life.cls) if item.resident is None}
        evict: list[tuple[ObjectId, ObjectLife, str, int]] = []
        for described in self._kept(life.cls):
            if described.resident is None:
                continue
            name = described.name
            in_memory = len(_entries(life.latest, name))
            life.on_disk[name] = life.evicted[name] + in_memory
            # 条目都已在盘上：多于 last 的几条可以离开内存；交回过、还没执行的，与执行了、这一帧里还在的，不再交。
            surplus = in_memory - life.evicting[name] - life.unseen[name] - described.resident.last
            if surplus > 0 and not life.ended:
                life.evicting[name] += surplus
                evict.append((object_id, life.life, name, surplus))
        if life.ended:
            self._end(object_id)
        else:
            self._track(object_id, on_disk=life.latest.version, owing_since=None)
        return Duties(evict=tuple(evict))

    def _end(self, object_id: ObjectId) -> None:
        """一个结束了的对象，最终状态已经写下：请出内存的记作在盘上，其余不再管。"""

        life = self._lives.pop(object_id)
        if object_id in self._putting_away:
            self._putting_away.discard(object_id)
            self._track(object_id, life=life, on_disk=None, owing_since=None, away=True)
        else:
            self.objects = {name: tracked for name, tracked in self.objects.items() if name != object_id}

    def _track(self, object_id: ObjectId, *, life: _Life | None = None, **changes: object) -> None:
        life = life or self._lives[object_id]
        current = self.objects.get(object_id) or Tracked(self._descriptors[life.cls].name)
        resident = {name: (life.on_disk[name], life.evicted[name]) for name in life.on_disk}
        self.objects = {**self.objects, object_id: replace(current, **({"resident": resident, "away": False} | changes))}

    def _claim(self, object_id: ObjectId) -> None:
        if object_id in self._unclaimed:
            self._unclaimed.discard(object_id)
            self.stale = len(self._unclaimed)

    def _kept(self, cls: type[LiveObject]) -> tuple[FieldDescriptor, ...]:
        return tuple(item for item in self._descriptors[cls].fields if item.kept is not None)

    # 读。

    async def _read_records(self, object_id: ObjectId, name: str, after: int, limit: int) -> tuple[FieldDescriptor, list[Any]]:
        life = self._lives.get(object_id)
        cls = life.cls if life is not None else await self._in_database(self._owner, object_id, name)
        described = next((item for item in self._descriptors[cls].fields if item.name == name), None)
        if described is None or described.resident is None:
            raise UnknownRecordError(object_id, name, f"not a resident record of {cls.__qualname__}")
        on_disk = None if life is None else life.on_disk[name]
        stored = await self._in_database(self._stored_entries, cls, object_id, name, after, on_disk, limit)
        if life is None or life.latest is None:
            return described, stored
        # 还在内存里、没写下的条目：序号是已经移出的条数加它在内存里的位置。
        first = life.evicted[name] + 1
        floor = max(after, life.on_disk[name])
        pending = [wire_value(value) for index, value in enumerate(_entries(life.latest, name)) if first + index > floor]
        return described, (stored + pending)[:limit]

    async def _in_database[**P, T](self, function: Callable[P, T], *args: P.args, **kwargs: P.kwargs) -> T:
        return await anyio.to_thread.run_sync(lambda: function(*args, **kwargs), limiter=self._database)

    def _sync(self, digests: set[str]) -> Callable[[], None]:
        return partial(_sync_all, self._contents, digests) if self._contents is not None and digests else _nothing

    def _back_up(self, destination: Path) -> None:
        try:
            backup_live(self._engine, self._classes, destination, self._contents)
        except FileExistsError as error:
            raise DestinationExistsError(Path(error.filename) if error.filename is not None else destination) from error

    def _read(self, object_id: ObjectId) -> tuple[type[LiveObject], dict[str, object], dict[str, int]] | None:
        found = [(cls, kept) for cls in self._classes if (kept := read_row(self._engine, cls, object_id)) is not None]
        if not found:
            return None
        if len(found) > 1:
            raise ValueError(f"{object_id!r} has a row in {sorted(table_name(cls) for cls, _ in found)}; one identity belongs to one class")
        [(cls, kept)] = found
        on_disk: dict[str, int] = {}
        with self._engine.connect() as connection:
            for described in self._kept(cls):
                if described.resident is not None:
                    entries = self._tables.tables[resident_table_name(cls, described.name)]
                    latest = sqlalchemy.select(sqlalchemy.func.max(entries.c.seq)).where(entries.c.object_id == object_id)
                    on_disk[described.name] = connection.execute(latest).scalar() or 0
        return cls, kept, on_disk

    def _owner(self, object_id: ObjectId, name: str) -> type[LiveObject]:
        with self._engine.connect() as connection:
            for cls in self._classes:
                parent = self._tables.tables[table_name(cls)]
                kept = any(item.name == name and item.resident is not None for item in self._descriptors[cls].fields)
                if kept and connection.execute(sqlalchemy.select(parent.c.object_id).where(parent.c.object_id == object_id)).first():
                    return cls
        raise UnknownRecordError(object_id, name, "the store has no such object with this resident record")

    def _stored_entries(self, cls: type[LiveObject], object_id: ObjectId, name: str, after: int, on_disk: int | None, limit: int) -> list[Any]:
        entries = self._tables.tables[resident_table_name(cls, name)]
        query = sqlalchemy.select(entries.c.value).where(entries.c.object_id == object_id, entries.c.seq > after)
        if on_disk is not None:
            query = query.where(entries.c.seq <= on_disk)
        with self._engine.connect() as connection:
            return list(connection.execute(query.order_by(entries.c.seq).limit(limit)).scalars())

    def _delete(self, object_id: ObjectId) -> None:
        with self._engine.begin() as connection:
            for table in self._tables.tables.values():
                connection.execute(table.delete().where(table.c.object_id == object_id))


def _entries(snapshot: Snapshot, name: str) -> list[object]:
    values = snapshot._state[name]
    assert isinstance(values, list)
    return values


def _entry_values(row: _Row) -> dict[str, list[object]]:
    return {name: [value for _, value in entries] for name, entries in row.entries.items()}


def _sync_all(contents: ContentStore, digests: set[str]) -> None:
    for digest in digests:
        contents.sync(digest)


def _nothing() -> None:
    pass


def _commit(engine: Engine, tables: sqlalchemy.MetaData, rows: list[_Row], before: Callable[[], None]) -> None:
    """一个 SQLite 事务写下几行：要么全写下，要么一行都不写。``before`` 在事务之前做（让行引用的字节落盘）。"""

    before()
    with engine.begin() as connection:
        for row in rows:
            _write_row(connection, tables, row)


def _write_row(connection: sqlalchemy.Connection, tables: sqlalchemy.MetaData, row: _Row) -> None:
    """新的一生先删子表里的旧条目，常驻条目追加，父表 upsert。"""

    for name, entries in row.entries.items():
        child = tables.tables[resident_table_name(row.cls, name)]
        if row.fresh:
            connection.execute(child.delete().where(child.c.object_id == row.object_id))
        if entries:
            connection.execute(child.insert(), [{"object_id": row.object_id, "seq": seq, "value": value} for seq, value in entries])
    values = {name: value for name, value in row.parent.items() if name != "object_id"}
    upsert = sqlite_insert(tables.tables[table_name(row.cls)]).values(row.parent)
    connection.execute(upsert.on_conflict_do_update(index_elements=["object_id"], set_=values) if values else upsert.on_conflict_do_nothing())


def _stored_ids(engine: Engine, tables: sqlalchemy.MetaData, classes: tuple[type[LiveObject], ...]) -> set[ObjectId]:
    with engine.connect() as connection:
        return {object_id for cls in classes for object_id in connection.execute(sqlalchemy.select(tables.tables[table_name(cls)].c.object_id)).scalars()}


class Storage:
    """:func:`open_store` 交给装配它的那一方的本地入口；它的方法收 Python 函数，所以不是存储对象的命令。

    方法在事务外调用，经 ``runtime.submit`` 进存储对象的私有入口，与写入排在同一条队上。领域方法里不调它们：领域不认识
    存储，也不该在锁里等一次 IO（:ref:`死亡与进程结束`）。
    """

    def __init__(self, runtime: Runtime, store: Store, supervisor: _Supervisor) -> None:
        self._runtime = runtime
        self._store = store
        self._supervisor = supervisor

    async def load[T: LiveObject](self, object_id: ObjectId, make: Callable[[Mapping[str, object]], T]) -> T | None:
        """这个身份在库里有一行，就用它构造对象并填回留存的字段；没有就返回 ``None``。

        ``make`` 收到按注解解析好的留存字段，只负责满足类的构造函数；构造完以后，每个留存字段都被填成库里的值，常驻字段
        填成子表里最后 ``last`` 条。对象还没打开，填回是普通的赋值。取回的对象接着它的一生：常驻记录的序号接着数。

        这个身份刚结束、结束还排在存储的观察里时，先等它的最终状态写下再读库：不然读回的是结束之前的某一版，新的一生
        从旧处接着数，与随后写下的最终状态撞号（:ref:`存储对象::恢复`）。
        结束时写不下去、最终状态还欠着的，读库之前再写一次。

        :raises TypeError: ``make`` 构造出的不是库里那一行所属的类。
        :raises ValueError: 这个身份此刻还开着（再取回一份打开，就是同一身份的两个对象），或在两个类的表里都有一行。
        :raises StoreFlushError: 上一生欠着的最终状态再写一次仍写不下去：不交回结束之前的旧行，接着它的一生会丢掉最后的修改。
        """

        if any(descriptor.object_id == object_id for descriptor in self._runtime.objects()):
            raise ValueError(f"{object_id!r} is still open; load it after it has ended")
        await self._supervisor.until_ended(object_id)
        loaded = (await self._runtime.submit(self._store._load, object_id)).value
        if isinstance(loaded, StoreFlushError):
            raise loaded
        found = cast(tuple[type[LiveObject], dict[str, object]] | None, loaded)
        if found is None:
            return None
        cls, kept = found
        instance = make(kept)
        if not isinstance(instance, cls):
            raise TypeError(f"{object_id!r} is stored as {cls.__qualname__}, make built a {type(instance).__qualname__}")
        for name, value in kept.items():
            setattr(instance, name, value)
        return instance

    async def forget(self, object_id: ObjectId) -> None:
        """这个对象死了：删掉它那一行与子表里的行。由执行死亡决定的那一方，在结束它以后调用。

        :raises ValueError: 这个身份此刻还开着：先结束它，再说它死了；开着时删掉，看目录的监督会把它接上，行随下一次
            写入又回来。
        """

        if any(descriptor.object_id == object_id for descriptor in self._runtime.objects()):
            raise ValueError(f"{object_id!r} is still open; end it first, then forget it")
        await self._runtime.submit(self._store._forget, object_id)

    async def records(self, object_id: ObjectId, field: str, *, after: int = 0, limit: int = 100) -> list[Any]:
        """:meth:`Store.records` 的本地入口：同样的条目，按字段的注解还原成领域值。

        序号 ``seq`` 从 1 数起，第几条就是几（:ref:`表是留存字段的投影`）。

        :raises UnknownRecordError: 这个字段不是这个对象的常驻记录，或库里没有这个对象。
        """

        result = (await self._runtime.submit(self._store._records, object_id, field, after, limit)).value
        described, items = cast(tuple[FieldDescriptor, list[Any]], result)
        return cast(list[Any], parse(public_annotation(described.type_hint, described.metadata), items))


class _Supervisor:
    """存储在事务外的那一半：看目录、看帧与拍子，执行入口交回的待办。"""

    def __init__(
        self,
        runtime: Runtime,
        store: Store,
        watch: ObjectWatch,
        contracts: Mapping[str, type[LiveObject]],
        watching: dict[ObjectId, type[LiveObject]],
    ) -> None:
        self.runtime = runtime
        self.store = store
        self.watch = watch
        self.contracts = contracts
        # 加进了观察、这一次加入的结束（CLOSED 或 REMOVED）还没处理完的对象，与它的类；存储对象读同一份。
        self.watching = watching
        self.leaving = anyio.Event()
        self.drained = anyio.Event()
        # 等某个身份这一次加入观察的结束处理完的人（Storage.load）：处理完、出了名单就通知。
        self._ended: dict[ObjectId, anyio.Event] = {}

    async def until_ended(self, object_id: ObjectId) -> None:
        """等这个身份这一次加入观察的结束处理完、最终状态写下；不在名单上就不等。

        存储正在离开时不等：离开时监督读完
        每个结束才放手，这时再取回、打开的对象本来就不归它写。"""

        if object_id not in self.watching or self.leaving.is_set():
            return
        await self._ended.setdefault(object_id, anyio.Event()).wait()

    async def follow_directory(self) -> None:
        async with aclosing(self.runtime.directory()) as directory:
            async for opened in directory:
                for descriptor in opened:
                    cls = self.contracts.get(contract_id(descriptor))
                    if cls is not None and descriptor.object_id is not None:
                        await self._watch(descriptor.object_id, cls)

    async def _watch(self, object_id: ObjectId, cls: type[LiveObject]) -> None:
        # 加进观察与记进名单不可分：在两者之间被取消，离开时就要等一个永远不来的结束，或漏写一个对象。
        with anyio.CancelScope(shield=True):
            # 名单按身份记，一个身份一次只跟一生：这一次加入的结束还没读到时不加，同一身份关了又开，
            # 由读到旧结束的那一方接上新的一生（_rewatch）。
            if self.leaving.is_set() or object_id in self.watching:
                return
            try:
                await self.watch.add(object_id)
            except (ObjectNotFoundError, RuntimeClosedError):
                # 两帧目录之间又结束了：它没留下要存的事实。
                return
            self.watching[object_id] = cls

    async def follow_frames(self) -> None:
        """看帧与看拍子：一个循环，待办只在这里执行（理由见模块说明）。"""

        try:
            deadline = anyio.current_time() + TICK
            while True:
                if self.leaving.is_set():
                    await self._finish_open()
                    if not self.watching:
                        return
                if anyio.current_time() >= deadline:
                    await self._carry_out(cast(Duties, (await self.runtime.submit(self.store._tick)).value))
                    deadline = anyio.current_time() + TICK
                    continue
                received = None
                # 等帧的时限就是下一拍：取帧在这里被取消是安全的，槽里的内容在取到之前不动。
                with anyio.move_on_after(deadline - anyio.current_time()):
                    try:
                        received = await anext(self.watch)
                    except StopAsyncIteration:
                        return
                if received is not None:
                    # 存储对象只加入对象，不纳入目录（它看目录走 Runtime.directory()）：每一项都是某个对象的。
                    assert isinstance(received, ObjectItem)
                    await self._handle(received.object_id, received.life, received.content)
        finally:
            # 不再读结束了：还在等的 load 不能一直等下去。
            for ended in self._ended.values():
                ended.set()
            self.drained.set()

    async def _handle(self, object_id: ObjectId, life: ObjectLife, item: ObservationFrame | WatchEnd) -> None:
        cls = self.watching[object_id]
        duties = cast(Duties, (await self.runtime.submit(self.store._seen, object_id, life, cls, item)).value)
        if isinstance(item, WatchEnd):
            # 处理完结束才出名单：在两者之间跑进来的 forget 要知道还有一个结束排着（Store._forget）。
            del self.watching[object_id]
            if (ended := self._ended.pop(object_id, None)) is not None:
                ended.set()
        await self._carry_out(duties)
        if isinstance(item, WatchEnd) and not self.leaving.is_set():
            await self._rewatch(object_id)

    async def _rewatch(self, object_id: ObjectId) -> None:
        """这一次加入的结束读完了：同一身份要是已经又开了（目录那时因为它还在名单里没有加），现在接上它新的一生。"""

        try:
            cls = self.contracts.get(contract_id(self.runtime.describe(object_id)))
        except ObjectNotFoundError:
            return
        if cls is not None:
            await self._watch(object_id, cls)

    async def _carry_out(self, duties: Duties) -> None:
        # 比对此刻的那一生与发起移出、结束之间不插 await：比完就进 Runtime 的入口。
        for object_id, life, name, count in duties.evict:
            if not self._current(object_id, life):
                # 那一生已经结束（同名的也许又开了）：那几条早已在盘上，上一生的最终状态随它的结束交来。
                continue
            try:
                await self.runtime.evict(object_id, name, count)
            except ObjectNotFoundError:
                # 已经结束：那几条早已在盘上，最终状态随结束交来。
                continue
            await self.runtime.submit(self.store._evicted, object_id, life, name, count)
        for object_id, life in duties.close:
            if not self._current(object_id, life):
                # 判断它冷了的那一生已经结束：同名新开的那一生不是存储判断过的，不去结束它。
                continue
            with suppress(ObjectNotFoundError):
                # 主人已经先结束了它：最终状态照样随结束交来。
                await self.runtime.close_object(object_id)

    def _current(self, object_id: ObjectId, life: ObjectLife) -> bool:
        try:
            return self.runtime.describe(object_id).life == life
        except ObjectNotFoundError:
            return False

    async def _finish_open(self) -> None:
        """存储正在离开而对象还开着：写下它此刻的状态，再移出观察，它的 REMOVED 随后读到。

        存储比它服务的对象活得久，正常装配下这里没有对象；对象开在 Runtime 顶层、或装配次序写错时才有。
        """

        for object_id in tuple(self.watch.objects):
            try:
                snapshot = await self.runtime.snapshot(object_id)
                life = self.runtime.describe(object_id).life
            except ObjectNotFoundError:
                # 正在结束：最终状态与结束排在观察里。
                continue
            assert life is not None, "an opened object always has a life"
            await self.runtime.submit(self.store._final, object_id, life, self.watching[object_id], snapshot)
            with suppress(KeyError):
                self.watch.remove(object_id)


@asynccontextmanager
async def open_store(
    runtime: Runtime,
    spec: StoreSpec,
    *,
    object_id: ObjectId = "store",
    engine: EngineOptions | None = None,
    contents: ContentStore | None = None,
) -> AsyncIterator[Storage]:
    """开门：开库（认领托管租约、建引擎、核对版本，空库升到最新）、打开存储对象、起监督；退出时写完欠着的，放下租约。

    存储在它服务的对象组之前进入、之后退出：开门时主人要从它 ``load``，对象结束时它要写下最终状态
    （:ref:`死亡与进程结束`）。退出时先不再接新的对象，再读完观察里排着的每个对象的结束、
    写下最终状态，再写完欠着的，最后结束存储对象自己；这几步是存储拥有的收尾，应用以异常或取消（包括 asyncio 的原生
    ``Task.cancel()``）退出时同样做完，全部做完才交出（:ref:`拥有者的退出等收尾做完`）。

    :param contents: 行里引用的内容住的那个内容仓（:func:`~hypermorph.content.open_content` 交出的那一个）。给了，
        存储就在它那里登记成持有者：回收时问它的行引用了哪些；写一行之前让活过断电的字节落盘；备份
        把行引用的字节一起拷走（:ref:`二进制的值：大的挪到行外`）。内容仓要比存储活得久，在它外面进入。
    :raises StoreLockedError: 另一托管服务或维护操作持有同一份存储租约。
    :raises StoreOutOfDateError: 已有的库不在迁移脚本的最新版。
    :raises StoreFlushError: 离开时还欠着没写下的，再写一次仍写不下去；离开的每一步已经做完，托管租约已经放下。应用的正文
        也出了错时，与正文的错误一起成组交付。
    """

    async with open_database(spec, engine) as sql:
        unclaimed = await anyio.to_thread.run_sync(_stored_ids, sql, table_projection(*spec.classes), spec.classes)
        watching: dict[ObjectId, type[LiveObject]] = {}
        store = Store(runtime, sql, spec, unclaimed, watching, contents)
        contracts = {contract_id(describe_type(cls)): cls for cls in spec.classes}

        async def referenced() -> set[str]:
            return cast(set[str], (await runtime.submit(store._referenced)).value)

        body: BaseException | None = None
        # 离开分两段：先收监督、写完欠着的，再由它自己的对象组结束存储对象。交付覆盖整次离开（:ref:`拥有者的退出等收尾做完`）：
        # 两段接到的取消与失败记进同一个 ending，等对象组也退出了才交，各段的取消只交第一份。
        ending = OwnedExit(None)
        with runtime.watch_objects() as watch:
            try:
                async with runtime.object_group() as own:
                    own.open(object_id, store)
                    supervisor = _Supervisor(runtime, store, watch, contracts, watching)
                    with contents.holding(referenced) if contents is not None else nullcontext():
                        # 两个监督各在屏蔽取消的作用域里跑，只由存储自己的离开结束：外面的取消（Ctrl+C、宿主超时）同样落在这个
                        # 任务组里，看帧的监督要是被取消，它的 finally 设下 drained，离开时等的“读完了”当场成立，排在观察里的
                        # 最终状态没读就走了（:ref:`打开与关闭`）。任务组的 cancel_scope 盖不到屏蔽的
                        # 子任务：看帧的监督读完每个结束自己返回，看目录的监督由离开的最后一步取消 directory。
                        directory = anyio.CancelScope(shield=True)

                        async def follow_directory() -> None:
                            with directory:
                                await supervisor.follow_directory()

                        async def follow_frames() -> None:
                            with anyio.CancelScope(shield=True):
                                await supervisor.follow_frames()

                        try:
                            async with anyio.create_task_group() as supervision:
                                following_directory = supervision.start_soon(follow_directory)
                                following_frames = supervision.start_soon(follow_frames)
                                try:
                                    yield Storage(runtime, store, supervisor)
                                except BaseException as error:
                                    # 任务组会把穿过它的错误包进 ExceptionGroup，哪怕只有正文出错；正文的错误要原样交给调用方，
                                    # 所以先接住、离开任务组再抛（贡献指南“协程、取消与资源结束”）。取消不是 Exception，照常穿过。
                                    # 监督自己失败时任务组叫醒正文的那一份取消不是调用方的，不记，交出的是监督的失败。
                                    body = body_error(supervision, error)
                                    if not isinstance(error, Exception):
                                        raise
                                finally:
                                    # 离开是存储拥有的收尾（:ref:`拥有者的退出等收尾做完`）：每一步等的都是一份完成，
                                    # asyncio 的原生取消打断以后接着等同一份，等完再交出。
                                    ending = OwnedExit(body)
                                    supervisor.leaving.set()
                                    try:
                                        await ending.wait(supervisor.drained.wait)
                                        await ending.wait(supervision.start_soon(_final_flush, runtime, store, ending).wait)
                                    finally:
                                        directory.cancel()
                                        await ending.wait(following_directory.wait)
                                        await ending.wait(following_frames.wait)
                        except BaseException as passing:
                            _settle(ending, passing, body)
                # 正文的异常与取消都没有穿进对象组：对象组以正常离开结束存储对象，它途中接到的取消与失败是这次离开的后一段。
            except BaseException as passing:
                _settle(ending, passing, body)
        ending.deliver("store body and cleanup failures")
        if body is not None:
            raise body


async def _final_flush(runtime: Runtime, store: Store, ending: OwnedExit) -> None:
    """存储离开时最后一次写完欠着的，写不下去的记进 ``ending``。

    它在监督任务组的子任务里等结果，最后一次写入因此只提交一次：拥有者被原生取消打断时只接着等这个子任务结束；
    拥有者自己去等 ``submit``，一被打断就领不回这一次的结果，再交一次又会多接纳一条事务。
    """

    with anyio.CancelScope(shield=True):
        unwritten = cast(StoreFlushError | None, (await runtime.submit(store._flush_all)).value)
        if unwritten is not None:
            # 写不下去的与取消一起交出，不让关门的人以为全部在盘上。
            ending.add(unwritten)


def _settle(ending: OwnedExit, passing: BaseException, body: BaseException | None) -> None:
    """把离开途中穿出来的一个异常记进存储的离开：穿过的正文取消已经是正文；任务组退出时最后一个检查点上来的取消、对象组结束存储对象时接到的取消记作途中的取消；监督、最后一次写入或结束存储对象自己失败，成组而来时逐个分辨，记作途中的取消或清理失败。"""

    if passing is body:
        return
    if isinstance(passing, BaseExceptionGroup):
        for failure in passing.exceptions:
            _settle(ending, failure, body)
    elif isinstance(passing, anyio.get_cancelled_exc_class()):
        ending.cancelled(passing)
    else:
        ending.add(passing)
