"""观察者自己的等：观察一个对象，给自己定唤醒条件与两个闹钟，醒来时看到发生了什么。

守护者里没有"等"（:ref:`等待属于观察者`）。等本身是 Hypermorph 的 ``wait``：任何对象句柄，本地与远程
一样，醒来的规矩只在 SDK 写一处。这里给它两个闹钟各 10 秒的默认值，交回醒来时的样子（:class:`loommux.observer.page.Wakeup`，它显示成给 Agent 读的
那一页）；kernel 自己的几个唤醒条件与静默看的那几部分（``on``）在 ``conditions.py``。

见 :ref:`命令行：每一样公共能力一条命令`、:ref:`格子头：提交与等待写在一起`、:ref:`看一眼：不走格子的一扇门`；``cell`` 醒来时槽位已被后来的格子占了，凭票号从历史里取回，见 :ref:`这一生的历史`。
"""

from __future__ import annotations

import functools
import logging
from collections.abc import Callable, Mapping, Sequence
from contextlib import suppress
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any, Literal, cast

import anyio
import hypermorph
from hypermorph import CommandUnavailableError, ObjectHandle, ObjectNotFoundError

from loommux.contract import clocks, estimates, header, logs, refusals
from loommux.contract.estimates import Estimates
from loommux.contract.segments import Picture
from loommux.observer import relay
from loommux.observer.conditions import (
    Continuing,
    State,
    calling,
    cell_part,
    cell_settled,
    glance_finished,
    glance_part,
    registered_by,
    unheard,
    watch_part,
    watch_parts,
    watches_settled,
)
from loommux.observer.page import Reason, Wakeup, redrawn

# 画历史里的一页时，至多等记录线程这么久：它与守护者各自收到收尾消息，平常只差几毫秒。
_WRITTEN_SECONDS = 2.0

# 有话到了以后，再给等的那件事这么久：这一秒里做完的，连结果带话在同一页（:ref:`有话到了：第三个先回来的条件`）。
_SETTLE_SECONDS = 1.0

_log = logging.getLogger(__name__)


def _points_the_way[**P, R](entry: Callable[P, R]) -> Callable[P, R]:
    """写了 ``timeout`` 的，当场说这里怎样写；不然 Python 只说“没有这个参数”（:ref:`预估写成对工作的断言`）。"""

    @functools.wraps(entry)
    def guarded(*args: P.args, **kwargs: P.kwargs) -> R:
        if "timeout" in kwargs:
            raise TypeError(f"{entry.__name__}()：{estimates.NO_TIMEOUT}")
        return entry(*args, **kwargs)

    return guarded


