"""唤醒条件与静默看的那几部分：kernel 对象状态上的纯函数。

见 :ref:`格子头：提交与等待写在一起`。
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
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


def cell_part(state: State) -> object:
    """最近一格：槽位（票号、状态、错误、它等着的事最近一次动了的时刻）与它的输出。环境的话不算：体征说内存越线，不说明这一格在往前走。"""

    return state["cell"], state["output"]


def watch_part(name: str) -> Callable[[State], object]:
    """这个名字的监视（状态、输出、错误）；还没登记时为 None。"""

    def part(state: State) -> object:
        return state["watches"].get(name)

    return part


def glance_part(state: State) -> object:
    """最近一眼：槽位（票号、状态、错误）与它的输出。"""

    return state["glance"], state["glance_output"]
