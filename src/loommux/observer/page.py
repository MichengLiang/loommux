"""醒来那一页：一次等待交回的 ``Wakeup``，以及它在 IPython 与门上显示成的那一页。

一页有两种取法，从同一份画法派生：终端的那一页（``repr``，门上的路由与命令行交回它），图处是占位符；按块的那一页（``blocks``，
MCP 门与 IPython 的显示用它），字与图按先后分块（:ref:`取：各扇门各取所需`）。

见 :ref:`醒来那一页`、:ref:`交付：产出原样，交到读的人眼前那一次有上界`、:ref:`交付：一格整段去留`。
"""

from __future__ import annotations

import logging
import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from functools import partial
from typing import Any, Literal

from loommux.contract import delivery, logs, segments
from loommux.contract.names import input_coordinate, output_coordinate, output_label
from loommux.contract.segments import Picture, Segment
from loommux.observer.conditions import State, alive, moment, overdue, undelivered, unheard

_log = logging.getLogger(__name__)

# 画法里的一项：一行字，或一张图。终端那一页只有行。
type Item = str | Picture

# 醒来的原因。前三个照 Hypermorph 的 WaitReason；到点的那一个它叫 timeout，这里叫 overdue：说的是被等的那件事过了 done_within
# 还没做完、照常在做，不是它被停掉了（:ref:`预估写成对工作的断言`）。called 是有话到了，那里没有（:ref:`有话到了：第三个先回来的条件`）。
type Reason = Literal["reached", "ended", "quiet", "overdue", "called"]

# 服务每隔这么多格巡检一次：学体征的平安报，按格数而不按钟表，20 也是它的默认间隔（:ref:`约定与安灯：活过了等待的监视`）。
PATROL_EVERY = 20

# 估得离谱：实际不到写下的预估的三分之一，又差出这么多秒；差得不多的不改变下一步，不写（:ref:`醒来那一页：一行元信息，下面原样`）。
_OVERESTIMATE = 3
_OVERESTIMATE_BY = 10.0

# 这几种状态没有输出可画，一行说完。没有状态的是历史里有号而没有票的一格：一格里再执行的一格（``run_cell(…, store_history=True)``），
# 它打印的都归外面那一格。
_OUTPUTLESS = {
    "queued": "排队，还没开始执行",
    "aborted": "没有执行，kernel 中止了它",
    None: "在另一格里执行的，它的输出在那一格里",
}

# 一段输出换成提示语时告诉谁：它在哪里（``Out[3]``、``watch test``）、登记它的票号、有多少 token。
type Omitting = Callable[[str, str | None, int], None]


def _log_omitted(where: str, ticket: str | None, tokens: int) -> None:
    logs.event(_log, "page.omitted", ticket=ticket, where=where, tokens=tokens)