# done_within 到了不是取消，是一种醒来：要交回原因与最后看到的状态；外面套一层 fail_after 交不回这两样，所以它是参数
# （与 Hypermorph 的 wait 同一个理由）。
@_points_the_way
async def wait(
    handle: ObjectHandle[Any],
    until: Callable[[State], bool] | None = None,
    *,
    watches: Sequence[str] = (),
    done_within: float | None = None,
    longest_quiet: float | None = None,
    on: Callable[[State], object] | None = None,
) -> Wakeup:
    """手上的事都做完了，接下来要的东西只有等它跑完才有，才用它：停在这里等，醒来交回那一页。

    它停住的是你。醒来之前你什么都读不到、也做不了，同一条消息里排在它前面的那几页也一样：一份 43 毫秒就取到的 diff，和 ``wait`` 写在同一条
    消息里，229 秒以后才读到，那时测试已经跑完了。所以它单独交，是这一轮的最后一个动作。还有一页没读、还有一件事能做，就先去做：在跑的照常跑，
    后台的先结束了，结局以 ``📬`` 到你的下一页，不用专门为它等一次。

    **等谁。**主壳上有格子在跑，就等它结束，不用带格号：kernel 一次只执行一格。主壳空着时，不点名等的是最近一格登记或交出去、还在跑的监视与
    作业（``%3``，中间交过别的格子也接得上），加上亮着 ⏰ 的，任何一个结束就醒，两次调用之间就结束了的立即醒、画出结局；这些都没有，就等全部
    还在跑、不是服务的；什么都没有时立即醒。那一页画出等了哪几个，还在跑而这一次没等的写成一行。点名监视（``--watch test``）时，点名的任何一个
    结束就醒；已经结束了的，立即醒。kernel 还在启动或重启时，先等它启动好，醒来就能交格子。

    **等多久。**两个预估同 ``cell``，安静从这次开始等算起。照它上一次的耗时估还要多久：估长了，它卡住时你就对着没有动静的东西等；估短了，再
    ``wait`` 一次就接上。那一页第一行写着从提交到现在跑了多久，对照预期估出剩下的整数秒：交的时候估 260 秒、已经跑了 90 秒，就写
    ``--done-within 170 --longest-quiet 35``（参数写 ``done_within=170, longest_quiet=35``）。等着的时候有人寄信给你，或环境有要紧的话，也先回来：
    第一行写 ``有话到了``，话在末尾的 ``<notice>`` 里。等的事照跑：先办那句话，再定接着 ``wait``，还是停掉它。

    只想知道它走到哪，不用等，看一眼就回来：``print(shellwork.jobs["%3"].output[-600:])``，前台那一格读 ``Out[n]``。

    同一格后面的代码要用作业的结果，才在那一格里写 ``job.wait(还要几秒)``：它占着主壳，这一格的闹钟响了，你也交不进别的格子。

    要不要整段交回，是那一格交的时候说的（``--full-output``）；等待只是迟一点去取，这里没有这一项。不想等了就走开：
    结束这次等待只结束观察，格子与监视照常跑。

    给了 ``until`` 时，``handle`` 可以是任何 Hypermorph 对象，等的是它成立：醒来的原因是 ``reached``（成立了）、
    ``ended``（对象结束了，kernel 被回收也是）、``quiet``（安静过了 ``longest_quiet``）、``overdue``（过了 ``done_within``
    还没成立）或 ``called``（这台 kernel 上有话到了，话在那一页末尾；等的事照跑）。不给 ``until`` 的等醒来也是这五种。

    :param handle: 等哪个 kernel：``Kernels.get``、``Kernels.create`` 交回的句柄。
    :param until: 唤醒条件，读对象此刻的状态；第一帧先查一次，已经成立的立即返回。现成的有 ``loommux.is_idle``、
        ``cell_finished``、``watch_finished``；读状态上的输出用 ``loommux.as_text``。给了它就不再按主壳与监视等，
        与 ``watches`` 只给一个。
    :param watches: 同 ``--watch``：等这几个名字的监视，任何一个结束就醒。
    :param done_within: 同 ``--done-within``：预计还要多少秒做完，到了还没完就先回来。
    :param longest_quiet: 同 ``--longest-quiet``：健康时最长安静多久，连续这么久没有动静就先回来。
    :param on: 什么算动静：状态的一个投影，结果变了才算。不给时等主壳看那一格，等监视看等的那几个（点名的，或
        不点名时接着等的），别的监视与环境的话不算。
    :returns: 醒来那一页（``Wakeup``）：显示它就是那一页，``reason`` 是醒来的原因，``output`` 是这一页画的那一格的字；其余反射它。
    :raises ValueError: ``done_within`` 或 ``longest_quiet`` 不是正数；或 ``until`` 与 ``watches`` 都给了。
    """

    request = _Request(handle, watches=list(watches) or None)
    try:
        expected = Estimates.of(done_within, longest_quiet)
        request.said(expected)
        return request.woke(
            await _delivered(handle, await _wait(handle, until, watches=watches, expected=expected, on=on, since=datetime.now(UTC)))
        )
    except BaseException as error:
        request.failed(error)
        raise
    finally:
        logs.event(_log, "wait.request", **request.fields())


async def _wait(
    handle: ObjectHandle[Any],
    until: Callable[[State], bool] | None,
    *,
    watches: Sequence[str],
    expected: Estimates,
    on: Callable[[State], object] | None = None,
    since: datetime,
    hears_calls: bool = True,
) -> Wakeup:
    """等到 ``until`` 成立、两个闹钟之一响、对象结束，或者有话到了。

    ``hears_calls`` 为假时不因有话先回来：看一眼就是（:ref:`有话到了：第三个先回来的条件`）。
    """

    named = tuple(watches)
    if until is not None and named:
        raise ValueError("until 与 watches 都说了醒的条件：只在一处说")
    continuing: Continuing | None = None
    if until is None and named:
        until = watches_settled(named)
        if on is None:
            on = watch_parts(named)
    elif until is None:
        # 不点名：接着等上一页上还没有着落的（:ref:`接着等：不点名的 wait`）；等什么在第一帧上定下。
        continuing = Continuing()
        until = continuing.settled
        if on is None:
            on = continuing.part
    # 在一格或一个监视里等时，等的这件事动了，也替它往外说一层（:ref:`动静往外说一层`）。
    reason, state, calls = await relay.relayed(
        lambda moved: _settled_or_called(handle, until, expected=expected, on=relay.telling(on, moved), hears_calls=hears_calls),
        relay.voice(),
    )
    picked = () if continuing is None else continuing.watches
    return Wakeup(
        reason,
        state,
        calls=calls,
        watches=named or picked,
        picked=bool(picked),
        done_within=expected.done_within,
        longest_quiet=expected.longest_quiet,
        written=expected.written,
        since=since,
        at=datetime.now(UTC),
    )


