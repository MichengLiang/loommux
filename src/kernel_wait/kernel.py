"""kernel 对象：一个 kernel 的此刻，以及几个立即返回的按钮。

对象身份就是 kernel 的名字。状态只放大家此刻要看的东西：进程的状态、最近一格与它的输出、最近一眼与它的输出、各个监视、环境说的话；
历史在这一生的历史库里（``docs/design.rst`` 的“这一生的历史”）。命令都是短事务：只改状态、立即返回；
监督看已经提交的状态，在事务外拉起、执行、重启与回收，再经私有入口把结论提交回来（``docs/design.rst`` 的
"监督看已经提交的状态"）。
"""

from __future__ import annotations

import contextlib
import os
import signal
from typing import Annotated, Literal, TypedDict

from annotated_types import Ge, MinLen
from hypermorph import (
    Description,
    Language,
    LiveObject,
    Multiline,
    Title,
    UpdateMode,
    ValueDescriptions,
    ValueTitles,
    guard,
    irreversible,
    modifies,
    state_field,
)

from kernel_wait.events import CellFinished, CellOutput, CellRunning, Event, Notice, WatchFinished, WatchOutput, WatchStarted

# 取值的标题与解释是检查器、help 与远程描述里给人读的话（docs/design.rst 的"在声明处说话"）；取值本身仍是程序照着
# 说话的那个词。
type KernelStatus = Annotated[
    Literal["starting", "idle", "busy", "restarting", "stopping", "dead", "failed"],
    ValueTitles(
        starting="启动中",
        idle="空闲",
        busy="执行中",
        restarting="重启中",
        stopping="回收中",
        dead="进程已退出",
        failed="没能启动",
    ),
    ValueDescriptions(
        starting="进程正在拉起",
        idle="可以交格子；监视可能在后台跑",
        busy="正在执行一格：从 submit 被接受起，到这一格结束",
        restarting="正在重启",
        stopping="正在回收；完成后对象离开目录",
        dead="进程自己退出了：崩溃、被杀或 os._exit",
        failed="进程没能启动，原因在“进程的问题”",
    ),
]
type CellStatus = Annotated[
    Literal["queued", "running", "ok", "error", "aborted", "lost"],
    ValueTitles(queued="排队", running="执行中", ok="成功", error="出错", aborted="中止", lost="丢失"),
    ValueDescriptions(
        queued="已接受，kernel 还没开始执行",
        aborted="kernel 的回执说它没有执行这一格",
        lost="进程重启或退出时这一格还没结束",
    ),
]
type WatchStatus = Annotated[
    Literal["running", "ok", "error", "cancelled", "lost"],
    ValueTitles(running="运行中", ok="成功", error="出错", cancelled="已取消", lost="丢失"),
    ValueDescriptions(
        running="在 kernel 的事件循环上跑",
        cancelled="被 cancel() 取消",
        lost="进程重启或退出时还在运行",
    ),
]
type WatchName = Annotated[str, Title("名字")]

_UNFINISHED = ("queued", "running")

# 环境的话总是完整地交到读的人眼前（Wakeup 的显示、检查器），不像输出那样只给尾巴；所以它自己有上界，一个说个不停
# 的环境撑不满醒来的那一页。上界与截法同 loommux 的 notice（notice.py）：同一条约定，同一种形状。
NOTICE_MAX_CHARACTERS = 500
NOTICES_PER_CELL = 10


class Cell(TypedDict):
    ticket: Annotated[str, Title("票号")]
    number: Annotated[int | None, Title("格子号"), Description("In[n] 的 n：IPython 在这一生里数的，开始执行时记下；一眼没有")]
    source: Annotated[str, Title("代码"), Language("python")]
    status: Annotated[CellStatus, Title("状态")]
    error: Annotated[str | None, Title("错误")]