@dataclass(frozen=True)
class Wakeup:
    """一次等待醒来时的样子：为什么醒、醒来时看到的状态。

    在 IPython 里显示为醒来的那一页：这一格一段，第一行是它的全部元信息（``Out[3] · 1.2 s``，出错时接着错误，还在跑时接着
    “还在跑”、先回来时是哪个闹钟响了或有话到了，与下一步），下面是它的输出，原样（看得见的字 8,192 token 以内整段，超了换成一段提示语）；最后是环境的话的信封，
    里面是还没在哪一页上画过的。正常的不写：成功不写状态，kernel 空闲不写。交付有上界，产出没有：``output`` 总是原文。``look`` 交回的那一页画的是最近一眼
    （``slot="glance"``），没有环境的话。

    ``cell`` 交回的那一页认得自己等的票（``ticket``）。醒来时槽位已经被后来的格子占了，它画的是从这一生的历史里取回的
    那一格（``entry``），与它还在槽位上时画得一样，连同它自己的环境的话，第一行末尾多说一句之后交进来的是哪一格；取不回时
    如实说。槽位是空的（重启以后新一生就绪时清空），说它随重启丢了；``look`` 的那一页同样认得自己的票。

    ``cell`` 等监视（``watches``：点名的那几个，没点名时是这一格登记的全部）时，这一格之后为每个画一段，照它登记时说的
    ``full_output`` 交付；点名的这一格没有登记它（名字下没有，或是别的格子登记的那一个）时如实说，不画输出。``wait``
    点名监视时只画监视：它们不认登记它的格子，名字下的那一个就画它，名字下没有（还没有登记，或已经退场）时如实说。
    不点名的 ``wait`` 在主壳空着时替读的人挑了监视（``picked``），同样只画它们，再写一行还在跑、这一次没等的。

    耗时：结束了的是 kernel 打下的结束减开始，还在跑的是醒来那一刻（``at``）减开始，所以这一页画的总是醒来时的样子。

    有图时，终端那一页（``repr``）图处是它的 ``text/plain`` 占位符；``blocks()`` 交回按块的那一页，MCP 门照它交出文字块与
    图片块，IPython 里显示时照它依次发出字与图。整格去留：看得见的字超了上界，这一格连字带图换成提示语。
    """

    reason: Reason
    state: State
    slot: Literal["cell", "glance"] = "cell"
    ticket: str | None = None
    entry: Mapping[str, Any] | None = None
    # 被话叫醒的那一刻没读过的话（:ref:`有话到了：第三个先回来的条件`）；state 是更晚的样子，那时别人可能已经把它们读过了。
    calls: tuple[Mapping[str, Any], ...] = ()
    watches: tuple[str, ...] = ()
    # watches 是不点名的 wait 替读的人挑的（:ref:`接着等：不点名的 wait`）：这一页再写一行还在跑、这一次没等的，被排除的不是悄悄丢掉的。
    picked: bool = False
    # 这次等待的两个预估（秒，生效值）：闹钟先响时那一页说是哪一个，“过了预计的 31 s”或“10 s 没有新输出”。
    done_within: float | None = None
    longest_quiet: float | None = None
    # 写的人说了哪几个（"done_within"、"longest_quiet"）：写了的才是预估，没写的是默认的 10 秒（:ref:`预估写成对工作的断言`）。
    written: frozenset[str] = frozenset()
    # 这一次等待开始的那一刻：写下的预估说的是从这时起的工作，在它之前就结束的不拿来对账。
    since: datetime | None = None
    at: datetime | None = None
    # 画页时换成提示语就告诉它，缺省记日志；不是醒来、只是把一页重新画给人看的（redrawn），换成自己的。
    omitting: Omitting = field(default=_log_omitted, compare=False)

    @property
    def output(self) -> str:
        """这一页画的那一格在终端里的原文：最近一格或最近一眼，带着程序写的转义码，图处是占位符。

        槽位已经被后来的格子占了时，是从历史里取回的那一格的（还没写下、或取不回时为空）：状态里的输出属于后来那一格。
        """
        return segments.terminal(self.parts)

    @property
    def parts(self) -> list[Segment]:
        """这一页画的那一格原样的一串分段（:ref:`存：一串分段`）：字带着转义码，图是展示交来的 bundle。取法同 ``output``。"""
        if self.overtaken_by is not None:
            return [] if self.entry is None else list(self.entry["output"] or [])
        return list(self.state.get("output" if self.slot == "cell" else "glance_output") or [])

    @property
    def notices(self) -> list[str]:
        """这一页画出的环境的话，照先后：叫醒他的那几句，与还没在哪一页上画过的；从历史里取回的那一格，先画它自己的。看一眼的那一页上没有。"""
        return [word["text"] for word in self._words]

    @property
    def heard(self) -> int:
        """这一页画到第几句环境的话（最大的那个号）；没有画话、或守护者已经记着读到这里时为 0。

        等待的一方画完一页把它报给守护者，话就算读过。守护者只记一个数，比它小的都算读过：所以一页总把没读过的全画出来
        （:ref:`有话到了：第三个先回来的条件`）。取回的那一格画它自己的，也够：在它之前没人读过的，早已带到它那里。"""

        last = max((word["number"] for word in self._words), default=0)
        return last if last > self.state.get("heard", 0) else 0

    @property
    def _words(self) -> list[Mapping[str, Any]]:
        if self.slot != "cell":
            return []
        own: Sequence[Mapping[str, Any]] = ()
        later = unheard(self.state)
        if self.overtaken_by is not None:
            own = () if self.entry is None else self.entry["notices"] or ()
            # 后来那一格名下的话留给它的那一页；叫醒他的那几句就在里面时，从那几句往后都画：读过只记一个数，不能跳着画。
            later = later if self.calls else []
        # 叫醒他的那几句，只有别人读过了的要从那一刻补上；别的还在状态里，照此刻的样子画：越过上界的已经换成了报告，不连原话一起再画。
        read = [word for word in self.calls if word["number"] <= self.state["heard"]]
        # 同一句只画一次，照状态里的先后，不照号排：“↩ …还有这些话：”的号比它领着的那几句大。
        return list({word["number"]: word for word in (*own, *read, *later)}.values())

    @property
    def endings(self) -> list[str]:
        """这一页画出了结局的监视：点名画的，与以信（📬）送的；守护者已经记着送到了的不算。

        等待的一方画完一页把它们报给守护者（``Kernel.delivered``），本子不再以信把它们送一次：同一格醒来几次（闹钟先响、
        再 ``wait`` 到跑完），信只在第一页上（:ref:`约定与安灯：活过了等待的监视`）。画什么只在这里算，报的一方不另算一遍。
        """

        watches = self.state.get("watches") or {}
        named = [name for name in self._drawn() if undelivered(watches[name])]
        own = self._own()
        return named + ([] if own is None else self._letter_names(own))

    @property
    def turned(self) -> tuple[str, Literal["left", "read"]] | None:
        """这一页画的最近一格的票号，与这一页之后守护者该知道的：它还在跑，人先走了（``left``，它欠着一页）；画了它跑完的样子（``read``，不欠了）。

        守护者已经这样记着时、或这一页没有画最近一格时为 None：没有要说的。画什么只在这里算，说的一方不另算一遍。
        """

        if (own := self._own()) is None:
            return None
        cell = self.state["cell"]
        running = cell["status"] in ("queued", "running")
        if cell.get("owed", running) == running:
            return None
        return own, "left" if running else "read"

    @property
    def overtaken_by(self) -> str | None:
        """醒来时占着槽位的后来那一格的票号；自己那一格还在槽位上，或不知道自己等的是哪张票时为 None。"""
        current = self.state.get("cell")
        if self.slot != "cell" or self.ticket is None or current is None or current["ticket"] == self.ticket:
            return None
        return current["ticket"]

    def __repr__(self) -> str:
        return "\n".join(item for item in self._items(pictures=False) if isinstance(item, str))

    def blocks(self) -> list[str | Picture]:
        """按块的那一页：连续的字合成一个文字块，每张图自成一块；第一行的元信息并进第一个文字块，环境的话的信封并进最后一个，前后是图时它们自成一块。

        不出空的文字块。没有图时只有一块，就是终端那一页。"""

        result: list[str | Picture] = []
        lines: list[str] = []
        for item in self._items(pictures=True):
            if isinstance(item, str):
                lines.append(item)
                continue
            if lines:
                result.append("\n".join(lines))
                lines = []
            result.append(item)
        if lines:
            result.append("\n".join(lines))
        return result

    def _ipython_display_(self) -> None:
        """在 IPython 里照块依次发出字与图：托管它的 kernel 再经 MCP 交出去时，图一路到达读的人眼前。"""

        from IPython.display import display

        for block in self.blocks():
            if isinstance(block, str):
                display({"text/plain": block}, raw=True)
            else:
                display({block.mime: block.data, "text/plain": block.alt}, raw=True)

    def _items(self, *, pictures: bool) -> list[Item]:
        # 每一样留不留，看它会不会让读的人下一步不同。
        if self.slot == "glance":
            parts = self._glance(pictures)
        elif self._watches_only:
            parts = []
        else:
            parts = self._main_shell(pictures)
        if self.slot == "cell":
            parts += [self._watch(name, pictures) for name in self.watches]
        if self.picked and (others := self._not_waited()):
            parts.append(_Part([f"还在跑、这一次没等：{'、'.join(others)}", "要等它们就点名（--watch）"]))
        if self.reason == "ended":
            if not parts:
                parts = [_Part(["kernel 已被回收"])]
            elif not parts[0].recycled:
                parts[0].head.append("kernel 已被回收")
        lines = [line for part in parts for line in part.lines()]
        # 环境的话不随输出省略：输出换成提示语时，越线的那一句往往正属于那一格（loommux 0.4 为同一个原因给 notice 单独一条
        # 通道）。信封放在最后，读的人分得清哪些是这一格打的、哪些是环境说的；它的上界由 kernel 对象守着。
        if self.slot == "cell" and (envelope := self._envelope(pictures)):
            lines += ["<notice>", *envelope, "</notice>"]
        return lines

    @property
    def _watches_only(self) -> bool:
        """``wait`` 点名监视的那一页：只画监视，主壳上那一格与它无关。"""
        return self.slot == "cell" and self.ticket is None and bool(self.watches)

    def _drawn(self) -> list[str]:
        """这一页为哪些监视画了它的那一段：点名的、名字下有的；``cell`` 的那一页上还要是这一格登记的。

        点名了却没画的（名字下没有，或别的格子登记的那一个，那一页只写一行说明）不在里面：它的 ⏰ 与信照旧。画监视、亮灯、
        送信与报送到都照这一处，“画了”只判断一次。"""

        if self.slot != "cell":
            return []
        watches = self.state.get("watches") or {}
        return [
            name
            for name in self.watches
            if (watch := watches.get(name)) is not None and (self.ticket is None or watch["ticket"] == self.ticket)
        ]

    def _own(self) -> str | None:
        """信封里的 📬 与巡检归哪一格：画最近一格的那一页上是它的票号；一眼、取回的那一格、只画监视的那一页上为 None。"""

        if self.slot != "cell" or self.overtaken_by is not None or self._watches_only:
            return None
        cell = self.state.get("cell")
        return None if cell is None else cell["ticket"]

    def _envelope(self, pictures: bool) -> list[Item]:
        """信封里的几样：环境的话，与本子的话（:ref:`约定与安灯：活过了等待的监视`）。

        没读过的话哪一页都画，只画监视的也画：只有这样，醒来的人才看得到叫醒他的那一句（:ref:`有话到了：第三个先回来的条件`）。📬 与巡检属于
        最近一格，只在画它的那一页上；⏰ 是此刻的事实，``wait`` 点名监视的那一页上同样亮，后来那一格的那一页上也会亮，所以取回的那一页上不画。"""

        if self.overtaken_by is not None:
            return [*self.notices]
        own = self._own()
        if own is None:
            return [*self.notices, *self._lamps(None)]
        return [*self.notices, *self._letters(own, pictures), *self._lamps(own), *self._patrol()]

    def _letters(self, own: str, pictures: bool) -> list[Item]:
        """自己结束、结局归这一格的监视，各画一段结束时的样子，第一行标 📬（:meth:`_letter_names`）。"""

        items: list[Item] = []
        for name in self._letter_names(own):
            watch = self.state["watches"][name]
            part = self._section(f"watch {name}", watch, partial(delivery.omitted_watch, name=name), pictures)
            part.head[0] = f"📬 {part.head[0]}"
            items += part.lines()
        return items

    def _letter_names(self, own: str) -> list[str]:
        """这一页以信送的监视：自己结束（被取消的不送）、结局归这一格、还没送到；这一页点名画了的不再送。"""

        drawn = self._drawn()
        return [
            name
            for name, watch in (self.state.get("watches") or {}).items()
            if watch.get("belongs") == own and undelivered(watch) and name not in drawn
        ]

    def _lamps(self, own: str | None) -> list[Item]:
        """过了约定还在跑、不是服务的监视：画它还在跑的那一段，第一行标 ⏰。

        这一页已经画了的、登记它或改约它的那一格（``own``）的那一页上不亮；有人已经请求取消的不亮。"""

        now = self.at or datetime.now(UTC)
        drawn = self._drawn()
        items: list[Item] = []
        for name, watch in (self.state.get("watches") or {}).items():
            if not overdue(watch, now) or name in drawn or (own is not None and own in (watch.get("ticket"), watch.get("reminded_by"))):
                continue
            head = [f"⏰ watch {name}"]
            if (took := self._took(watch)) is not None:
                head.append(took)
            head.append("待处理")
            items += _section(head, _progress(segments.terminal(watch["output"])))
        return items

    def _not_waited(self) -> list[str]:
        """还在跑、不是服务、没人请求取消，而这一次没等的监视。"""

        return [name for name, watch in (self.state.get("watches") or {}).items() if name not in self.watches and alive(watch)]

    def _patrol(self) -> list[Item]:
        """格子号是 :data:`PATROL_EVERY` 的倍数时，一行列出还开着的服务与各跑了多久。"""

        cell = self.state.get("cell")
        number = None if cell is None else cell.get("number")
        if number is None or number % PATROL_EVERY:
            return []
        running = []
        for name, watch in (self.state.get("watches") or {}).items():
            if watch.get("kind") != "service" or watch["status"] != "running":
                continue
            took = self._took(watch)
            running.append(f"watch {name}" if took is None else f"watch {name} 跑了 {took}")
        return [f"· 服务｜{' · '.join(running)}"] if running else []

    def _glance(self, pictures: bool) -> list[_Part]:
        """看一眼那一段：最近一眼；按票号等的这一眼被重启清掉时，说它丢了。"""

        glance = self.state.get("glance")
        if glance is None:
            return [] if self.ticket is None else [_vacated(self.ticket)]
        return [self._section("看一眼", glance, delivery.omitted_glance, pictures, waited=True)]

    def _main_shell(self, pictures: bool) -> list[_Part]:
        """主壳那一段：最近一格；被后来的格子占了时是取回的那一格；还没交过格子时是 kernel 此刻的样子。"""

        if (later := self.overtaken_by) is not None:
            return [self._recalled(later, pictures)]
        cell = self.state.get("cell")
        if cell is None:
            return [self._kernel()] if self.ticket is None else [_vacated(self.ticket)]
        # 标题是回头读它写的 Out[n]（history(n, n) 用同一个号）；还没有格子号时只有票号可写。
        coordinate = output_coordinate(cell["ticket"], cell["number"])
        # 这一次等的是它自己时，预估说的是它；还等着它登记的监视时，预估说的是整件事，对账落在那几个监视上。
        part = self._section(coordinate, cell, partial(delivery.omitted_cell, number=cell["number"]), pictures, waited=not self.watches)
        # 主壳还被它占着，接着交下一格会被拒（:ref:`主壳还被占着：两处都说下一步`）。看它跑没跑完，不看为什么醒来：它登记的监视
        # 先结束时，醒来的原因是 reached。只有 kernel 被回收了（ended）不说：它不会再跑完，wait 也没有可等的。
        if cell["status"] in ("queued", "running") and self.reason != "ended":
            part.head.append("接着等用 wait")
        return [part]

    def _section(self, coordinate: str, item: Mapping[str, Any], omitted: Omitted, pictures: bool, *, waited: bool = False) -> _Part:
        """一格、一眼或一个监视的一段：第一行是它的全部元信息，下面是它的输出。

        ``waited``：这一次等的就是它，写下的预估说的是它，估得离谱时紧跟耗时并排写出来（:meth:`_estimate`）。"""

        status = item["status"]
        if (said := _OUTPUTLESS.get(status)) is not None:
            return _Part([coordinate, said, *(self._alarm() if status == "queued" else [])])
        head = [coordinate]
        if (took := self._took(item)) is not None:
            head.append(took)
            if waited:
                head += self._estimate(item)
        parts: Sequence[Segment] | None = item["output"] if "output" in item else self.parts
        if parts is None:
            return _Part([*head, "输出还没写进历史"])
        output = segments.terminal(parts)
        recycled = False
        match status:
            case "running":
                # 还在跑的没有产出可交：最后几行是进度。
                return _Part([*head, "还在跑", *self._alarm()], _progress(output))
            case "error":
                # 回溯就在输出里（ipykernel 的每种错误都带回溯，监视的由 watches 打出）：整段交付时它的最后一行就是错误，
                # 不写第二遍；换成提示语时回溯看不见，错误才写在这一行。
                if not delivery.deliver(output, full_output=item["full_output"])[1]:
                    head.append(item["error"] or "出错")
            case "cancelled":
                head.append("被取消")
            case "lost":
                head.append(f"丢了：{self._why_lost()}")
                recycled = self.state.get("status") == "stopping"
            case _:
                pass
        delivered = _delivered(
            parts,
            full_output=item["full_output"],
            omitted=omitted,
            pictures=pictures,
            omitting=partial(self.omitting, coordinate, item.get("ticket")),
            unfinished=self._left_running(item),
        )
        return _Part(head, delivered, recycled=recycled)

    def _watch(self, name: str, pictures: bool) -> _Part:
        if name in self._drawn():
            watch = self.state["watches"][name]
            part = self._section(f"watch {name}", watch, partial(delivery.omitted_watch, name=name), pictures, waited=True)
            # 读的人的注意被那句话带走了：告诉他读完回到哪里（:ref:`醒来那一页：一行元信息，下面原样`）。
            if self.reason == "called" and self._watches_only and watch["status"] == "running":
                part.head.append("接着等用 wait")
            return part
        watch = self.state["watches"].get(name)
        if watch is None and self.ticket is None:
            return _Part([f"watch {name}", "没有这个监视：还没有登记，或已经退场"])
        return _Part([f"watch {name}", "这一格没有登记它"])

    def _took(self, item: Mapping[str, Any]) -> str | None:
        """它跑了多久，写成页上的样子；没有开始时刻时为 None。"""

        seconds = self._seconds(item)
        return None if seconds is None else format_duration(seconds)

    def _seconds(self, item: Mapping[str, Any]) -> float | None:
        """它跑了多少秒：结束了的用 kernel 打下的两个时刻，还在跑的用醒来那一刻；没有开始时刻时为 None。"""

        started = moment(item.get("started"))
        end = self.at if item["status"] == "running" else moment(item.get("finished"))
        if started is None or end is None:
            return None
        return max((end - started).total_seconds(), 0.0)

    def _alarm(self) -> list[str]:
        """先回来时为什么，写在还没着落的那一段上（:ref:`醒来那一页：一行元信息，下面原样`）：哪个闹钟响了，或有话到了；等到了、对象结束了时没有这一项。

        秒数是这一次等待的那个闹钟，读的人下一步要调的就是它；“还在跑”与耗时都说不出这一次为什么回来。"""

        if self.reason == "called":
            return ["有话到了"]
        # 写了的才是预估，超过它是“过了预计”；没写的是默认的 10 秒，不是谁的判断（:ref:`预估写成对工作的断言`）。
        if self.reason == "overdue" and self.done_within is not None:
            return [f"过了预计的 {self.done_within:g} s" if "done_within" in self.written else f"等满 {self.done_within:g} s"]
        if self.reason == "quiet" and self.longest_quiet is not None:
            if "longest_quiet" in self.written:
                return [f"安静过了预计的 {self.longest_quiet:g} s"]
            # 只写了 done_within 的人说过这件活要多久，叫他回来的却是他没写的那一个：点出它的名字，下一步要写的就是它。
            # 会话记录里有一格这样连着回来 5 次，5 次改的都是 done_within（:ref:`预估写成对工作的断言`）。
            if "done_within" in self.written:
                return [f"{self.longest_quiet:g} s 没有新输出", "longest_quiet 没写"]
            return [f"{self.longest_quiet:g} s 没有新输出"]
        return []

    def _estimate(self, item: Mapping[str, Any]) -> list[str]:
        """估得离谱时并排写出写下的预计（:ref:`醒来那一页：一行元信息，下面原样`）。

        写了预估、这件事在这一次等待里做成了（``ok``，结束在 ``since`` 之后）、实际不到它的三分之一又差出 10 秒以上时才写。
        估长了平时看不出，一结束就醒，代价只在卡住的时候付；没有一处把写了多少和用了多少放在一起，写的人就一直往大了写。
        差得不多的不写，那不改变下一步。``wait`` 写的是还要多久，耗时却从这件事开始算：比出来只会少报，不会误报。
        这句话的前提是这一次等的时候它还在跑：等待开始前就结束了的（主壳空着时 ``wait`` 当场醒，画的是上一格）、出错结束的
        （5 毫秒的 ``SyntaxError``），写下的预估说的都不是它，比出来全是误报。"""

        if "done_within" not in self.written or self.done_within is None or item["status"] != "ok":
            return []
        finished = moment(item.get("finished"))
        if self.since is None or finished is None or finished < self.since:
            return []
        if self._left_running(item):
            return []
        took = self._seconds(item)
        if took is None or took <= 0 or took * _OVERESTIMATE > self.done_within or self.done_within - took <= _OVERESTIMATE_BY:
            return []
        return [f"预计 {self.done_within:g} s", f"估大了 {math.floor(self.done_within / took)} 倍"]

    def _left_running(self, item: Mapping[str, Any]) -> bool:
        """这一格结束了，它登记或交出去的监视还有在跑的（不是服务）：工作还没做完，那一格的耗时不是这件事的耗时。

        前台到期交出去的作业（shellwork 的 ``%N``）就是这样：格子在预估之前交还，作业接着跑；这时写“估大了”是把没做完的当成做完了。
        只对一格这样看（槽位里的格子有 ``number``）：一个监视结束了就是它那件事做完了，同一格登记的别的监视与它无关。"""

        if "number" not in item or (ticket := item.get("ticket")) is None:
            return False
        return any(watch.get("ticket") == ticket and alive(watch) for watch in (self.state.get("watches") or {}).values())

    def _why_lost(self) -> str:
        # 进程退出时 kernel 的 error 写着退出码；回收时丢的，是回收丢的；别的时候丢，是重启丢的。
        status = self.state.get("status")
        if status in ("dead", "failed") and self.state.get("error"):
            return str(self.state["error"])
        if status == "stopping":
            return "kernel 被回收"
        return "kernel 重启了"

    def _kernel(self) -> _Part:
        """主壳上没有格子时，kernel 此刻的样子：读的人据此知道能不能交格子。"""

        error = self.state.get("error")
        match self.state.get("status"):
            case "starting":
                return _Part(["kernel 还在启动", *self._alarm()])
            case "restarting":
                return _Part(["kernel 还在重启", *self._alarm()])
            case "stopping":
                return _Part(["kernel 正在回收"], recycled=True)
            case "failed":
                return _Part([f"kernel 没能启动：{error}"])
            case "dead":
                return _Part([f"kernel 进程已退出：{error}"])
            case _:
                return _Part(["kernel 空闲，这一生还没交过格子"])

    def _recalled(self, later: str, pictures: bool) -> _Part:
        """被后来的格子占了槽位时，从这一生的历史里取回的那一格：照它还在槽位上时画，第一行末尾说之后交进来的是哪一格。"""

        current = self.state["cell"]
        after = input_coordinate(later, current["number"])
        if self.entry is None:
            # 取不回的有两种：这一生已经结束（重启、回收），或这一格没有执行（被中止）；两种都不在这一生的历史里。
            return _Part([str(self.ticket), f"已被 {after} 覆盖，不在这一生的历史里，取不回"])
        number = self.entry["number"]
        part = self._section(output_label(number), self.entry, partial(delivery.omitted_cell, number=number), pictures)
        part.head.append(f"之后 {after} 已交进来")
        return part