async def _settled_or_called(
    handle: ObjectHandle[Any], until: Callable[[State], bool], *, expected: Estimates, on: Callable[[State], object], hears_calls: bool
) -> tuple[Reason, dict[str, Any], tuple[Mapping[str, Any], ...]]:
    """等一次，交回为什么醒、最后看到的状态，与叫醒那一刻没读过的话（不是被话叫醒的，是空的）。

    有话到了也放进交给 Hypermorph 的条件里，哪一个成立由这里分清：它不是等到了（:ref:`有话到了：第三个先回来的条件`）。
    """

    # 那一刻就留下：再等一秒以后，同等这一台的别人可能已经把它们读过了。
    calls: tuple[Mapping[str, Any], ...] = ()

    def settled_or_called(state: State) -> bool:
        nonlocal calls
        # 等的事成了，就说等到了；话照样画在那一页上。
        settled = until(state)
        calls = tuple(unheard(state)) if hears_calls and not settled and calling(state) else ()
        return settled or bool(calls)

    deadline = anyio.current_time() + expected.done_within
    # Hypermorph 的 wait 仍叫 timeout、silence，到点的原因也叫 timeout：那是它的接口，名字在这一层换，进去的在这里，
    # 出来的在末尾（:ref:`预估写成对工作的断言`）。
    woke = await hypermorph.wait(
        handle,
        settled_or_called,
        timeout=expected.done_within,
        silence=expected.longest_quiet if expected.hears_quiet else None,
        on=on,
    )
    if calls:
        # 再给这件事一秒；交它的人预计的时间已经用完的，不给。
        left = min(_SETTLE_SECONDS, deadline - anyio.current_time())
        try:
            settling = await hypermorph.wait(handle, until, timeout=left, on=on) if left > 0 else None
        except ObjectNotFoundError:
            # 两次观察之间它没了：最后看到的就是叫醒那一刻的样子。
            return "ended", woke.snapshot.to_dict(), calls
        if settling is None or settling.reason == "timeout":
            return "called", (settling or woke).snapshot.to_dict(), calls
        woke = settling
    return "overdue" if woke.reason == "timeout" else woke.reason, woke.snapshot.to_dict(), calls


async def _delivered(handle: ObjectHandle[Any], woke: Wakeup) -> Wakeup:
    """这一页画了结局的监视，告诉守护者已经送到：本子不再以信把它们送一次（:ref:`约定与安灯：活过了等待的监视`）。

    画了哪些是 :attr:`Wakeup.endings`：点名画的与以信送的。只有画页面的这一方知道一段结局有没有已经在读的人眼前：
    普通监视在两格之间结束，等它的那次调用醒来画了它，
    守护者却把它的结局归给下一格；同一格醒来几次，第一页以信送过的，后面几页不再送。kernel 已被回收（``ended``）时对象
    已经结束，不再说。

    画的最近一格同样说一声（:attr:`Wakeup.turned`）：它还在跑，这一页就回来了，它欠着一页；画了它跑完的样子，就不欠了
    （:ref:`没看过就过去了的一格`）。

    画了几句话也说一声（:attr:`Wakeup.heard`）：它们不再画，也不再叫醒人（:ref:`有话到了：第三个先回来的条件`）。一次等到底、没有话的格子占
    绝大多数，什么都不用说。"""

    drawn, heard = woke.endings, woke.heard
    if woke.reason == "ended":
        return woke
    # 对象恰好在这之间被回收：没有信可送了。
    with suppress(CommandUnavailableError, ObjectNotFoundError):
        match woke.turned:
            case (ticket, "left"):
                await handle.left(ticket, heard)
                heard = 0
            case (ticket, "read"):
                await handle.delivered(drawn, cell=ticket, heard=heard)
                return woke
            case None:
                pass
        if drawn or heard:
            await handle.delivered(drawn, heard=heard)
    return woke


