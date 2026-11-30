"""观察者自己的等：观察一个对象，给自己定唤醒条件与两个闹钟，醒来时看到发生了什么。

守护者里没有"等"（``docs/explanation/design.rst`` 的"等待属于观察者"）。等本身是 Hypermorph 的 ``wait``：任何对象句柄，本地与远程
一样，醒来的规矩只在 SDK 写一处。这里给它两个闹钟各 10 秒的默认值，把醒来的结果画成给 Agent 读的那一页，再加上 kernel
自己的几个唤醒条件，以及静默看的那几部分（``on``）。
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from functools import partial
from typing import Any, Literal, cast

import anyio
import hypermorph
from hypermorph import CommandUnavailableError, ObjectHandle, WaitReason

from kernel_wait import delivery, header

type State = Mapping[str, Any]

# 两个闹钟都没人说时的长度：直接调用 cell 最多这么久就带着原因回来，格子在 kernel 里照常跑。
DEFAULT_SECONDS = 10.0


# 醒来那一页的准确样子在 docs/reference/spec.rst 的“醒来那一页”；交付的道理在 docs/explanation/design.rst 的“交付”。
@dataclass(frozen=True)
class Wakeup:
    """一次等待醒来时的样子：为什么醒、醒来时看到的状态。

    在 IPython 里显示为醒来的那一页：这一格一段，第一行是它的全部元信息（``In [3] · 1.2 s``，出错时接着错误，还在跑时接着
    “还在跑”），下面是它的输出，原样（看得见的字 8,192 token 以内整段，超了换成一段提示语）；最后是环境的话的信封。正常的
    不写：成功不写状态，kernel 空闲不写。交付有上界，产出没有：``output`` 总是原文。``look`` 交回的那一页画的是最近一眼
    （``slot="glance"``）；环境的话属于格子，不在这一页上。

    ``cell`` 交回的那一页认得自己等的票（``ticket``）。醒来时槽位已经被后来的格子占了，它画的是从这一生的历史里取回的
    那一格（``entry``），照交它时说的 ``full_output`` 交付，取不回时如实说；这时状态里的环境的话属于后来的那一格，不在
    这一页上。

    ``cell`` 点名了监视（``watches``）时，这一格之后为每个点名的监视画一段，照它登记时说的 ``full_output`` 交付；
    这一格没有登记它（名字下没有，或是别的格子登记的那一个）时如实说，不画输出。``wait`` 点名监视时只画监视：它们不认
    登记它的格子，名字下的那一个就画它，还没有登记时如实说。

    耗时：结束了的是 kernel 打下的结束减开始，还在跑的是醒来那一刻（``at``）减开始，所以这一页画的总是醒来时的样子。
    """

    reason: WaitReason
    state: State
    slot: Literal["cell", "glance"] = "cell"
    ticket: str | None = None
    # 取回的那一格已经不在槽位上，槽位上的 full_output 是后来那一格的；交它的人说过的，只有 cell() 自己记得。
    full_output: bool = False
    entry: Mapping[str, Any] | None = None
    watches: tuple[str, ...] = ()
    # 这次等待的静默闹钟：静默醒来时那一页说“多久没有新输出”。
    silence: float | None = None
    at: datetime | None = None

    @property
    def output(self) -> str:
        """这一页画的那一格的输出，原样，带着程序写的转义码：最近一格或最近一眼。

        槽位已经被后来的格子占了时，是从历史里取回的那一格的（还没写下、或取不回时为空）：状态里的输出属于后来那一格。
        """
        if self.overtaken_by is not None:
            return "" if self.entry is None else self.entry["output"] or ""
        return self.state.get("output" if self.slot == "cell" else "glance_output", "")

    @property
    def notices(self) -> list[str]:
        """环境在最近一格说的话。"""
        return list(self.state.get("notices") or ())

    @property
    def overtaken_by(self) -> str | None:
        """醒来时占着槽位的后来那一格的票号；自己那一格还在槽位上，或不知道自己等的是哪张票时为 None。"""
        current = self.state.get("cell")
        if self.slot != "cell" or self.ticket is None or current is None or current["ticket"] == self.ticket:
            return None
        return current["ticket"]

    def __repr__(self) -> str:
        # 页面的样子在 docs/reference/spec.rst 的“醒来那一页”；每一样留不留，看它会不会让读的人下一步不同。
        watches_only = self.slot == "cell" and self.ticket is None and bool(self.watches)
        if self.slot == "glance":
            glance = self.state.get("glance")
            lines = [] if glance is None else self._section("看一眼", glance, delivery.omitted_glance)
        elif watches_only:
            lines = []
        else:
            lines = self._main_shell()
        if self.slot == "cell":
            for name in self.watches:
                lines += self._watch(name)
        if self.reason == "ended":
            lines = _appended(lines, "kernel 已被回收")
        # 环境的话不随输出省略：输出换成提示语时，越线的那一句往往正属于那一格（loommux 为同一个原因给 notice 单独一条
        # 通道）。信封放在最后，读的人分得清哪些是这一格打的、哪些是环境说的；它的上界由 kernel 对象守着。
        if self.slot == "cell" and not watches_only and self.overtaken_by is None and self.notices:
            lines += ["<notice>", *self.notices, "</notice>"]
        return "\n".join(lines)

    def _main_shell(self) -> list[str]:
        """主壳那一段：最近一格；被后来的格子占了时是取回的那一格；还没交过格子时是 kernel 此刻的样子。"""

        if (later := self.overtaken_by) is not None:
            return self._recalled(later)
        cell = self.state.get("cell")
        if cell is None:
            return [self._kernel()]
        # 坐标是回头读它用的号（Outputs[n]、history(n, n)）；还没有格子号时只有票号可写。
        coordinate = cell["ticket"] if cell["number"] is None else f"In [{cell['number']}]"
        return self._section(coordinate, cell, partial(delivery.omitted_cell, number=cell["number"]))

    def _section(self, coordinate: str, item: Mapping[str, Any], omitted: Callable[[str], str]) -> list[str]:
        """一格、一眼或一个监视的一段：第一行是它的全部元信息，下面是它的输出。"""

        status = item["status"]
        if status == "queued":
            return [f"{coordinate} · 排队，还没开始执行"]
        if status == "aborted":
            return [f"{coordinate} · 没有执行，kernel 中止了它"]
        head = [coordinate]
        if (took := self._took(item)) is not None:
            head.append(took)
        output = item["output"] if "output" in item else self.output
        match status:
            case "running":
                head.append(self._running())
                # 还在跑的没有产出可交：最后几行是进度。
                return _section(head, _progress(output))
            case "error":
                # 回溯就在输出里（ipykernel 的每种错误都带回溯，监视的由 watches 打出）：整段交付时它的最后一行就是错误，
                # 不写第二遍；换成提示语时回溯看不见，错误才写在这一行。
                if not delivery.deliver(output, full_output=item["full_output"])[1]:
                    head.append(item["error"] or "出错")
            case "cancelled":
                head.append("被取消")
            case "lost":
                head.append(f"丢了：{self._why_lost()}")
            case _:
                pass
        return _section(head, _delivered(output, full_output=item["full_output"], omitted=omitted))

    def _watch(self, name: str) -> list[str]:
        watch = self.state["watches"].get(name)
        if watch is None and self.ticket is None:
            return [f"watch {name} · 还没有登记"]
        if watch is None or (self.ticket is not None and watch["ticket"] != self.ticket):
            return [f"watch {name} · 这一格没有登记它"]
        return self._section(f"watch {name}", watch, partial(delivery.omitted_watch, name=name))

    def _took(self, item: Mapping[str, Any]) -> str | None:
        """它跑了多久：结束了的用 kernel 打下的两个时刻，还在跑的用醒来那一刻；没有开始时刻时为 None。"""

        started = _moment(item.get("started"))
        end = self.at if item["status"] == "running" else _moment(item.get("finished"))
        if started is None or end is None:
            return None
        return format_duration(max((end - started).total_seconds(), 0.0))

    def _running(self) -> str:
        if self.reason == "quiet" and self.silence is not None:
            return f"还在跑，{self.silence:g} s 没有新输出"
        return "还在跑"

    def _why_lost(self) -> str:
        # 进程退出时 kernel 的 error 写着退出码；回收时丢的，是回收丢的；别的时候丢，是重启丢的。
        status = self.state.get("status")
        if status in ("dead", "failed") and self.state.get("error"):
            return str(self.state["error"])
        if status == "stopping":
            return "kernel 被回收"
        return "kernel 重启了"

    def _kernel(self) -> str:
        """主壳上没有格子时，kernel 此刻的样子：读的人据此知道能不能交格子。"""

        error = self.state.get("error")
        match self.state.get("status"):
            case "starting":
                return "kernel 还在启动"
            case "restarting":
                return "kernel 还在重启"
            case "stopping":
                return "kernel 正在回收"
            case "failed":
                return f"kernel 没能启动：{error}"
            case "dead":
                return f"kernel 进程已退出：{error}"
            case _:
                return "kernel 空闲，这一生还没交过格子"

    def _recalled(self, later: str) -> list[str]:
        """被后来的格子占了槽位时，从这一生的历史里取回的那一格；历史库不按格记时间，这一段不写耗时。"""

        current = self.state["cell"]
        after = later if current["number"] is None else f"In [{current['number']}]"
        if self.entry is None:
            # 取不回的有两种：这一生已经结束（重启、回收），或这一格没有执行（被中止）；两种都不在这一生的历史里。
            return [f"{self.ticket} · 已被 {after} 覆盖，不在这一生的历史里，取不回"]
        number = self.entry["number"]
        if self.entry["output"] is None:
            return [f"In [{number}]（取自历史，输出还没写下；之后 {after} 已交进来）"]
        omitted = partial(delivery.omitted_cell, number=number)
        body = _delivered(self.entry["output"], full_output=self.full_output, omitted=omitted)
        return _section([f"In [{number}]（取自历史；之后 {after} 已交进来）"], body)


def format_duration(seconds: float) -> str:
    """耗时的写法，同 loommux：不到一秒写整数毫秒，一秒以上写一位小数的秒，不换算成分钟，好与闹钟的秒数直接比。"""

    milliseconds = round(seconds * 1000)
    return f"{milliseconds} ms" if milliseconds < 1000 else f"{seconds:.1f} s"


def _moment(value: object) -> datetime | None:
    # 本地句柄交来 datetime；隔着 HTTP 的快照里时刻是 ISO 8601 的文字。
    if isinstance(value, datetime):
        return value
    return datetime.fromisoformat(value) if isinstance(value, str) else None


def _section(head: list[str], body: list[str]) -> list[str]:
    """元信息以 `` · `` 连成一行；下面有输出时以冒号结束，紧接着输出。"""

    line = " · ".join(head)
    return [f"{line}:", *body] if body else [line]


def _appended(lines: list[str], item: str) -> list[str]:
    """在这一页第一行的元信息末尾加一项（冒号仍在最后）；这一页还是空的时，它就是这一页。"""

    if not lines:
        return [item]
    first = lines[0]
    # 第一行已经说了回收（丢了的原因、kernel 正在回收），不说第二遍。
    if "回收" in first:
        return lines
    if first.endswith(":"):
        return [f"{first[:-1]} · {item}:", *lines[1:]]
    return [f"{first} · {item}", *lines[1:]]


def _delivered(raw: str, *, full_output: bool, omitted: Callable[[str], str]) -> list[str]:
    """一段结束了的输出画在那一页上的几行：整段时原样；超了上界时是提示语。"""

    text, whole = delivery.deliver(raw, full_output=full_output)
    return text.splitlines() if whole else omitted(text).splitlines()


def _progress(raw: str) -> list[str]:
    """还在跑的东西没有产出可交：最后 5 行，每行至多 200 字，那是进度。"""

    return [line[:200] for line in delivery.visible(raw).splitlines()[-5:]]


# timeout 不是取消，是观察者的闹钟：到点是一种醒来，要交回原因与最后看到的状态；外面套一层 fail_after 交不回这两样，
# 所以它是参数（与 Hypermorph 的 wait 同一个理由；ruff 的 ASYNC109 在 pyproject 里对本文件豁免）。
async def wait(
    handle: ObjectHandle[Any],
    until: Callable[[State], bool] | None = None,
    *,
    watches: Sequence[str] = (),
    timeout: float = 10,
    silence: float = 10,
    on: Callable[[State], object] | None = None,
) -> Wakeup:
    """接着等这个 kernel：默认等主壳此刻的这一格结束，点名监视就等监视；给了唤醒条件就等它成立。

    不给 ``until`` 时等的是一个 kernel：

    - 不点名监视：主壳此刻的这一格。kernel 还在启动或重启时，先等它启动好（空闲，或没能启动、死掉）：申请以后接着等，
      醒来就能交格子。启动好以后，主壳上没有在跑的格子（已经结束，或这一生还没交过）时立即醒；否则等它结束，槽位被
      后来的格子占了也算结束。不用票号来指：kernel 一次只执行一格，忙时拒收，主壳此刻在跑的只有一格。静默看这一格与
      kernel 的状态。
    - 点名监视（``watches``）：点名的任何一个登记了、不在运行就醒（bash 的 ``wait -n``）；某个名字下还没有监视、主壳上
      又没有在跑的格子时也醒，没有可等的。静默看点名的那几个。

    醒来那一页画槽位上此刻的那一格，照它交的时候说的 ``full_output`` 交付：要不要一次读完是交格子时说的，等待只是迟
    一点去取，所以这里没有这个说法。

    给了 ``until`` 时，``handle`` 可以是任何 Hypermorph 对象，规矩是 Hypermorph 的 ``wait``，醒来以先到者为准：

    - reached：until(state) 为真。第一帧（此刻的状态）先查一次，所以已经发生的事立即返回。
    - ended：对象结束了，state 是它的最终状态。
    - quiet：连续 silence 秒里，看的那一部分（on）没有变；省略 on 时是没有新版本。第一帧不算变化，静默从开始等与
      最近一次变化中较晚的一刻算起。
    - timeout：从开始等算起过了 timeout 秒。两个闹钟同时到，报告 quiet：它能分清卡住与慢，到点分不清。

    上面四种醒法对不给 ``until`` 的等同样成立（kernel 被回收是 ended）。

    on 是状态的投影（与 until 收到同一个只读视图），结果与上一次 != 才算变化；它只管什么算动静，until 照旧读整个状态。
    kernel 对象里同住着前台一格、后台的监视与环境的话，等其中一件就交它那一部分（cell_part、watch_part），别的东西
    说话不重拨静默闹钟。

    取消这次等待只结束观察，被观察的东西照常运行。

    :raises ValueError: timeout 或 silence 不是正数；或 until 与 watches 都给了：醒的条件只在一处说。
    """

    # 设计：docs/explanation/design.rst 的“命令行：每一样公共能力一条命令”（wait 默认等主壳，点名就等监视，不带票号）。
    named = tuple(watches)
    if until is not None and named:
        raise ValueError("until 与 watches 都说了醒的条件：只在一处说")
    if until is None:
        until = _watches_settled(named) if named else _main_shell_settled()
        if on is None:
            on = _watch_parts(named) if named else _main_shell_part
    woke = await hypermorph.wait(handle, until, timeout=timeout, silence=silence, on=on)
    return Wakeup(woke.reason, woke.snapshot.to_dict(), watches=named, silence=silence, at=datetime.now(UTC))


def _running(cell: Mapping[str, Any] | None) -> bool:
    return cell is not None and cell["status"] in ("queued", "running")


_STARTING = ("starting", "restarting")


def _main_shell_part(state: State) -> object:
    # kernel 启动好也是主壳的动静：等它启动的人，静默闹钟不该在启动的那几秒里先响。
    return (state["status"], cell_part(state))


def _main_shell_settled() -> Callable[[State], bool]:
    """主壳此刻的这一格结束了：kernel 启动好以后，第一次看到的那一格的票号记下，之后照 ``cell_finished``；那时没有在跑的
    格子就立即成立。还在启动或重启时不成立。"""

    # Hypermorph 的 wait 先在第一帧上查一次唤醒条件；kernel 还在启动时不记，等第一次看到它启动好的那一帧。
    first: list[str | None] = []

    def settled(state: State) -> bool:
        if state["status"] in _STARTING:
            return False
        if not first:
            current = state["cell"]
            first.append(current["ticket"] if _running(current) else None)
        ticket = first[0]
        return ticket is None or cell_finished(ticket)(state)

    return settled


def _watches_settled(named: tuple[str, ...]) -> Callable[[State], bool]:
    """点名的监视里任何一个登记了、不在运行；或某个名字下还没有监视，而主壳上没有在跑的格子，没有可等的。"""

    def settled(state: State) -> bool:
        busy = _running(state["cell"])
        for name in named:
            watch = state["watches"].get(name)
            if watch is None and not busy:
                return True
            if watch is not None and watch["status"] != "running":
                return True
        return False

    return settled


def _watch_parts(named: tuple[str, ...]) -> Callable[[State], object]:
    def parts(state: State) -> object:
        return tuple(watch_part(name)(state) for name in named)

    return parts


async def cell(
    handle: ObjectHandle[Any],
    source: str,
    *,
    full_output: bool = False,
    watches: Sequence[str] = (),
    timeout: float | None = None,
    silence: float | None = None,
) -> Wakeup:
    """交一格，再等这一格结束，或等它登记的监视；kernel 不能交格子时，守卫的 CommandUnavailableError 原样抛出。

    ``full_output`` 是这一格的约定，随 ``submit`` 记在槽位上：醒来的那一页整段交付它的输出，不受上界。

    ``watches`` 点名这一格登记的监视。不点名时，这一格结束就醒；点名时，三种情形醒：这一格以 error、aborted 或 lost
    结束（监视也许根本没登记上）；点名的、这一格登记的监视里任何一个不在运行了（bash 的 ``wait -n``）；这一格结束了，
    而某个点名的监视它没有登记，没有可等的。名字下早先别的格子登记的那个不算。静默只看这一格（``cell_part``）与点名的
    监视（``watch_part``），别的监视、环境说话都不算动静。

    这几样也可以写在 ``source`` 第一行的格子头里（``%%kernel_wait --full-output --wait 900 --silence 120 --watch
    test``）。``timeout``、``silence`` 省略时取格子头的 ``--wait``、``--silence``，格子头也没说时各 10 秒。
    格子头的 ``--kernel`` 由 kernel 对象核对：``handle`` 已经指了名，写的是另一台时 ``submit`` 拒收。

    观察会跳版本：这一格结束、紧接着有人交了下一格时，醒来看到的槽位可能已经是别人的格子。这时凭票号从这一生的历史里
    取回自己那一格，醒来的那一页画它。

    :raises ValueError: 格子头的语法不对；或同一个说法参数与格子头都说了（``timeout`` 与 ``--wait``、``silence`` 与
        ``--silence``、``watches`` 与 ``--watch``）：一件事两个来源，不知道该信哪一个；或格子头的 ``--kernel`` 指的是
        另一台。这时什么都不交。
    """

    # 设计：docs/explanation/design.rst 的“格子头：提交与等待写在一起”（醒的规则，即 cell_settled）与“这一生的历史”（取回）。
    said = header.read(source)
    timeout = _one_of("timeout", timeout, "--wait", said.wait)
    silence = _one_of("silence", silence, "--silence", said.silence)
    if watches and said.watches:
        raise ValueError("watches 与格子头的 --watch 都说了等哪些监视：只在一处说")
    named = tuple(watches) or said.watches
    full_output = full_output or said.full_output
    deadline = anyio.current_time() + timeout
    ticket = str(await handle.submit(source, full_output=full_output))

    def part(state: State) -> object:
        return (cell_part(state), *(watch_part(name)(state) for name in named))

    woke = replace(
        await wait(handle, cell_settled(ticket, named), timeout=timeout, silence=silence, on=part),
        ticket=ticket,
        full_output=full_output,
        watches=named,
    )
    if woke.reason != "reached" or woke.overtaken_by is None:
        return woke
    return replace(woke, entry=await _recall(handle, ticket, deadline))


async def _recall(handle: ObjectHandle[Any], ticket: str, deadline: float) -> Mapping[str, Any] | None:
    """凭票号从这一生的历史里取回一格；它不在这一生的历史里（这一生已经结束，或它被中止、没有执行）时为 None。

    取回的那一刻，这一格不一定已经写下：kernel 里的记录线程与守护者的读者各自收到收尾消息，两边没有先后。槽位已经被
    后来的格子占了，记录线程随后就会写下，所以在剩下的时限里短轮询；时限用完仍没写下，就交回还没有输出的那一格。
    """

    while True:
        try:
            entries = cast("list[Mapping[str, Any]]", await handle.history(ticket=ticket))
        except CommandUnavailableError:
            return None
        if not entries:
            return None
        (entry,) = entries
        if entry["output"] is not None or anyio.current_time() >= deadline:
            return entry
        # 等的是 kernel 里另一个线程写下的文件，没有可以观察的版本。
        await anyio.sleep(0.05)


async def look(
    handle: ObjectHandle[Any],
    source: str,
    *,
    full_output: bool = False,
    timeout: float | None = None,
    silence: float | None = None,
) -> Wakeup:
    """看一眼，再等这一眼看完；静默只看这一眼（glance_part），醒来的那一页画的是它。

    一眼走 kernel 的子壳，不进历史，前台正忙着照样能看。不能看时，守卫的 CommandUnavailableError 原样抛出。
    ``full_output``、闹钟与格子头同 ``cell``。

    :raises ValueError: 格子头的语法不对、写了 ``--watch``、``--kernel`` 指的是另一台，或同一个说法参数与格子头都说了。
        这时什么都不交。
    """

    # 设计：docs/explanation/design.rst 的“看一眼：不走格子的一扇门”。
    said = header.read(source, "look")
    timeout = _one_of("timeout", timeout, "--wait", said.wait)
    silence = _one_of("silence", silence, "--silence", said.silence)
    ticket = str(await handle.look(source, full_output=full_output))
    woke = await wait(handle, glance_finished(ticket), timeout=timeout, silence=silence, on=glance_part)
    return replace(woke, slot="glance")


def _one_of(parameter: str, given: float | None, option: str, said: float | None) -> float:
    """一个闹钟的长度：参数与格子头只能有一处说；都没说时 10 秒。"""

    if given is not None and said is not None:
        raise ValueError(f"{parameter} 与格子头的 {option} 都说了：只在一处说")
    if given is not None:
        return given
    return DEFAULT_SECONDS if said is None else said


def is_idle(state: State) -> bool:
    """kernel 空闲。"""
    return state["status"] == "idle"


def cell_finished(ticket: str) -> Callable[[State], bool]:
    """这一格结束了，或者槽位已经被后来的格子占用：kernel 一次只执行一格，后来的格子交得进来，这一格必然已经结束。"""

    def finished(state: State) -> bool:
        current = state["cell"]
        return current is None or current["ticket"] != ticket or current["status"] not in ("queued", "running")

    return finished


def cell_settled(ticket: str, watches: Sequence[str] = ()) -> Callable[[State], bool]:
    """``cell`` 等的那件事有了着落：照 ``docs/explanation/design.rst`` 的“格子头：提交与等待写在一起”。

    - 这一格以 error、aborted、lost 结束：醒。监视也许根本没登记上。
    - 这一格登记的、点名的监视里任何一个不在运行：醒（bash 的 ``wait -n``）。
    - 这一格结束了（或槽位已经被后来的格子占了），而没有点名监视，或点名的某个监视它没有登记：醒，没有可等的。

    名字下旧的那个监视不算：它是别的格子登记的，早已结束，认它就会一提交就醒；所以认登记它的那一格（``ticket``）。
    登记的旁路消息在这一格收尾之前到，所以这一格结束时，它登记的监视已经在状态里。
    """

    named = tuple(watches)

    def settled(state: State) -> bool:
        current = state["cell"]
        if current is not None and current["ticket"] == ticket and current["status"] in ("error", "aborted", "lost"):
            return True
        mine = [state["watches"].get(name) for name in named]
        if any(watch is not None and watch["ticket"] == ticket and watch["status"] != "running" for watch in mine):
            return True
        # 槽位被后来的格子占了：kernel 一次只执行一格，这一格必然已经结束。
        if not cell_finished(ticket)(state):
            return False
        return not named or any(watch is None or watch["ticket"] != ticket for watch in mine)

    return settled


def glance_finished(ticket: str) -> Callable[[State], bool]:
    """这一眼看完了，或者槽位已经被后来的一眼占用：上一眼没看完时下一眼交不进来。"""

    def finished(state: State) -> bool:
        current = state["glance"]
        return current is None or current["ticket"] != ticket or current["status"] not in ("queued", "running")

    return finished


def watch_finished(name: str) -> Callable[[State], bool]:
    """这个名字的监视已经登记过，而且不在运行。"""

    def finished(state: State) -> bool:
        watch = state["watches"].get(name)
        return watch is not None and watch["status"] != "running"

    return finished


def cell_part(state: State) -> object:
    """最近一格：槽位（票号、状态、错误）与它的输出。环境的话不算：体征说内存越线，不说明这一格在往前走。"""

    return state["cell"], state["output"]


def watch_part(name: str) -> Callable[[State], object]:
    """这个名字的监视（状态、输出、错误）；还没登记时为 None。"""

    def part(state: State) -> object:
        return state["watches"].get(name)

    return part


def glance_part(state: State) -> object:
    """最近一眼：槽位（票号、状态、错误）与它的输出。"""

    return state["glance"], state["glance_output"]