def redrawn(state: State, at: datetime) -> tuple[list[str | Picture], bool]:
    """``state`` 的最近一格等到它结束时读到的那一页：按块的那一页，与它的输出有没有换成提示语。还在跑的照此刻的样子画。

    人翻历史时看的是它（:ref:`每一格的状态与时刻：覆盖之前留下`）：把那一格的输入摆成一次醒来，交给同一个 :class:`Wakeup` 画。
    监视各自怎样了是那一刻的事，不属于这一格，不画。归这一格的话都画，Agent 先前那几页上读过的也在；还在信箱里的不归它，不画。
    """

    omitted: list[str] = []
    own = {**state, "watches": {}, "notices": state.get("notices") or [], "mailbox": [], "heard": 0}
    page = Wakeup("reached", own, at=at, omitting=lambda where, _ticket, _tokens: omitted.append(where))
    return page.blocks(), bool(omitted)


# 超了上界时的提示语：看得见的字与有几张图。
type Omitted = Callable[..., str]


@dataclass
class _Part:
    """一格、一眼、一个监视或 kernel 此刻的样子在这一页上的一段：第一行的元信息，下面的输出。

    元信息画完之前是一列，加一项就往列表里加，不回头去拼好的字里找（:ref:`醒来那一页：一行元信息，下面原样`）：第一行里有
    使用者起的名字（监视名），认字会认错。
    """

    head: list[str]
    body: Sequence[Item] = ()
    # 第一行已经说了回收（丢了的原因、kernel 正在回收）：醒来的原因是 ended 时不说第二遍。
    recycled: bool = False

    def lines(self) -> list[Item]:
        return _section(self.head, self.body)