@_points_the_way
async def cell(
    handle: ObjectHandle[Any],
    source: str,
    *,
    full_output: bool = False,
    watches: Sequence[str] = (),
    done_within: float | None = None,
    longest_quiet: float | None = None,
) -> Wakeup:
    """交一格，等它结束，交回醒来那一页。

    一格就是一格 IPython cell：变量、导入与其他状态留在 kernel 的命名空间里，后面的格子接着用。kernel 一次只执行一格：
    前台那一格没跑完时再交会被拒收，原因写着是哪一格；这时等它（``wait``），或看一眼。

    别人照描述认这台 kernel 在做什么，任务变了就随手改一句：``await Kernels.set_description("改跑全量测试")``。

    **格子头。**第一行写 ``%%loommux``，给这一格加选项；选项只管这一格，下一行可以接另一个 cell magic::

        %%loommux --done-within 48 --longest-quiet 33
        %%bash
        uv run pytest -n 8

    照这样写，这一次调用要等到测试跑完（或闹钟响）才回来；跑着的时候还想做事，看下面。

    两个预估，说的是这件工作，不是你能忍多久。不写时两个都是 10 秒，几秒内结束的格子不用写。第一次跑、没有上一次可照时，
    两个都不写：10 秒先回来，看过进度与已经跑了多久，再照它估剩下的、接着 ``wait``。

    你看不见它在跑，能知道的只有两样：过了多久，它有没有出声。两个预估各看一样，是两个把你叫回来的条件，哪个先到就先回来：

    * ``--done-within SECONDS``：预计多少秒之内做完，到了还没完就先回来；
    * ``--longest-quiet SECONDS``：健康时最长安静多久，连续这么久没有新输出就先回来，从提交起计，每来一条输出重新计时；这一格里等着的命令、别的 kernel
      在动，也重新计时。只看这一格与它要等的监视，别的监视在打印不算。它是 ``--done-within`` 之内更早的那一道：一件会打进度的活
      忽然不出声了，多半卡住，不必等到 ``--done-within``。它靠输出分辨“在跑”与“卡住”，所以只对会出声的活有用。

    过了只是先回来，这一格照常在跑：那一页写着 ``还在跑 · 过了预计的 48 s`` 与最后几行，接着 ``wait``（同样两个预估），或看一眼、中断。

    还有一样不用写：等着的时候有人寄信给你，或环境有要紧的话，也先回来，第一行写 ``有话到了``，话在末尾的 ``<notice>`` 里。它照跑：先办那句话，
    再定接着 ``wait``，还是停掉它。所以预估照实写这件活要多久，有人找你时等不到那么久。

    估长了平时看不出：一结束就醒。代价在卡住的时候：你对着没有动静的东西等满那么久，看着的人等着一动不动的你；上次 43 秒、
    这次 200 秒的变慢也从眼前溜过去。估短了，那一页写着“过了预计”，接着 ``wait`` 一次就接上。所以照上一次估：
    ``--done-within`` 是上一次的耗时加几秒或一成，取大的。``--longest-quiet`` 先问这件活跑着的时候出不出声：

    * 出声（测试一条条报、训练每个 epoch 打一行）：写健康时两行输出之间最长的间隔，照 shellwork 结局行上一次的 ``最长安静`` 同样加。
      上面的测试上次 8 个 worker 跑了 43 秒，最慢的一条 28 秒；训练 12 个 epoch、每个约 280 秒才打一行（共约 3360 秒）时，写
      ``--done-within 3696 --longest-quiet 308``。
    * 不出声（一段计算、一次导出、一条跑完才打印的命令）：安静说明不了什么，两个写成一样，意思是只等它做完或过了预计。只写
      ``--done-within``，安静那一道还是默认的 10 秒，10 秒就把你叫回来，写下的预计用不上。一次导出上次 25 秒、中途不打印，写
      ``--done-within 28 --longest-quiet 28``。
    * 说不准：``--longest-quiet`` 先不写，10 秒没动静就回来，那一页的最后几行看得出它出不出声、多久一行。

    估大了三倍以上、又差出 10 秒以上，跑完的那一页第一行写 ``预计 N s · 估大了 K 倍``。

    格子里的 shellwork 作业（``shellwork.run``、``shellwork.pytest``）不写等多久，就跟着这一格的两个预估：等到预计之前交还，结局与
    这一格落在同一页，卡住时也不占着主壳。预估写在格子上，一处：

        %%loommux --done-within 31 --longest-quiet 8
        tests = shellwork.pytest("tests", "-q", cwd=project)   # 上次 25.6 秒，最长安静 3 秒

    **跑着的时候还想做事，先拿回控制权。**一条消息里的几个调用全部回来，你才读得到其中任何一页；Claude Code 还一个接一个地
    执行它们，后一个等前一个回来才出发。所以长格子后面、同一条消息里的一眼与一格换不来并行：一眼等这一格跑完才去看，看到的已是
    事后（实测一格 264 秒，同一条消息里的一眼在它回来以后才执行，14 毫秒）；一格在这一格的闹钟先响、它还占着主壳时被拒。
    要并行，就让这一格早点回来：

    * 只想查变量、看进度：把 ``--done-within`` 写短，回来以后看一眼查想查的；看完了，手上没有别的事了，再单独 ``wait``。一个脚本上次跑了 42 秒、
      每 7 秒打一行，写 ``--done-within 9 --longest-quiet 12``，看过以后 ``wait`` 写 ``--done-within 38 --longest-quiet 12``（剩下 33 秒再加几秒）。
    * 跑着还要做别的事（读文件、改代码、交别的格子）：长活登记成监视（下面第 1 条），这一格当场回来，主壳空着，接着交。都做完了它还没好，
      才 ``wait``。

    每一页第一行写着这一格跑了多久，如 ``Out[7] · 54.3 s:``，还在跑时是从开始执行到现在（排着队的不写）；下一次估计照着它修正。

    * ``--full-output``：这一格的输出整段交回，不受 8,192 token 的上限；明确要完整读一份文件、资料时用，免得读两遍。
    * ``--kernel KERNEL``：这一格交给哪个 kernel，写它的号，组里的写完整的号，例如 ``7/2``。
    * ``--watch NAME``：只等这一格登记的这几个监视，可以写几个；不写时等它登记的全部普通监视（见下）。

    **什么时候登记监视、开子 kernel 呢？**

    1. 跑测试、构建、训练，跑的时候还要接着交别的格子：外部命令（测试、构建）交给 shellwork，``shellwork.run("just build",
       background=True, done_within=321)`` 起一个作业（上次 4 分 52 秒，加一成），它自己登记成以作业号为名的监视（``%3``），用法见
       ``projects/shellwork/IPYTHON.md``；要等它的结果才往下走，就不放后台，照上面写在一格里等到。
       Python 里的活（一个训练循环、一个协程）登记成监视，主壳空出来接着交别的::

           watches.start("train", train());   # 分号：不显示交回的 Watch

       登记它的那一格像普通的格子一样等它：跑完就回来；没跑完，闹钟响时带着它最后几行回来，它照常跑，从下一页起每一页末尾
       亮着 ``⏰``，直到你等它、再约或取消它。接着交分析的格子。
       想看它走到哪，看一眼 ``print((await watches["train"].output())[-600:])``。手上没有别的事了，才
       ``wait`` 等它结束（点名，或不点名接着等上一页没着落的），``done_within`` 写它还要多久；已经结束的立即醒。它的返回值在等它的那一页上它那一段里，也在
       ``start`` 交回的 Watch 上：留着它（``train = watches.start(...)``），结束过了一格，监视从 ``watches`` 里退场，句柄
       照旧在。只想登记、立刻回来接着交别的，登记时约个时间：``watches.start("train", train(), background=True, done_within=3696)``（12 个 epoch 约 3360 秒，加一成），那一格不等它，
       到点还在跑才亮 ``⏰``。

       监视与前台的格子共用 kernel 的事件循环：前台一格同步地跑很久，监视停住等它；监视里长时间的同步计算（async 函数里
       同步算很久也一样）同样占住它，放进线程或交给 shellwork。协程怎样登记、怎样取消，见 ``watches?``。
       监视的输出要整段交回，登记时写 ``watches.start(..., full_output=True)``。
    2. 想要干净的命名空间做探索、尝试、测试：开一个子 kernel，在那里做，用完回收::

           import loommux
           build = await Kernels.create("跑测试", parent=Kernels.id)   # 守护者在这台名下发号，例如 7/1
           await loommux.wait(build)   # 等它启动好

       之后格子头写它的号交给它（``--kernel 7/1``，号在 ``build.descriptor.object_id``）；要在这一格里拿它算出的东西，直接交给它：
       ``answer = (await loommux.cell(build, "21 * 2")).output``。用完 ``await build.recycle()``。

    要做的事本身就挡着当前任务，就在这一格里直接跑。

    :param handle: 交给哪台：``Kernels.get``、``Kernels.create`` 交回的句柄。格子头也写了 ``--kernel`` 时，两处要指同一台，
        不一样就拒收。
    :param source: 整格源码，第一行可以是格子头。
    :param full_output: 同 ``--full-output``；与格子头写在哪一处都算。
    :param watches: 同 ``--watch``。
    :param done_within: 同 ``--done-within``。
    :param longest_quiet: 同 ``--longest-quiet``。这三项给了就用给的，没给的取格子头。两个预估随这一格交给守护者，
        写进 execute_request 的 metadata：kernel 里在前台等命令的代码（shellwork 的 ``run()``）没写自己等多久时跟着它。
    :returns: 醒来那一页（``Wakeup``）：显示它就是那一页，字与图照先后；这一格的字是 ``output``，醒来的原因是 ``reason``，其余反射它。
    :raises CommandUnavailableError: 此刻不能交，例如正在执行另一格；消息写着为什么。
    :raises ValueError: 格子头写错，或格子头的 ``--kernel`` 指的是另一台。这时什么都不交。
    """

    request = _Request(handle, lines=len(source.splitlines()))
    try:
        return request.woke(
            await _cell(
                handle, source, request, full_output=full_output, watches=watches, done_within=done_within, longest_quiet=longest_quiet
            )
        )
    except BaseException as error:
        request.failed(error)
        raise
    finally:
        logs.event(_log, "cell.request", **request.fields())


