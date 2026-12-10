"""看的人自己的等：观察一个句柄，在值得醒来的时刻交回原因与最后看到的 Snapshot。

为什么是这四个时刻、两个闹钟同到报哪一个、为什么不放进 Runtime 也不做成命令，见 :ref:`等到值得醒来的时刻`。
它只用句柄的 ``observe()``，本地、远程与工作台里的句柄一样；MCP 的 ``wait`` 工具就是它。
"""

from __future__ import annotations

import inspect
import math
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Literal

import anyio

from hypermorph.state import Snapshot

from .handle import ObjectHandle

__all__ = ["WaitReason", "Wakeup", "wait"]

type WaitReason = Literal["reached", "ended", "quiet", "timeout"]
"""醒来的原因：状态满足条件、对象结束、静默、到点。"""


@dataclass(frozen=True)
class Wakeup[State: Mapping[str, object] = dict[str, object]]:
    """一次等待醒来时的样子：为什么醒，醒来时最后看到的 Snapshot。

    ``reason`` 是四个时刻中的哪一个（``"reached"``、``"ended"``、``"quiet"``、``"timeout"``）；``snapshot`` 是醒来时最后看到的
    那一份，到点与静默醒来时也有，所以醒来以后不必再读一次快照：``醒来.snapshot["键"]`` 就是那一刻的状态。
    """

    reason: WaitReason
    snapshot: Snapshot[State]


# timeout 是看的人的闹钟，到点是一种醒来：要交回原因与最后看到的状态，并与静默分开报告；外面套一层期限只会取消，
# 交不回这两样，所以它是参数。
async def wait[State: Mapping[str, object]](
    handle: ObjectHandle[State],
    until: Callable[[State], bool] | None = None,
    *,
    timeout: float,
    silence: float | None = None,
    on: Callable[[State], object] | None = None,
) -> Wakeup[State]:
    """观察 ``handle``，直到状态满足 ``until``、对象结束、静默或到点，以先到者为准。

    - ``reached``：``until(state)`` 为真。首帧（此刻的基线）先查一次，已经发生的事当场交回；对象结束前的最终状态也先查。
    - ``ended``：对象结束了，交回它的最终状态。
    - ``quiet``：连续 ``silence`` 秒里，看的那一部分（``on``）没有变。基线不算变化：静默从开始等与最近一次变化中较晚的
      一刻算起。
    - ``timeout``：从开始等算起过了 ``timeout`` 秒。两个闹钟同时到报 ``quiet``：静默分得清卡住与慢，到点分不清。

    基线是进入观察时取得的，不受两个闹钟约束，所以交回的总有一份 Snapshot。取消这次等待只结束这一次观察，
    对象与它的工作照常。

    :param handle: 要看的对象。具体句柄的 ``until`` 收到领域类型的状态。
    :param until: 状态的纯函数；省略时只在对象结束、静默与到点时醒来。
    :param timeout: 最多等多少秒。
    :param silence: 连续多少秒没有动静（见 ``on``）就醒来；省略时不因静默醒来。
    :param on: 看的那一部分：状态的纯函数，收到与 ``until`` 同一个只读视图。每个新版本投影一次，结果与上一次 ``!=``
        才算变化，才重拨静默闹钟，与 :meth:`~hypermorph.runtime.Runtime.views` 判断投影变没变是同一条。省略时看整个
        对象：每个新版本都算变化。它只管什么算动静；``until`` 照旧读整个状态，交回的照旧是完整的 Snapshot。
    :returns: :class:`Wakeup`：``reason`` 是醒来的原因（上面四个时刻之一），``snapshot`` 是最后看到的 Snapshot，到点时也有。
        到点与静默不抛异常，看 ``reason`` 分辨。
    :raises ValueError: ``timeout`` 或给出的 ``silence`` 不是正数（秒）。
    :raises TypeError: ``until`` 或 ``on`` 是协程函数（开始观察之前），或调用以后交回了可等待对象（第一次调用时，那个对象
        先被关掉）：它们要的是状态的同步纯函数。
    """

    _require_seconds("timeout", timeout)
    if silence is not None:
        _require_seconds("silence", silence)
    _require_synchronous("until", until)
    _require_synchronous("on", on)
    started = anyio.current_time()
    deadline = started + timeout
    # 不设静默就是静默无穷长：重拨以后截止点仍是无穷远，不因静默醒来。
    pause = math.inf if silence is None else silence
    quiet_at = started + pause
    async with handle.observe() as states:
        versions = aiter(states)
        latest = await anext(versions)
        moved = _movement(on, latest.state)
        while True:
            # 条件只读：给它只读视图，不像 to_dict() 那样每一帧整份复制。视图里就是这一版的状态，形状是句柄的 State。
            if until is not None and _judged("until", until(latest.state)):
                return Wakeup("reached", latest)
            with anyio.move_on_at(min(quiet_at, deadline)) as alarm:
                try:
                    latest = await anext(versions)
                except StopAsyncIteration:
                    return Wakeup("ended", latest)
            if not alarm.cancelled_caught:
                if moved(latest.state):
                    quiet_at = anyio.current_time() + pause
                continue
            # 按哪个截止点先到判定，不按醒来的时刻：事件循环可能晚于两个截止点才恢复，那时两个都已过去，
            # 先到的仍是到点。两个截止点相同才报静默。
            return Wakeup("quiet" if quiet_at <= deadline else "timeout", latest)


def _movement[State](on: Callable[[State], object] | None, baseline: State) -> Callable[[State], bool]:
    """一个新版本算不算这次等待的动静：没有 ``on`` 时每个新版本都算；有时只有投影与上一次 ``!=`` 才算。

    等的人只看对象的一部分时，别处的提交不是这件事的动静，不该重拨静默闹钟（:ref:`等到值得醒来的时刻`）。判断“变了”
    与 :meth:`~hypermorph.runtime.Runtime.views` 同一条；基线的投影是第一次比较的对象。
    """

    if on is None:
        return lambda _state: True
    seen = _judged("on", on(baseline))

    def moved(state: State) -> bool:
        nonlocal seen
        part = _judged("on", on(state))
        changed, seen = part != seen, part
        return changed

    return moved


def _require_synchronous(name: str, function: Callable[..., object] | None) -> None:
    # 判断在观察每读到一个版本时当场做，不能等；协程函数交回的协程恒为真、彼此不相等，until 会假报 reached，on 会让静默
    # 永远不响。认得出的（包括 functools.partial 包着的）在开始观察之前就拒绝。
    if function is not None and inspect.iscoroutinefunction(function):
        raise TypeError(f"wait: {name} must be a synchronous pure function of the state, got the coroutine function {function!r}")


def _judged(name: str, value: object) -> object:
    """``until`` 或 ``on`` 交回的值；交回可等待对象时先关掉它（不留下没被等过的协程），再拒绝。"""

    if inspect.isawaitable(value):
        close = getattr(value, "close", None)
        if callable(close):
            close()
        raise TypeError(f"wait: {name} returned an awaitable ({type(value).__name__}); it must be a synchronous pure function of the state")
    return value


def _require_seconds(name: str, value: float) -> None:
    if isinstance(value, bool) or not isinstance(value, int | float) or not value > 0:
        raise ValueError(f"wait: {name} must be a positive number of seconds, got {value!r}")
