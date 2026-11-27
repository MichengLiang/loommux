"""观察者自己的等：观察一个对象，给自己定唤醒条件与两个闹钟，醒来时看到发生了什么。

守护者里没有"等"（``docs/design.rst`` 的"等待属于观察者"）。等本身是 Hypermorph 的 ``wait``：任何对象句柄，本地与远程
一样，醒来的规矩只在 SDK 写一处。这里给它两个闹钟各 10 秒的默认值，把醒来的结果画成给 Agent 读的那一页，再加上 kernel
自己的几个唤醒条件，以及静默看的那几部分（``on``）。
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from typing import Any, Literal, cast

import anyio
import hypermorph
from hypermorph import CommandUnavailableError, ObjectHandle, WaitReason

type State = Mapping[str, Any]

# 输出是终端的原料，带着程序写的转义码；醒来的那一页给 Agent 读，剥成看得见的字。记号与回车的规则与检查器画终端输出
# 的那一份相同（Hypermorph registry/live/ansi.tsx 的 TOKEN 与 parseAnsi）：两处看到的是同一段字。依次是完整的 CSI；
# 以 BEL 或 ST 结束的 OSC 与同属字符串类的 DCS、SOS、PM、APC；ESC 加中间字节再加结束字节；换行；单独的回车；末尾
# 没到齐的半截转义；其余的控制字符（制表符与换行除外）。
_TOKEN = re.compile(
    r"(\x1b\[[0-?]*[ -/]*[@-~])"
    r"|\x1b[\]PX^_][^\x07\x1b]*(?:\x07|\x1b\\)"
    r"|\x1b[ -/]*[0-OQ-WYZ\\`-~]"
    r"|(\r?\n)"
    r"|(\r)"
    r"|\x1b(?:\[[0-?]*[ -/]*|[\]PX^_][^\x07\x1b]*\x1b?|[ -/]*)\Z"
    r"|[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]"
)


def _visible(text: str) -> str:
    """终端输出剥成看得见的字：转义与控制字符丢掉；回车之后再写字就盖掉这一行原来的（进度条一遍遍重写同一行）。"""

    lines: list[str] = []
    line = ""
    overwrite = False
    last = 0

    def write(chunk: str) -> None:
        nonlocal line, overwrite
        if chunk == "":
            return
        if overwrite:
            line, overwrite = "", False
        line += chunk

    for match in _TOKEN.finditer(text):
        write(text[last : match.start()])
        last = match.end()
        if match.group(2) is not None:
            lines.append(line)
            line, overwrite = "", False
        elif match.group(3) is not None:
            overwrite = True
    write(text[last:])
    lines.append(line)
    return "\n".join(lines)


@dataclass(frozen=True)
class Wakeup:
    """一次等待醒来时的样子：为什么醒、醒来时看到的状态。

    在 IPython 里显示为：原因与 kernel 状态，这一格，输出的最后几行（剥成看得见的字），再接环境的话——全部、单独成段。
    只给最后几行是这一页的版面：状态里输出是整段，要全文读 ``output``。``look`` 交回的那一页画的是最近一眼
    （``slot="glance"``）：这一眼与它的输出；环境的话属于格子，不在这一页上。

    ``cell`` 交回的那一页认得自己等的票（``ticket``）。醒来时槽位已经被后来的格子占了，它画的是从这一生的历史里取回的
    那一格（``entry``），取不回时如实说；这时状态里的环境的话属于后来的那一格，不在这一页上。
    """

    reason: WaitReason
    state: State
    slot: Literal["cell", "glance"] = "cell"
    ticket: str | None = None
    entry: Mapping[str, Any] | None = None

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
        lines = [f"Wakeup({self.reason}) · kernel {self.state.get('status')}"]
        if (later := self.overtaken_by) is not None:
            lines.append(f"  {self._recalled(later)}")
        elif (cell := self.state.get(self.slot)) is not None:
            error = "" if cell["error"] is None else f" · {cell['error']}"
            number = "" if cell["number"] is None else f" · In[{cell['number']}]"
            lines.append(f"  {cell['ticket']}{number} {cell['status']}{error}")
        lines += [f"  │ {line[:200]}" for line in _visible(self.output).splitlines()[-5:]]
        # 输出只给尾巴，本身就是一种截断；环境的话若混在其中或不显示，越线的那一句会在最需要它的时候看不见
        # （loommux 为同一个原因给 notice 单独一条通道）。所以它们单独成段、全部显示，上界由 kernel 对象守着。
        if self.slot == "cell" and later is None:
            lines += [f"  环境｜{notice}" for notice in self.notices]
        return "\n".join(lines)

    def _recalled(self, later: str) -> str:
        if self.entry is None:
            # 取不回的有两种：这一生已经结束（重启、回收），或这一格没有执行（被中止）；两种都不在这一生的历史里。
            return f"{self.ticket} · 已被 {later} 覆盖，不在这一生的历史里，取不回"
        where = "取自这一生的历史" if self.entry["output"] is not None else "输出还没写进历史"
        return f"{self.ticket} · In[{self.entry['number']}] · 已被 {later} 覆盖，{where}"


# timeout 不是取消，是观察者的闹钟：到点是一种醒来，要交回原因与最后看到的状态；外面套一层 fail_after 交不回这两样，
# 所以它是参数（与 Hypermorph 的 wait 同一个理由；ruff 的 ASYNC109 在 pyproject 里对本文件豁免）。
async def wait(
    handle: ObjectHandle[Any],
    until: Callable[[State], bool],
    *,
    timeout: float = 10,
    silence: float = 10,
    on: Callable[[State], object] | None = None,
) -> Wakeup:
    """观察 handle，直到唤醒条件成立、对象结束、静默或到点，以先到者为准；规矩是 Hypermorph 的 ``wait``。

    - reached：until(state) 为真。第一帧（此刻的状态）先查一次，所以已经发生的事立即返回。
    - ended：对象结束了，state 是它的最终状态。
    - quiet：连续 silence 秒里，看的那一部分（on）没有变；省略 on 时是没有新版本。第一帧不算变化，静默从开始等与
      最近一次变化中较晚的一刻算起。
    - timeout：从开始等算起过了 timeout 秒。两个闹钟同时到，报告 quiet：它能分清卡住与慢，到点分不清。

    on 是状态的投影（与 until 收到同一个只读视图），结果与上一次 != 才算变化；它只管什么算动静，until 照旧读整个状态。
    kernel 对象里同住着前台一格、后台的监视与环境的话，等其中一件就交它那一部分（cell_part、watch_part），别的东西
    说话不重拨静默闹钟。

    取消这次等待只结束观察，被观察的东西照常运行。

    :raises ValueError: timeout 或 silence 不是正数。
    """

    woke = await hypermorph.wait(handle, until, timeout=timeout, silence=silence, on=on)
    return Wakeup(woke.reason, woke.snapshot.to_dict())


async def cell(handle: ObjectHandle[Any], source: str, *, timeout: float = 10, silence: float = 10) -> Wakeup:
    """交一格，再等这一格结束；静默只看这一格（cell_part）。kernel 不能交格子时，守卫的 CommandUnavailableError 原样抛出。

    观察会跳版本：这一格结束、紧接着有人交了下一格时，醒来看到的槽位可能已经是别人的格子。这时凭票号从这一生的历史里
    取回自己那一格，醒来的那一页画它（``docs/design.rst`` 的“这一生的历史”）。
    """

    deadline = anyio.current_time() + timeout
    ticket = str(await handle.submit(source))
    woke = replace(await wait(handle, cell_finished(ticket), timeout=timeout, silence=silence, on=cell_part), ticket=ticket)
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


async def look(handle: ObjectHandle[Any], source: str, *, timeout: float = 10, silence: float = 10) -> Wakeup:
    """看一眼，再等这一眼看完；静默只看这一眼（glance_part），醒来的那一页画的是它。

    一眼走 kernel 的子壳，不进历史，前台正忙着照样能看（``docs/design.rst`` 的“看一眼”）。不能看时，守卫的
    CommandUnavailableError 原样抛出。
    """

    ticket = str(await handle.look(source))
    woke = await wait(handle, glance_finished(ticket), timeout=timeout, silence=silence, on=glance_part)
    return replace(woke, slot="glance")


def is_idle(state: State) -> bool:
    """kernel 空闲。"""
    return state["status"] == "idle"


def cell_finished(ticket: str) -> Callable[[State], bool]:
    """这一格结束了，或者槽位已经被后来的格子占用：kernel 一次只执行一格，后来的格子交得进来，这一格必然已经结束。"""

    def finished(state: State) -> bool:
        current = state["cell"]
        return current is None or current["ticket"] != ticket or current["status"] not in ("queued", "running")

    return finished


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