def _vacated(ticket: str) -> _Part:
    """按票号等的那一格或那一眼不在、槽位是空的：只有重启会清空槽位（新一生就绪时），它随上一生丢了。"""

    return _Part([ticket, "丢了：kernel 重启了"])


def format_duration(seconds: float) -> str:
    """耗时的写法，同 loommux 0.4：不到一秒写整数毫秒，一秒以上写一位小数的秒，不换算成分钟，好与闹钟的秒数直接比。"""

    milliseconds = round(seconds * 1000)
    return f"{milliseconds} ms" if milliseconds < 1000 else f"{seconds:.1f} s"


def _section(head: list[str], body: Sequence[Item]) -> list[Item]:
    """元信息以 `` · `` 连成一行；下面有输出时以冒号结束，紧接着输出。"""

    line = " · ".join(head)
    return [f"{line}:", *body] if body else [line]


def _delivered(
    parts: Sequence[Segment], *, full_output: bool, omitted: Omitted, pictures: bool, omitting: Callable[[int], None], unfinished: bool
) -> list[Item]:
    """一段结束了的输出画在那一页上的几项：整段时原样；超了上界时整段换成提示语，图也在其中（:ref:`交付：一格整段去留`）。

    上界数终端那一页看得见的字（占位符也算）。终端那一页从派生的整串剥一次；按块时每个文字块各自剥，图原样。
    换成提示语的那一刻告诉 ``omitting``，缺省写 ``page.omitted``：省略是画页时才判的，各扇门各画一次，同一页可能记几次，复盘按票号去重。

    ``unfinished``：这一格结束了，它交出去的还在跑。它打出来的还不是全部产出，是进度：提示语之后照还在跑的那样附上最后几行。前台到期
    交还的作业，作业号与“待处理”那一句就在这几行里。
    """

    text, whole = delivery.deliver(segments.terminal(parts), full_output=full_output)
    if not whole:
        omitting(delivery.tokens(text))
        tail = ["它交出去的还在跑，最后几行是进度：", *_last_lines(text)] if unfinished else []
        return [*omitted(text, pictures=segments.pictures(parts)).splitlines(), *tail]
    if not pictures:
        return list(text.splitlines())
    items: list[Item] = []
    for block in segments.blocks(parts):
        items += delivery.visible(block).splitlines() if isinstance(block, str) else [block]
    return items


def _progress(raw: str) -> list[str]:
    """还在跑的东西没有产出可交：最后 5 行，每行至多 200 字，那是进度。"""

    return _last_lines(delivery.visible(raw))


def _last_lines(text: str) -> list[str]:
    return [line[:200] for line in text.splitlines()[-5:]]