async def _cell(
    handle: ObjectHandle[Any],
    source: str,
    request: _Request,
    *,
    full_output: bool,
    watches: Sequence[str],
    done_within: float | None,
    longest_quiet: float | None,
) -> Wakeup:
    said = header.read(source)
    expected = Estimates.of(done_within, longest_quiet, said)
    named = tuple(watches) or said.watches
    full_output = full_output or said.full_output
    request.said(expected, watches=list(named) or None, full_output=full_output or None)
    deadline = anyio.current_time() + expected.done_within
    since = datetime.now(UTC)
    # 两个预估随这一格交给守护者，它写进 execute_request（:ref:`期限往里说一层`）：写了的是写的，没写的是默认的，正是这一次等的那两个闹钟。
    ticket = request.ticket(
        await handle.submit(source, full_output=full_output, done_within=expected.done_within, longest_quiet=expected.longest_quiet)
    )

    def waited(state: State) -> tuple[str, ...]:
        return named or registered_by(ticket, state)

    def part(state: State) -> object:
        return (cell_part(state), *(watch_part(name)(state) for name in waited(state)))

    try:
        woke = await _wait(handle, cell_settled(ticket, named), watches=(), expected=expected, on=part, since=since)
    except anyio.get_cancelled_exc_class():
        # 等的人走开了（按了停、断开、中断）：一页都没拿到。这一句要送到才算数，不随这次取消中断；守护者就在本机，一秒够了。
        with anyio.move_on_after(1, shield=True), suppress(CommandUnavailableError, ObjectNotFoundError):
            await handle.left(ticket, 0)
        raise
    woke = replace(woke, ticket=ticket, watches=waited(woke.state))
    # 先回来的也取回：它登记的监视还在跑、槽位已经是后来的格子的，这一格早就结束了。
    if woke.reason != "ended" and woke.overtaken_by is not None:
        woke = replace(woke, entry=await _recall(handle, ticket, deadline))
    # 送到是交回这一页：取回可能要轮询到时限，报在它之后，读的人在这期间走了，这一页没交出去，信就不算送到。
    return await _delivered(handle, woke)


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