class Watch(TypedDict):
    status: Annotated[WatchStatus, Title("状态")]
    # 监视的输出与最近一格的一样只在末尾长：声明追加，嵌在 watches 里也只交新长出来的一段。
    output: Annotated[str, Title("输出"), UpdateMode("append"), Language("ansi")]
    error: Annotated[str | None, Title("错误")]


class Kernel(LiveObject):
    """一个 kernel 的此刻。格子只启动：登记监视的格子很快结束，等待发生在观察者那一侧。"""

    status: Annotated[KernelStatus, Title("状态")] = "starting"
    cwd: Annotated[str, Title("工作目录")] = ""
    pid: Annotated[int | None, Title("进程号")] = None
    # 监督读的投影不变时不产出：连按两次重启，两次的“重启中”一模一样，带上次数才认得出第二次；结论与事件也凭它认出
    # 自己是不是旧一生的。
    launch: Annotated[int, Title("第几次拉起"), Description("申请时为 1，每次重启加一"), Ge(1)] = 1
    cell: Annotated[Cell | None, Title("最近一格"), Description("新一格交进来时覆盖")] = None
    # 终端输出：程序自己写的颜色原样留着，检查器照它画，Wakeup 的显示剥成看得见的字（docs/design.rst）。这一格没跑完，
    # 它打印的都是此刻，不裁（docs/design.rst 的“kernel 对象只放此刻”）。
    output: Annotated[
        str, Title("输出"), Description("最近一格的输出，按到达顺序，整段"), UpdateMode("append"), Language("ansi")
    ] = ""
    # 最近一眼：走这一生的子壳、不进历史的一次执行，与最近一格并排，下一眼来了覆盖（docs/design.rst 的“看一眼”）。
    glance: Annotated[Cell | None, Title("最近一眼"), Description("看一眼交进来时覆盖")] = None
    glance_output: Annotated[
        str, Title("这一眼的输出"), Description("最近一眼的输出，按到达顺序，整段"), UpdateMode("append"), Language("ansi")
    ] = ""
    watches: Annotated[
        dict[WatchName, Watch], Title("监视"), Description("每个名字一个槽，同名的新监视覆盖旧的"), UpdateMode("mapping")
    ] = state_field(default_factory=dict)
    notices: Annotated[
        list[Annotated[str, Multiline()]],
        Title("环境的话"),
        Description("开机文件装进 kernel 的环境对使用者说的话；每条至多 500 字，每格至多留 10 条"),
        UpdateMode("collection"),
    ] = state_field(default_factory=list)
    error: Annotated[str | None, Title("进程的问题"), Description("进程为什么没能启动，或为什么不在了")] = None

    def __init__(self, *, cwd: str) -> None:
        self.cwd = cwd
        # 这个对象发出过几格；票号按它编。事务回滚不退回它，最多跳过一个号。
        self._cells = 0
        # 看过几眼；一眼的票号另起一个序列，与格子的分得开。
        self._looks = 0
        # 这一格过了上界、没有留下的环境的话有几条。
        self._unkept = 0
        # 这一生里每张开始执行过的票是第几格。票号是这个对象数的，格子号是 kernel 里的 IPython 数的，两半在读者那里
        # 碰头（docs/design.rst 的“这一生的历史”）；翻历史凭票号找格子号要用它。格子号随这一生重数，重启时清空。
        self._numbers: dict[str, int] = {}

    @modifies("cell", "output", "notices", "status")
    def submit(self, source: Annotated[str, MinLen(1), Title("代码"), Language("python")]) -> str:
        """交一格。

        这一格成为最近一格，输出与环境的话清空，kernel 进入执行中；它结束时回到空闲。

        :param source: 这一格的代码。
        :returns: 这一格的票号，例如 ``cell-3``。
        """

        self._cells += 1
        ticket = f"cell-{self._cells}"
        self.cell = Cell(ticket=ticket, number=None, source=source, status="queued", error=None)
        self.output = ""
        self.notices = []
        self._unkept = 0
        self.status = "busy"
        return ticket

    @modifies("glance", "glance_output")
    def look(self, source: Annotated[str, MinLen(1), Title("代码"), Language("python")]) -> str:
        """看一眼。

        这段代码在这一生的子壳里执行：不进历史，不推进执行计数，``_`` 不变，最后一行的值照常显示；前台正忙着照样能看。
        这一眼成为最近一眼，它的输出清空。中断打不断它，卡住时只能重启。

        :param source: 要看的代码，例如 ``progress`` 或 ``%who``。
        :returns: 这一眼的票号，例如 ``look-2``。
        """

        self._looks += 1
        ticket = f"look-{self._looks}"
        self.glance = Cell(ticket=ticket, number=None, source=source, status="queued", error=None)
        self.glance_output = ""
        return ticket

    @modifies()
    def interrupt(self) -> None:
        """中断正在执行的格子。

        只对 kernel 进程发 SIGINT，不发给它的进程组：结束的是前台格子，监视与它们起的子进程照常运行；进程恰好已经不在时
        什么都不做。
        """

        # 不改状态的命令什么都不提交，没有要回滚的东西：信号就在这里发，不经过监督（docs/design.rst 的“监督看已经提交的
        # 状态”）。守卫保证这一格正在执行，进程号就在。
        assert self.pid is not None
        # 不对进程组发：组里混着监视起的子进程，执行格子期间起的那些收到 SIGINT 就会退出。前台在 kernel 里面才分得清
        # （docs/design.rst 的“中断只打前台”）。
        # 进程恰好已经退出：没有要中断的，它退出的结论由监督交回。
        with contextlib.suppress(ProcessLookupError):
            os.kill(self.pid, signal.SIGINT)

    @irreversible
    @modifies("status", "launch")
    def restart(self) -> None:
        """重启 kernel。

        旧进程里的变量与监视随它消失，还没结束的格子与监视记为 lost；开机文件再执行一遍。
        """

        self.status = "restarting"
        self.launch += 1
        self._numbers.clear()

    @irreversible
    @modifies("status")
    def recycle(self) -> None:
        """回收 kernel。

        停下进程，这个对象随之结束。
        """

        self.status = "stopping"

    @guard(submit)
    def _accepting(self) -> str | None:
        if self.status == "busy":
            return f"正在执行 {self._ticket()}，等它结束再交"
        return self._unreachable()

    @guard(look)
    def _lookable(self) -> str | None:
        # 前台忙不碍事：一眼走子壳。槽位只有一个，后来的一眼没有地方显示，与忙时拒收同一个道理。
        if self.glance is not None and self.glance["status"] in _UNFINISHED and self.status in ("idle", "busy"):
            return f"正在看 {self.glance['ticket']}，等它看完再看"
        return None if self.status == "busy" else self._unreachable()

    def _unreachable(self) -> str | None:
        """进程此刻接不了代码的原因；空闲时为 None。"""

        match self.status:
            case "idle" | "busy":
                return None
            case "starting":
                return "kernel 还在启动"
            case "restarting":
                return "kernel 正在重启"
            case "stopping":
                return "kernel 正在回收"
            case "dead":
                return "kernel 的进程已经退出：restart 或 recycle"
            case "failed":
                return "kernel 没能启动：restart 或 recycle"

    @guard(interrupt)
    def _interruptible(self) -> str | None:
        if self.status != "busy" or self.cell is None:
            return "没有正在执行的格子"
        if self.cell["status"] == "queued":
            # kernel 只在处理消息期间装上中断处理，平时忽略 SIGINT（ipykernel 7.4）：这之前发出的中断会落空。
            return f"{self.cell['ticket']} 还没开始执行：kernel 只在执行格子时接收中断"
        return None

    @guard(restart)
    def _restartable(self) -> str | None:
        match self.status:
            case "starting":
                return "kernel 还在启动"
            case "restarting":
                return "已经在重启"
            case "stopping":
                return "kernel 正在回收"
            case _:
                return None

    @guard(recycle)
    def _recyclable(self) -> str | None:
        return "已经在回收" if self.status == "stopping" else None

    def _accept(self, launch: int, event: Event) -> None:
        """读者的入口：把一个事件落到此刻的状态上。格子与一眼按票号落到各自的槽位；旧一生的事件、属于已被覆盖的格子
        或一眼的事件丢掉。"""

        if launch != self.launch:
            return
        match event:
            case CellRunning(ticket, number):
                if (cell := self._slot(ticket)) is not None and cell["status"] == "queued":
                    cell["status"] = "running"
                # 一眼不进历史：它带的号是下一格的（它不推进计数），不记。
                if (cell := self._current(ticket)) is not None:
                    cell["number"] = number
                    self._numbers[ticket] = number
            case CellOutput(ticket, text):
                if self._current(ticket) is not None:
                    self.output += text
                elif self._glancing(ticket) is not None:
                    self.glance_output += text
            case CellFinished(ticket, status, error):
                if (cell := self._slot(ticket)) is not None and cell["status"] in _UNFINISHED:
                    cell["status"] = status
                    cell["error"] = error
                    # 一眼看完不动 status：它与前台这一格无关。
                    if self._current(ticket) is not None and self.status == "busy":
                        self.status = "idle"
            case WatchStarted(name):
                self.watches[name] = Watch(status="running", output="", error=None)
            case WatchOutput(name, text):
                if (watch := self.watches.get(name)) is not None:
                    watch["output"] += text
            case WatchFinished(name, status, error):
                if (watch := self.watches.get(name)) is not None and watch["status"] == "running":
                    watch["status"] = status
                    watch["error"] = error
            case Notice(text):
                self._hear(text)

    def _hear(self, text: str) -> None:
        """留下环境的一句话：每条截到上界；留满以后不再留，最后一条说还有几条没留下。"""

        if len(self.notices) < NOTICES_PER_CELL:
            cut = text if len(text) <= NOTICE_MAX_CHARACTERS else f"{text[: NOTICE_MAX_CHARACTERS - 1]}…"
            self.notices.append(cut)
            return
        self._unkept += 1
        summary = f"还有 {self._unkept} 条没有留下"
        if len(self.notices) == NOTICES_PER_CELL:
            self.notices.append(summary)
        else:
            self.notices[-1] = summary

    def _ready(self, launch: int, pid: int) -> None:
        """进程启动或重启完成。重启前还没结束的格子与监视随旧进程消失。"""

        if launch != self.launch:
            return
        self._lose()
        self.pid = pid
        self.error = None
        if self.status != "stopping":
            self.status = "idle"

    def _failed(self, launch: int, reason: str) -> None:
        """进程没能启动。"""

        if launch != self.launch:
            return
        self._lose()
        self.pid = None
        self.error = reason
        if self.status != "stopping":
            self.status = "failed"

    def _died(self, launch: int, reason: str) -> None:
        """进程自己退出了：崩溃、被杀、``os._exit``。"""

        if launch != self.launch:
            return
        self._lose()
        self.pid = None
        self.error = reason
        self.status = "dead"

    def _lose(self) -> None:
        for cell in (self.cell, self.glance):
            if cell is not None and cell["status"] in _UNFINISHED:
                cell["status"] = "lost"
        for watch in self.watches.values():
            if watch["status"] == "running":
                watch["status"] = "lost"

    def _current(self, ticket: str) -> Cell | None:
        return self.cell if self.cell is not None and self.cell["ticket"] == ticket else None

    def _glancing(self, ticket: str) -> Cell | None:
        return self.glance if self.glance is not None and self.glance["ticket"] == ticket else None

    def _slot(self, ticket: str) -> Cell | None:
        """票号此刻占着的槽位：最近一格或最近一眼；已被覆盖时为 None。"""
        return self._current(ticket) or self._glancing(ticket)

    def _ticket(self) -> str:
        return "一格" if self.cell is None else self.cell["ticket"]
