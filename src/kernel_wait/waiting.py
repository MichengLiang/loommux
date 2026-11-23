"""观察者自己的等：观察一个对象，给自己定唤醒条件与两个闹钟，醒来时看到发生了什么。

守护者里没有"等"（``docs/design.rst`` 的"等待属于观察者"）。这里的几行是观察者最常写的那一种，用在任何 Hypermorph
对象句柄上，本地与远程一样；想要别的唤醒方式，照着写自己的就行。
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any, Literal

import anyio
from hypermorph import ObjectHandle

type Reason = Literal["reached", "silent", "timeout", "ended"]
type State = Mapping[str, Any]


@dataclass(frozen=True)
class Wakeup:
    """一次等待醒来时的样子：为什么醒、醒来时看到的状态。

    在 IPython 里显示为：原因与 kernel 状态，这一格，输出的最后几行，再接环境的话——全部、单独成段。
    """

    reason: Reason
    state: State

    @property
    def output(self) -> str:
        """kernel 最近一格的输出。"""
        return self.state.get("output", "")

    @property
    def notices(self) -> list[str]:
        """环境在最近一格说的话。"""
        return list(self.state.get("notices") or ())

    def __repr__(self) -> str:
        lines = [f"Wakeup({self.reason}) · kernel {self.state.get('status')}"]
        if (cell := self.state.get("cell")) is not None:
            error = "" if cell["error"] is None else f" · {cell['error']}"
            lines.append(f"  {cell['ticket']} {cell['status']}{error}")
        lines += [f"  │ {line[:200]}" for line in self.output.splitlines()[-5:]]
        # 输出只给尾巴，本身就是一种截断；环境的话若混在其中或不显示，越线的那一句会在最需要它的时候看不见
        # （loommux 为同一个原因给 notice 单独一条通道）。所以它们单独成段、全部显示，上界由 kernel 对象守着。
        lines += [f"  环境｜{notice}" for notice in self.notices]
        return "\n".join(lines)


# timeout 在这里不是取消，是观察者的闹钟：到点是一种结果，要交回原因与最后看到的状态，并与静默分开报告；
# 外面套一层 fail_after 做不到这些，所以它是参数（ruff 的 ASYNC109 主张的是前一种用法，pyproject 里对本文件豁免）。
async def wait(handle: ObjectHandle[Any], until: Callable[[State], bool], *, timeout: float = 10, silence: float = 10) -> Wakeup:
    """观察 handle，直到唤醒条件成立、静默、到点或对象结束，以先到者为准。

    - reached：until(state) 为真。第一帧（此刻的状态）先查一次，所以已经发生的事立即返回。
    - silent：连续 silence 秒没有新版本；从本次调用开始与最近一个新版本两者中较晚的一刻算起。
    - timeout：过了 timeout 秒。两个闹钟同时到，报告 silent：它能分清卡住与慢，到点分不清。
    - ended：对象结束了，state 是它的最终状态。

    取消这次等待只结束观察，被观察的东西照常运行。

    :raises ValueError: timeout 或 silence 不是正数。
    """

    if not (timeout > 0 and silence > 0):
        raise ValueError("timeout 与 silence 都要是正数（秒）")
    deadline = anyio.current_time() + timeout
    async with handle.observe() as frames:
        latest = (await anext(frames)).to_dict()
        if until(latest):
            return Wakeup("reached", latest)
        quiet_since = anyio.current_time()
        while True:
            with anyio.move_on_at(min(quiet_since + silence, deadline)) as alarm:
                try:
                    latest = (await anext(frames)).to_dict()
                except StopAsyncIteration:
                    return Wakeup("ended", latest)
            if not alarm.cancelled_caught:
                if until(latest):
                    return Wakeup("reached", latest)
                quiet_since = anyio.current_time()
                continue
            return Wakeup("silent" if anyio.current_time() >= quiet_since + silence else "timeout", latest)


async def cell(handle: ObjectHandle[Any], source: str, *, timeout: float = 10, silence: float = 10) -> Wakeup:
    """交一格，再等这一格结束。kernel 不能交格子时，守卫的 CommandUnavailableError 原样抛出。"""

    ticket = str(await handle.submit(source))
    return await wait(handle, cell_finished(ticket), timeout=timeout, silence=silence)


def is_idle(state: State) -> bool:
    """kernel 空闲。"""
    return state["status"] == "idle"


def cell_finished(ticket: str) -> Callable[[State], bool]:
    """这一格结束了，或者槽位已经被后来的格子占用：kernel 一次只执行一格，后来的格子交得进来，这一格必然已经结束。"""

    def finished(state: State) -> bool:
        current = state["cell"]
        return current is None or current["ticket"] != ticket or current["status"] not in ("queued", "running")

    return finished


def watch_finished(name: str) -> Callable[[State], bool]:
    """这个名字的监视已经登记过，而且不在运行。"""

    def finished(state: State) -> bool:
        watch = state["watches"].get(name)
        return watch is not None and watch["status"] != "running"

    return finished