async def page_of(handle: ObjectHandle[Any], number: int) -> tuple[list[str | Picture], bool] | None:
    """这一生第 ``number`` 格的那一页，按块，与它有没有换成提示语；这一生没有这一格时为 None。不交格子，不等它跑完。

    刚被后来的格子覆盖的那一格，记录线程可能还没写下它的输出（同 :func:`_recall`），短轮询一小会儿；仍没写下，那一页照实说。
    认不出票号的一格（一格里再执行的）从来不写输出，不等它。

    :raises CommandUnavailableError: kernel 此刻翻不了历史。
    """

    # 格子从 1 数起：地址里写 0 与写一个还没数到的号，说的是同一件事。
    if number < 1:
        return None
    deadline = anyio.current_time() + _WRITTEN_SECONDS
    while True:
        # 先翻历史，再看槽位：翻不了时守卫在这里说出原因。两次之间它结束、又被覆盖了，手上这一份还说它在跑，再读一轮，
        # 历史里就有它留下的那几样。
        entries = cast("list[Mapping[str, Any]]", await handle.history(number, number))
        state = (await handle.snapshot()).to_dict()
        if state["cell"] is not None and state["cell"]["number"] == number:
            return redrawn(state, datetime.now(UTC))
        if not entries:
            return None
        (entry,) = entries
        settled = entry["output"] is not None and entry["status"] not in ("queued", "running")
        if settled or entry["ticket"] is None or anyio.current_time() >= deadline:
            return redrawn({"cell": entry, "notices": entry["notices"]}, datetime.now(UTC))
        await anyio.sleep(0.05)


