"""观察者自己的等：观察一个对象，给自己定唤醒条件与两个闹钟，醒来时看到发生了什么。

守护者里没有"等"（``docs/explanation/design.rst`` 的"等待属于观察者"）。等本身是 Hypermorph 的 ``wait``：任何对象句柄，本地与远程
一样，醒来的规矩只在 SDK 写一处。这里给它两个闹钟各 10 秒的默认值，交回醒来时的样子（:class:`kernel_wait.observer.page.Wakeup`，它显示成给 Agent 读的
那一页）；kernel 自己的几个唤醒条件与静默看的那几部分（``on``）在 ``conditions.py``。
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any, cast

import anyio
import hypermorph
from hypermorph import CommandUnavailableError, ObjectHandle

from kernel_wait.contract import header
from kernel_wait.observer.conditions import (
    State,
    cell_part,
    cell_settled,
    glance_finished,
    glance_part,
    main_shell_part,
    main_shell_settled,
    watch_part,
    watch_parts,
    watches_settled,
)
from kernel_wait.observer.page import Wakeup

# 两个闹钟都没人说时的长度：直接调用 cell 最多这么久就带着原因回来，格子在 kernel 里照常跑。
DEFAULT_SECONDS = 10.0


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
        until = watches_settled(named) if named else main_shell_settled()
        if on is None:
            on = watch_parts(named) if named else main_shell_part
    woke = await hypermorph.wait(handle, until, timeout=timeout, silence=silence, on=on)
    return Wakeup(woke.reason, woke.snapshot.to_dict(), watches=named, silence=silence, at=datetime.now(UTC))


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
