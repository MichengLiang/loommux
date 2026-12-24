"""唤醒条件与静默看的那几部分：kernel 对象状态上的纯函数。

见 :ref:`格子头：提交与等待写在一起`。
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from datetime import UTC, datetime
from typing import Any

from loommux.contract import segments

type State = Mapping[str, Any]


def as_text(output: Iterable[segments.Segment]) -> str:
    """状态上的一串输出在终端里的原文：字原样（带转义码），图换成它的 ``text/plain`` 占位符；与 ``Wakeup.output`` 同一条规则。

    唤醒条件里读 kernel 对象状态上的输出（``output``、``glance_output``、监视的 ``output``）用它：它们是一串分段，不是字符串，
    直接写 ``"done" in state["output"]`` 永远不成立（:ref:`取：各扇门各取所需`）。

    >>> as_text(["epoch 1\\n", {"data": {"image/png": "iVBOR", "text/plain": "<Figure>"}}, "done\\n"])
    'epoch 1\\n<Figure>\\ndone\\n'
    """

    return segments.terminal(output)


def _running(cell: Mapping[str, Any] | None) -> bool:
    return cell is not None and cell["status"] in ("queued", "running")


_STARTING = ("starting", "restarting")


def main_shell_part(state: State) -> object:
    # kernel 启动好也是主壳的动静：等它启动的人，静默闹钟不该在启动的那几秒里先响。
    return (state["status"], cell_part(state))


def main_shell_settled() -> Callable[[State], bool]:
    """主壳此刻的这一格结束了：kernel 启动好以后，第一次看到的那一格的票号记下，之后照 ``cell_finished``；那时没有在跑的格子就立即成立。

    还在启动或重启时不成立。"""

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


def moment(value: object) -> datetime | None:
    """状态里的一个时刻：本地句柄交来 datetime；隔着 HTTP 的快照里时刻是 ISO 8601 的文字。"""
    if isinstance(value, datetime):
        return value
    return datetime.fromisoformat(value) if isinstance(value, str) else None


def alive(watch: Mapping[str, Any]) -> bool:
    """还在跑、会自己结束、没人请求取消的监视：服务不会自己结束，请求过取消的已经有人处理了。"""
    return watch["status"] == "running" and watch.get("kind", "plain") != "service" and not watch.get("cancelling")


def overdue(watch: Mapping[str, Any], now: datetime) -> bool:
    """过了约定还在跑、不是服务、没人请求取消：页上亮 ⏰ 的那种（:ref:`约定与安灯：活过了等待的监视`）。

    普通监视的约定时刻是登记它的那一格结束的时刻，带约定的是约好的那一刻；还没有约定时刻的（登记它的那一格还在跑）不算。"""

    remind = moment(watch.get("remind"))
    return alive(watch) and remind is not None and remind <= now


def undelivered(watch: Mapping[str, Any]) -> bool:
    """自己结束了、结局还没画在哪一页上：以 📬 送的、不点名的 ``wait`` 要说的都是它。被取消的不算，那是读的人自己做的。"""

    return watch["status"] in ("ok", "error") and not watch.get("delivered")


def unheard(state: State) -> list[Mapping[str, Any]]:
    """kernel 上还没有画在哪一页上的话，照先后：归最近一格的，与还在信箱里的（:ref:`有话到了：第三个先回来的条件`）。

    等的可以是任何 Hypermorph 对象，别家的状态里也有叫 ``notices`` 的字段，形状各不相同：有 ``heard`` 的才是 kernel。"""

    if (heard := state.get("heard")) is None:
        return []
    return [word for words in (state["notices"], state["mailbox"]) for word in words if word["number"] > heard]


def calling(state: State) -> bool:
    """有没读过的、叫醒人的话：等着这台 kernel 的人该先回来了。

    还在启动、重启时不叫：这时回来，格子也交不进去，只能再等一次；话在等到它的那一页上。"""

    return state.get("status") not in _STARTING and any(word["wakes"] for word in unheard(state))


def left_waiting(state: State, now: datetime) -> tuple[str, ...]:
    """主壳空着时，不点名的 ``wait`` 等的监视，照状态里的先后（:ref:`接着等：不点名的 wait`）。

    上一页上还没有着落的那几样：最近一格登记或交出去、还在跑的（不论普通还是约了时间），此刻过了约定的（:func:`overdue`），
    与结束了而结局还没送到的（:func:`undelivered`）：它在两次调用之间结束，上一页还写着它在跑，选进来就当场醒，说出结局。
    这样选出来是空的，就是全部还在跑、不是服务、没人请求取消的：放后台以后中间插了一格别的，也接得上。不一开始就选全部，
    是因为静默看的是选进来的那几个：一直打印的长训练会把刚放后台、卡住不出声的那一个盖住。"""

    cell = state.get("cell")
    latest = None if cell is None else cell["ticket"]
    watches = state["watches"]
    chosen = [
        name
        for name, watch in watches.items()
        if undelivered(watch) or (alive(watch) and watch.get("ticket") == latest) or overdue(watch, now)
    ]
    return tuple(chosen or [name for name, watch in watches.items() if alive(watch)])


class Continuing:
    """不点名、不给 ``until`` 的 ``wait`` 等什么：第一次看到 kernel 启动好的那一帧上定下，之后不变（:ref:`接着等：不点名的 wait`）。

    主壳上有格子在跑，等那一格结束，同 :func:`main_shell_settled`；主壳空着，等 :func:`left_waiting` 选出的监视，任何一个结束就醒
    （同 ``--watch``）；两样都没有，立即醒。``settled`` 是唤醒条件，``part`` 是静默看的那一部分；定下之前看主壳。
    """

    def __init__(self, now: Callable[[], datetime] = lambda: datetime.now(UTC)) -> None:
        self._now = now
        self.decided = False
        self.ticket: str | None = None
        self.watches: tuple[str, ...] = ()

    def settled(self, state: State) -> bool:
        if not self.decided:
            if state["status"] in _STARTING:
                return False
            self._decide(state)
        if self.ticket is not None:
            return cell_finished(self.ticket)(state)
        if self.watches:
            return watches_settled(self.watches)(state)
        return True

    def part(self, state: State) -> object:
        return watch_parts(self.watches)(state) if self.watches else main_shell_part(state)

    def _decide(self, state: State) -> None:
        self.decided = True
        current = state["cell"]
        if _running(current):
            self.ticket = current["ticket"]
        else:
            self.watches = left_waiting(state, self._now())


def watches_settled(named: tuple[str, ...]) -> Callable[[State], bool]:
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


def watch_parts(named: tuple[str, ...]) -> Callable[[State], object]:
    def parts(state: State) -> object:
        return tuple(watch_part(name)(state) for name in named)

    return parts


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
    """``cell`` 等的那件事有了着落：

    - 这一格以 error、aborted、lost 结束：醒。监视也许根本没登记上。
    - 这一格要等的监视里任何一个不在运行：醒（bash 的 ``wait -n``）。没有点名（``watches`` 为空）时，要等的是这一格登记的
      全部（:func:`registered_by`）；点名了，只等点名的那几个。
    - 这一格结束了（或槽位已经被后来的格子占了），而它没有要等的监视，或点名的某个监视它没有登记：醒，没有可等的。

    名字下旧的那个监视不算：它是别的格子登记的，早已结束，认它就会一提交就醒；所以认登记它的那一格（``ticket``）。
    登记的旁路消息在这一格收尾之前到，所以这一格结束时，它登记的监视已经在状态里。
    """

    named = tuple(watches)

    def settled(state: State) -> bool:
        current = state["cell"]
        if current is not None and current["ticket"] == ticket and current["status"] in ("error", "aborted", "lost"):
            return True
        waited = named or registered_by(ticket, state)
        mine = [state["watches"].get(name) for name in waited]
        if any(watch is not None and watch["ticket"] == ticket and watch["status"] != "running" for watch in mine):
            return True
        # 槽位被后来的格子占了：kernel 一次只执行一格，这一格必然已经结束。
        if not cell_finished(ticket)(state):
            return False
        return not waited or any(watch is None or watch["ticket"] != ticket for watch in mine)

    return settled


def registered_by(ticket: str, state: State) -> tuple[str, ...]:
    """这一格登记的普通监视的名字，照状态里的先后：``cell`` 没有点名时等的就是它们，静默看的与那一页画的也是它们。

    带约定的与服务不在其中：登记它们就是说此刻不等（:ref:`约定与安灯：活过了等待的监视`）。每一刻现找：这一格还在跑时，后面还可能再登记。"""

    return tuple(name for name, watch in state["watches"].items() if watch["ticket"] == ticket and watch.get("kind", "plain") == "plain")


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


def _slot(slot: Mapping[str, Any] | None) -> object:
    """一个槽位里算动静的那些。``asleep`` 不算：那是电脑睡醒时守护者替它记上的，它自己一个字没说。"""

    return None if slot is None else {name: value for name, value in slot.items() if name != "asleep"}


def cell_part(state: State) -> object:
    """最近一格：槽位（票号、状态、错误、它等着的事最近一次动了的时刻）与它的输出。环境的话不算：体征说内存越线，不说明这一格在往前走。"""

    return _slot(state["cell"]), state["output"]


def watch_part(name: str) -> Callable[[State], object]:
    """这个名字的监视（状态、输出、错误）；还没登记时为 None。"""

    def part(state: State) -> object:
        return _slot(state["watches"].get(name))

    return part


def glance_part(state: State) -> object:
    """最近一眼：槽位（票号、状态、错误）与它的输出。"""

    return _slot(state["glance"]), state["glance_output"]