@_points_the_way
async def look(
    handle: ObjectHandle[Any],
    source: str,
    *,
    full_output: bool = False,
    done_within: float | None = None,
    longest_quiet: float | None = None,
) -> Wakeup:
    """看一眼：在 kernel 的子壳里执行一段，等它看完，交回醒来那一页。

    看一眼是拿回控制权以后的事：一格的闹钟先响，你回来了，它还占着主壳，或者卡住了。与那一格交在同一条消息里看不到它跑着的
    样子：一条消息里的调用全部回来你才读得到，Claude Code 还一个接一个地执行，这一眼等那一格跑完才去看。跑着的时候还要做别的事，
    把长活登记成监视（见 ``cell``）。

    这时还想查个变量、看看那一格走到哪、调试一下，就看一眼：它在子壳里执行，前台忙着也进得去；看完不进历史，不占格号，
    也不改 ``_``::

        Out[12].splitlines()[-40:]                            # 第 12 格输出的最后 40 行
        [line for line in Out[12].splitlines() if "FAILED" in line]
        progress                                                  # 前台那一格一边跑一边写的变量

    旧格子里的一张图：把 ``Out.raw(12)`` 里的那一项作为最后一个表达式，它就再交回一次。要停一个监视，在这里写
    ``watches["名字"].cancel()``；前台在 ``run()`` 里等的作业卡住了，在这里写 ``shellwork.jobs[-1].cancel()``，作业整组收掉，``run()``
    看到它结束就返回，名字照常赋上：前台忙着时，看一眼是能去取消它们的地方。``Out.raw(12)`` 是那一格按先后的一串，字是 ``str``，
    图是会显示自己的对象；先找出图在第几项，再取那一项::

        [i for i, part in enumerate(Out.raw(12)) if not isinstance(part, str)]   # 例如 [1, 3]：第二张图是第 3 项
        Out.raw(12)[3]

    正在跑的那一格，``Out[n]`` 读到的是它此刻攒下的输出。``obj?``、``help(obj)`` 照常反射。

    一眼是瞬时的：一次只看一眼，上一眼没看完时再看会被拒收，原因写着正在看哪一眼。要跑得久的，交一格或登记成监视。

    第一行可以是格子头，选项与两个预估同 ``cell``；不认 ``--watch``：监视从格子里登记，要等它，交一格或 ``wait``。

    :param handle: 看哪台：``Kernels.get``、``Kernels.create`` 交回的句柄。格子头也写了 ``--kernel`` 时，两处要指同一台，
        不一样就拒收。
    :param source: 要执行的一段，第一行可以是格子头。
    :param full_output: 同 ``--full-output``。
    :param done_within: 同 ``--done-within``。
    :param longest_quiet: 同 ``--longest-quiet``。这两项给了就用给的，没给的取格子头。
    :returns: 醒来那一页（``Wakeup``）：这一眼的字是 ``output``，其余反射它。
    :raises CommandUnavailableError: 此刻不能看，例如上一眼还没看完；消息写着为什么。
    :raises ValueError: 格子头写错、写了 ``--watch``，或 ``--kernel`` 指的是另一台。
    """

    request = _Request(handle, lines=len(source.splitlines()))
    try:
        return request.woke(
            await _look(handle, source, request, full_output=full_output, done_within=done_within, longest_quiet=longest_quiet)
        )
    except BaseException as error:
        request.failed(error)
        raise
    finally:
        logs.event(_log, "look.request", **request.fields())


