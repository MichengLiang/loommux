"""托管的核心：一位全知的管家对象、三种报告与业务的形状；它不认识任何一样业务。

大家经管家一处看见世界此刻的样子——公共配置与版本、排着的组、在飞的任务、最近落地的一小段——再挑自己要看、要按的那一部分
（:ref:`托管：会吐流的东西交给一位管家`）。在飞的任务是状态里的一项，不是各自的对象，“在飞”只记这一处。

板上只放此刻（:ref:`板上只放此刻`）：在飞的一次飞行是业务的单位，没落地之前它的全文都在板上；``recent`` 是自动的置顶，
``pinned`` 是有人钉上来的置顶，两者都是档案的一个视图；落了地的全文与更早的在档案里，``detail`` 与 ``history`` 是各人
自己的阅读。

领域命令只改状态：``start`` 把一组意图搬进 ``flights``，``cancel`` 撤回排着的、把在飞的写成取消中。接上、收掉每一次
飞行是托管的监督在事务外做的（:mod:`hypermorph.hosting.application`）；它交回的报告与落地都带着任务编号，编号不在
``flights`` 里就放下。编号由管家发、不重用，所以不需要别的代次。

应用的管家继承 :class:`Hosting`：为每样业务加一条布置命令，正文交给 :meth:`Hosting._arrange`。公共配置的样子属于对面，不属于
托管：核心只有自己用得着的并发上限（限流器跟着它），加上版本与秘密。一类对面要的别的配置（讲述台的地址、请求头与读超时，
一个模型服务的模型名……）由子类声明成普通的公开字段，名字登记在 :attr:`Hosting.settings` 里，再写一个带真实签名的
``configure``，正文交给 :meth:`Hosting._configure`。这些写给写子类的人，所以住在这里；:class:`Hosting` 的类说明写给用管家的人，
没写说明的子类继承的是那一份。
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Annotated, Any, ClassVar, Literal, Protocol, TypedDict

import anyio
from annotated_types import Ge, Le, MinLen
from pydantic import BaseModel

from hypermorph.objects.fields import Caller, Description, OptionsFrom, Title, UpdateMode, ValueTitles, state_field
from hypermorph.objects.live import LiveObject
from hypermorph.objects.semantics import guard, irreversible, modifies

#: ``recent`` 只留最近落地的这么多条；全文与更早的在档案里。
RECENT = 20

#: 落地摘要里输出末尾留几个字。
EXCERPT = 60

type Phase = Annotated[Literal["flying", "cancelling"], ValueTitles(flying="飞行中", cancelling="取消中")]
type Ending = Annotated[
    Literal["completed", "failed", "cancelled", "interrupted"],
    ValueTitles(completed="完成", failed="失败", cancelled="已取消", interrupted="中断"),
]


@dataclass(frozen=True)
class Output:
    """往名叫 ``stream`` 的那一条输出追加一段。

    一样东西可能同时吐几条都在长的输出（子进程的标准输出与标准错误、模型的思考与回答）；几条、各叫什么只有业务知道，
    托管的核心按名字分开追加，不认识任何一个名字。只有一条的用默认的 ``output``。
    """

    text: str
    stream: str = "output"


@dataclass(frozen=True)
class Log:
    """记一行日志：连上了、状态码、对面怎样结束。"""

    line: str


@dataclass(frozen=True)
class Now:
    """此刻的样子，新的一版换掉旧的：收了多少字节、一位小管家此刻的摘要。值要能写进公开状态。"""

    value: Any


type Report = Output | Log | Now


@dataclass(frozen=True)
class Business[P: BaseModel]:
    """一样业务：名字、参数模型与来源工厂。

    ``open(手, 参数)`` 用手里的资源打开这一件，把它吐出的东西读成报告；手是
    :class:`~hypermorph.hosting.application.Hands`，对面的资源在它的 ``resources`` 里。来源怎样结束、
    结局怎样解释，归托管的飞行任务，业务只管吐。
    """

    name: str
    input: type[P]
    open: Callable[[Any, P], AsyncIterator[Report]]


class Intent(TypedDict):
    """排着的一件：管家发的编号、业务名与按参数模型解析过的参数。"""

    # 字段的标题是看板与检查器表头上的字：屏幕上的说法从描述取，不在组件里再写一遍。
    id: Annotated[str, Title("任务")]
    business: Annotated[str, Title("业务")]
    params: Annotated[dict[str, Any], Title("参数")]


class Flight(TypedDict):
    """在飞的一件：所属的组与业务、参数、阶段、按名字分开的几条输出、最后长的是哪一条、日志、此刻的样子、用的是第几版配置（还没取时为空）。"""

    group: Annotated[str, Title("组")]
    business: Annotated[str, Title("业务")]
    params: Annotated[dict[str, Any], Title("参数")]
    phase: Annotated[Phase, Title("阶段")]
    # 输出与日志在飞行期间只在末尾长：每一条输出与日志都声明追加，报告每来一块，看的人只收到新长出来的那一段，不是整段重发。
    # 追加声明写在映射的值上，按名字新开的一条第一次整条交出，此后只交新长的一段。
    streams: Annotated[dict[str, Annotated[str, UpdateMode("append")]], Title("输出")]
    # 落地摘要取它的末尾：这一件最后在说什么。只在换了一条时变，跟着同一条长的报告不产生它的更新。
    latest: Annotated[str | None, Title("最后长的输出")]
    log: Annotated[list[str], Title("日志"), UpdateMode("append")]
    now: Annotated[Any, Title("此刻")]
    version: Annotated[int | None, Title("配置版本")]


class Landed(TypedDict):
    """最近落地的一件：结局与最后长的那条输出的末尾几十个字；全文在档案里。"""

    id: Annotated[str, Title("任务")]
    group: Annotated[str, Title("组")]
    business: Annotated[str, Title("业务")]
    ending: Annotated[Ending, Title("结局")]
    excerpt: Annotated[str, Title("末尾")]
    error: Annotated[str | None, Title("错误")]


class Summary(TypedDict):
    """一位管家的摘要：上一层托管它时只看这一份，命令行看全景时也读它。"""

    flying: int
    queued: dict[str, int]
    recent: list[Landed]
    version: int


class Pin(TypedDict):
    """钉上来的一组：谁钉的、什么时候钉的、钉几件，与这一组最近落地的那几件（新的在前）。"""

    by: Annotated[str, Title("谁钉的")]
    at: Annotated[datetime, Title("钉上的时刻")]
    limit: Annotated[int, Title("钉几件")]
    items: Annotated[list[Landed], Title("最近落地的")]


class Record(TypedDict):
    """档案里的一行，不带输出全文与日志：哪一件、哪一组、哪样业务、参数、结局（还写着飞行中的是 ``flying``）、配置版本与那一版的公开配置、最后一版此刻、错误与起止时刻（Unix 秒）。

    全文与日志用 ``detail`` 取。"""

    id: str
    group: str
    business: str
    params: dict[str, Any]
    ending: Literal["flying", "completed", "failed", "cancelled", "interrupted"]
    version: int | None
    settings: dict[str, Any] | None
    now: Any
    error: str | None
    started: float
    ended: float | None


class Detail(TypedDict):
    """一件的全部：在飞的是板上那一项（``ending`` 是 ``flying``，``phase`` 是飞行中或取消中，``settings`` 为空）；落了地的是档案那一行加各条输出的全文与日志（``phase`` 为空）。"""

    id: str
    group: str
    business: str
    params: dict[str, Any]
    ending: Literal["flying", "completed", "failed", "cancelled", "interrupted"]
    phase: Phase | None
    streams: dict[str, str]
    log: list[str]
    now: Any
    version: int | None
    settings: dict[str, Any] | None
    error: str | None


class Records(Protocol):
    """一位管家在档案里的那几行；同步方法，管家的只读命令放到线程里调。"""

    def detail(self, task_id: str) -> Detail | None:
        """一件的那一行加各条输出的全文与日志；档案里没有这一件时为 None。"""
        ...

    def history(self, group: str | None, limit: int) -> list[Record]:
        """最近的几行，新的在前；给了组时只列这一组。"""
        ...

    def recent(self, group: str | None, limit: int) -> list[Landed]:
        """最近落地的几件，旧的在前；给了组时只列这一组。"""
        ...


class UnknownTaskError(LookupError):
    """这个编号既不在排着的组里，也不在飞行里：没布置过，或者已经落地。"""


class UnknownBusinessError(LookupError):
    """管家的业务命令交来了一样不在 ``businesses`` 里的业务。"""


class Hosting(LiveObject):
    """一位管家：大家经它看见一批批任务此刻的样子，挑一件细看、停掉，或把跑完的整段拿走。

    布置命令把一组意图排进 ``queued``；``start`` 让这一组起飞，每件拿到名额以后才取公共配置发出，在飞时全部输出都在
    ``flights`` 里；``cancel`` 撤回排着的一件，或停掉在飞的一件。落了地的离开板子进档案：``recent`` 是最近落地的一小段，
    ``pin`` 把某一组钉上来，``detail`` 与 ``history`` 从档案里取全文与记录。``configure`` 改公共配置，版本加一，只影响之后
    发出的那几件。
    """

    public_errors = (UnknownTaskError,)

    #: 这位管家托管的业务；子类列出，业务命令布置的业务必须在其中，托管的监督按名字找回它。
    businesses: ClassVar[tuple[Business[Any], ...]] = ()

    #: 公共配置的字段名：开门时给得了、``_configure`` 改得了、发出请求时交给业务、进档案的就是这几项。子类往上加自己声明的。
    settings: ClassVar[tuple[str, ...]] = ("concurrency",)

    concurrency: Annotated[int, Ge(1), Title("并发上限"), Description("此刻的公共配置：同时在飞的请求最多几个")] = 4
    version: Annotated[int, Title("配置版本"), Description("公共配置每改一次加一；每次飞行记下它用的那一版，跟着进档案")] = 1
    secrets: Annotated[dict[str, str], Title("秘密"), Description("带秘密的配置：名字与值的末四位；值在托管的手里，发出时交给业务")] = state_field(default_factory=dict)
    # 区块的标题说的是一组；排着的一件有它自己的说法，写在 Intent 这一层，看板的状态徽标与检查器的表头从这里取。
    queued: Annotated[dict[str, list[Annotated[Intent, Title("排着")]]], Title("排着的组"), Description("此刻排着的：组名到还没开跑的意图；不留存"), UpdateMode("mapping")] = state_field(default_factory=dict)
    flights: Annotated[
        dict[str, Flight],
        Title("在飞的"),
        Description("此刻在飞的：任务编号到这一次飞行；一次飞行没落地，它的全部输出都在这里，落地以后进档案"),
        UpdateMode("mapping"),
    ] = state_field(default_factory=dict)
    recent: Annotated[
        list[Landed],
        Title("刚落地的"),
        Description(f"自动置顶：最近落地的 {RECENT} 件，不论哪一组；全文与更早的在档案里，用 detail 与 history 取"),
        UpdateMode("collection"),
    ] = state_field(default_factory=list)
    pinned: Annotated[
        dict[str, Pin],
        Title("钉着的"),
        Description("有人钉上来的几组：谁钉的、什么时候钉的，与这一组最近落地的几件；这一组再落地就跟着换。不留存"),
        UpdateMode("mapping"),
    ] = state_field(default_factory=dict)

    def __init__(
        self,
        *,
        issued: int = 0,
        secrets: Mapping[str, str] | None = None,
        recent: Iterable[Landed] = (),
        records: Records | None = None,
        settings: Mapping[str, Any] | None = None,
    ) -> None:
        """开门时由档案与配置交来的几样。

        :param issued: 已经发过的最大任务序号；开门时由档案给出，编号在重启前后不重复。
        :param secrets: 带秘密的配置的展示：名字到末四位。值本身不交给对象。
        :param recent: 档案里最近落地的几件，开门时重建 ``recent``。
        :param records: 这位管家在档案里的那几行；没有时只读命令只看得到还在飞的。
        :param settings: 开门时的公共配置：:attr:`settings` 登记过的名字到值；不给的、值为 None 的照字段默认值。之后用
            ``configure`` 改。
        :raises ValueError: 给了没登记过的名字。
        """

        super().__init__()
        self._issued = issued
        self._records = records
        self.secrets = dict(secrets or {})
        self.recent = list(recent)[-RECENT:]
        for name, value in self._registered(settings or {}).items():
            if value is not None:
                setattr(self, name, value)

    @modifies("concurrency", "version")
    def configure(self, concurrency: Annotated[int, Ge(1), Title("并发上限")] | None = None) -> int:
        """改公共配置。

        只改给了的几项；有一项真的变了，配置版本加一。已经在飞的请求照它出发时的那一版跑完，之后发出的取新的。

        :param concurrency: 同时在飞的请求最多几个；调低不打断在飞的。
        :returns: 改完以后的配置版本。
        """

        return self._configure(concurrency=concurrency)

    @modifies("queued", "flights")
    def start(self, group: Annotated[str, OptionsFrom("queued"), Title("排着的哪一组")]) -> int:
        """开跑一组。

        这一组排着的意图都起飞，各自并发；托管的监督看到它们，在事务外接上每一件。

        :param group: 排着的组名。
        :returns: 起飞了几件。
        """

        intents = self.queued.pop(group)
        for intent in intents:
            self.flights[intent["id"]] = Flight(group=group, business=intent["business"], params=intent["params"], phase="flying", streams={}, latest=None, log=[], now=None, version=None)
        return len(intents)

    # 撤回的意图回不来，取消的一次飞行不会接着飞，再跑是布置一件新的：看板、检查器与模型读到的工具注解据此先确认。
    @irreversible
    @modifies("queued", "flights")
    def cancel(self, task_id: str) -> None:
        """取消一件。

        排着的撤回，它还没发过请求，不进档案；在飞的写成取消中，监督请它的线停下、等它收完才落地。已经在取消中的不再变。

        :param task_id: 管家发的任务编号。
        :raises UnknownTaskError: 这个编号不在排着的组里，也不在飞行里。
        """

        if task_id in self.flights:
            self.flights[task_id]["phase"] = "cancelling"
            return
        for group, intents in self.queued.items():
            remaining = [intent for intent in intents if intent["id"] != task_id]
            if len(remaining) != len(intents):
                if remaining:
                    self.queued[group] = remaining
                else:
                    del self.queued[group]
                return
        raise UnknownTaskError(f"没有排着或在飞的任务 {task_id}")

    @modifies()
    async def detail(self, task_id: str) -> Detail:
        """取一件的全部：参数、结局、各条输出的全文、日志与最后一版此刻。

        还在飞的交回板上那一项此刻的样子；落了地的从档案读。结果属于这一次调用，不写回状态。

        :param task_id: 管家发的任务编号。
        :returns: 这一件的全部。
        :raises UnknownTaskError: 这一件不在飞行里，档案里也没有它。
        """

        flight = self.flights.get(task_id)
        if flight is not None:
            return Detail(
                id=task_id,
                group=flight["group"],
                business=flight["business"],
                params=flight["params"],
                ending="flying",
                phase=flight["phase"],
                streams=dict(flight["streams"]),
                log=list(flight["log"]),
                now=flight["now"],
                version=flight["version"],
                settings=None,
                error=None,
            )
        found = None if self._records is None else await anyio.to_thread.run_sync(self._records.detail, task_id)
        if found is None:
            raise UnknownTaskError(f"没有在飞或落了地的任务 {task_id}")
        return found

    @modifies()
    async def history(self, group: str | None = None, limit: Annotated[int, Ge(1)] = 50) -> list[Record]:
        """查档案。

        最近的几件，新的在前，不带全文；全文与日志用 detail 取。要翻更多、做统计，直接用数据库客户端查档案表。

        :param group: 只列这一组；不给时列全部。
        :param limit: 最多几件。
        :returns: 档案里的几行。
        """

        if self._records is None:
            return []
        return await anyio.to_thread.run_sync(self._records.history, group, limit)

    @modifies("pinned")
    async def pin(
        self,
        group: Annotated[str, MinLen(1), Title("组")],
        limit: Annotated[int, Ge(1), Le(RECENT), Title("钉几件")] = 5,
        *,
        by: Annotated[str, Caller()] = "匿名",
    ) -> int:
        """把一组最近落地的几件钉到板上。

        从档案里取这一组最近落地的几件，大家都看得见；此后这一组每落地一件，它放到最前、挤掉最旧的一件。再钉一次同一组
        就换成新的条件与署名。钉的随这一生，管家重开以后要再钉。

        :param group: 钉哪一组；还没有落地的组也可以钉，落地一件就出现一件。
        :param limit: 钉几件。
        :returns: 钉上时已经有几件。
        """

        items = [] if self._records is None else await anyio.to_thread.run_sync(self._records.recent, group, limit)
        self.pinned[group] = Pin(by=by, at=datetime.now(UTC), limit=limit, items=items[::-1])
        return len(items)

    @modifies("pinned")
    def unpin(self, group: Annotated[str, OptionsFrom("pinned"), Title("取下哪一组")]) -> None:
        """把钉着的一组取下。

        :param group: 钉着的组名。
        """

        del self.pinned[group]

    @guard(start)
    def _has_queued(self) -> str | None:
        return None if self.queued else "没有排着的组，先布置一组"

    @guard(cancel)
    def _has_tasks(self) -> str | None:
        return None if self.queued or self.flights else "没有排着或在飞的任务"

    @guard(unpin)
    def _has_pins(self) -> str | None:
        return None if self.pinned else "没有钉着的组"

    def _configure(self, **changes: object) -> int:
        """子类 ``configure`` 的正文：只改给了的几项（None 是不改），有一项真的变了版本加一；交回此刻的版本。

        :raises ValueError: 给了没登记在 :attr:`settings` 里的名字：写子类时的错，``configure`` 的签名与登记对不上。
        """

        changed = False
        for name, value in self._registered(changes).items():
            if value is not None and getattr(self, name) != value:
                setattr(self, name, value)
                changed = True
        if changed:
            self.version += 1
        return self.version

    def _registered[V](self, values: Mapping[str, V]) -> Mapping[str, V]:
        if unknown := sorted(set(values) - set(type(self).settings)):
            raise ValueError(f"{type(self).__name__} 的公共配置里没有 {', '.join(unknown)}（登记的是 {', '.join(type(self).settings)}）")
        return values

    def _arrange(self, group: str, business: Business[Any], items: Sequence[BaseModel]) -> list[str]:
        """把一组意图排进 ``group``，交回管家发给它们的编号；业务命令的正文交给它。

        :raises UnknownBusinessError: 业务不在 ``businesses`` 里：子类加了命令却没登记，监督会找不回它。
        """

        if business not in type(self).businesses:
            raise UnknownBusinessError(f"业务 {business.name} 不在 {type(self).__name__}.businesses 里")
        ids = []
        for item in items:
            self._issued += 1
            ids.append(f"task-{self._issued}")
            self.queued.setdefault(group, []).append(Intent(id=ids[-1], business=business.name, params=item.model_dump(mode="json")))
        return ids

    def _report(self, task_id: str, report: Report) -> None:
        """监督把一次飞行吐出的报告交到这里；编号已经不在飞行里的，是线收掉以前接纳的迟到报告，放下。"""

        flight = self.flights.get(task_id)
        if flight is None:
            return
        match report:
            case Output(text, stream):
                flight["streams"][stream] = flight["streams"].get(stream, "") + text
                flight["latest"] = stream
            case Log(line):
                flight["log"].append(line)
            case Now(value):
                flight["now"] = value

    def _uses(self, task_id: str, version: int) -> None:
        """一次飞行在发出的那一刻取了第几版配置。"""

        if task_id in self.flights:
            self.flights[task_id]["version"] = version

    def _landed(self, task_id: str, ending: Ending, error: str | None = None) -> None:
        """一次飞行落地：档案已经写好，这里从飞行里删掉它，``recent`` 添一行；这一组钉着时，它也放到钉着的最前面。"""

        flight = self.flights.pop(task_id, None)
        if flight is None:
            return
        landed = Landed(id=task_id, group=flight["group"], business=flight["business"], ending=ending, excerpt=excerpt(flight["streams"], flight["latest"]), error=error)
        self.recent.append(landed)
        if len(self.recent) > RECENT:
            del self.recent[: len(self.recent) - RECENT]
        # 钉着的是档案的一个视图：落地的这一件管家手里已经有，放到最前、挤掉最旧的，不为已知的事实再查一次库。
        # 档案先写、落地后交：pin 在事务里查档案的那一刻，这一件可能已经在档案里、落地却还排在 pin 后面，
        # 所以先按编号拿掉它再放到最前，同一件不钉两次。
        pin = self.pinned.get(flight["group"])
        if pin is not None:
            pin["items"] = [Landed(**landed), *(item for item in pin["items"] if item["id"] != task_id)][: pin["limit"]]


def excerpt(streams: Mapping[str, str], latest: str | None) -> str:
    """落地摘要：最后长的那条输出的末尾几十个字；一个字都没吐过的是空串。"""

    return "" if latest is None else streams.get(latest, "")[-EXCERPT:]


def summary(state: Mapping[str, Any]) -> Summary:
    """一位管家的摘要：在飞几个、排着几组各几个、最近落地的三件与配置版本。"""

    return Summary(
        flying=len(state["flights"]),
        queued={group: len(intents) for group, intents in state["queued"].items()},
        recent=list(state["recent"][-3:]),
        version=state["version"],
    )