async def _look(
    handle: ObjectHandle[Any],
    source: str,
    request: _Request,
    *,
    full_output: bool,
    done_within: float | None,
    longest_quiet: float | None,
) -> Wakeup:
    said = header.read(source, "look")
    expected = Estimates.of(done_within, longest_quiet, said)
    request.said(expected, full_output=(full_output or said.full_output) or None)
    since = datetime.now(UTC)
    ticket = request.ticket(await handle.look(source, full_output=full_output))
    # 有话到了不叫醒看一眼的人：毫秒的事，晾不着谁；看的常是别人的 kernel，读走的会是写给别人的信。
    woke = await _wait(handle, glance_finished(ticket), watches=(), expected=expected, on=glance_part, since=since, hears_calls=False)
    return replace(woke, slot="glance", ticket=ticket)


class _Request:
    """一次请求的结局（:ref:`日志：发生过什么，写给看守的人与复盘的人` 的“每一次请求一行结局”）：入口在 ``finally`` 里把它写成一行。

    预估的生效值与写没写只有观察者全知道（守护者收到的只是生效值），所以与结局写在同一行：复盘数得出“预估准不准”。
    """

    def __init__(self, handle: ObjectHandle[Any], **fields: object) -> None:
        self._began = clocks.read()
        # 别的进程里的观察者（IPython 里的 loommux、Kernels）走的是对象协议；守护者里的由门放进上下文。
        self._fields: dict[str, object] = {"kernel": handle.descriptor.object_id, "door": logs.DOOR.get() or "protocol", **fields}

    def said(self, expected: Estimates, **fields: object) -> None:
        # 写没写也记下：生效值里的 10 秒分不出是写的还是默认的，复盘只数写下的预估（loommux#054 的口径）。
        written = sorted(expected.written) or None
        self._fields |= {"done_within": expected.done_within, "longest_quiet": expected.longest_quiet, "written": written, **fields}

    def ticket(self, ticket: object) -> str:
        self._fields["ticket"] = str(ticket)
        return str(ticket)

    def woke(self, woke: Wakeup) -> Wakeup:
        self._fields["outcome"] = woke.reason
        return woke

    def failed(self, error: BaseException) -> None:
        self._fields |= _outcome(error)

    def fields(self) -> dict[str, Any]:
        # 等的人停在这里多久，自己量：观察者可能在别的进程里，手边没有守护者记着的睡眠（:ref:`每一件事的三样时间`）。
        now = clocks.read()
        return {
            **self._fields,
            "started": logs.moment(self._began.wall),
            "seconds": round(now.ticks - self._began.ticks, 3),
            "asleep": clocks.asleep_between(self._began, now) or None,
        }


def _outcome(error: BaseException) -> dict[str, object]:
    """请求没有醒来就结束时的结局：被拒（带代码）、等的人走开，或别的错交回了调用方。"""

    match error:
        case CommandUnavailableError():
            return {"outcome": "refused", **refusals.refused(error.reason)}
        case header.HeaderError():
            return {"outcome": "refused", "reason": "header_syntax"}
        case header.KernelMismatchError():
            return {"outcome": "refused", "reason": "header_kernel"}
        case ObjectNotFoundError():
            return {"outcome": "refused", "reason": "missing"}
        # 读的人断开（路由取消这次等待）、MCP 取消、IPython 里 Ctrl+C：格子照常跑，那一页没人拿到。
        case KeyboardInterrupt():
            return {"outcome": "abandoned"}
        case _ if isinstance(error, anyio.get_cancelled_exc_class()):
            return {"outcome": "abandoned"}
        case _:
            return {"outcome": "failed"}


def refused_at_door(kind: Literal["cell", "look", "wait"], kernel: str | None, reason: str, door: str) -> None:
    """门在交给观察者之前就拒了（没有这个 kernel、MCP 会话没有默认、格子头写错）：照样记一行这一类请求的结局。"""

    match kind:
        case "cell":
            logs.event(_log, "cell.request", kernel=kernel, door=door, outcome="refused", reason=reason)
        case "look":
            logs.event(_log, "look.request", kernel=kernel, door=door, outcome="refused", reason=reason)
        case "wait":
            logs.event(_log, "wait.request", kernel=kernel, door=door, outcome="refused", reason=reason)
