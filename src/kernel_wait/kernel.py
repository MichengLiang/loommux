"""kernel 对象：一个 kernel 的此刻，以及几个立即返回的按钮。

对象身份就是 kernel 的名字。状态只放大家此刻要看的东西：进程的状态、最近一格、这一格的输出、各个监视、环境说的话；
历史在 kernel 自己的 ``In`` 与 ``Out`` 里（``docs/design.rst`` 的"各归其位"）。命令都是短事务：只改状态、立即返回；
监督看已经提交的状态，在事务外拉起、执行、重启与回收，再经私有入口把结论提交回来（``docs/design.rst`` 的
"监督看已经提交的状态"）。
"""

from __future__ import annotations

import contextlib
import os
import re
import signal
from typing import Annotated, Literal, TypedDict

from annotated_types import Ge, MinLen
from hypermorph import (
    Description,
    Language,
    LiveObject,
    Multiline,
    Title,
    Unit,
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

# 输出（最近一格的、每个监视的）在守护者内存里的上界，以字计（docs/design.rst 的“kernel 对象只放此刻”）：内存、新观察者
# 的快照与检查器每次追加的整段重拆都随字数长，只用回车重写的进度条又没有换行。10 万字让页面一次重拆在一帧左右（实测约
# 0.13 ms/KB）。超过时一次裁到一半：字符串没有“裁掉头部”的操作，裁一次就是整段 replace；每次裁到上界的 f 倍时，送给
# 观察者的额外字节约是输入的 f/(1-f) 倍，裁一半是 1 倍，每次都裁就是十几倍。
OUTPUT_MAX_CHARACTERS = 100_000
OUTPUT_KEPT_CHARACTERS = OUTPUT_MAX_CHARACTERS // 2
_LINE_START = re.compile(r"\r?\n|\r")


def _windowed(text: str) -> tuple[str, int]:
    """输出超过上界时只留尾巴，交回（留下的, 裁掉的字数）。

    裁口对齐到应裁位置之后的第一个行首（换行或回车之后）：转义码不跨行，裁在行首就不留半截转义。只在留下部分的头
    四分之一里找：最后一行本身很长时，不能为了对齐把最新的一段整个裁没；找不到就照字裁。
    """

    if len(text) <= OUTPUT_MAX_CHARACTERS:
        return text, 0
    cut = len(text) - OUTPUT_KEPT_CHARACTERS
    if (line_end := _LINE_START.search(text, cut, cut + OUTPUT_KEPT_CHARACTERS // 4)) is not None:
        cut = line_end.end()
    return text[cut:], cut


class Cell(TypedDict):
    ticket: Annotated[str, Title("票号")]
    source: Annotated[str, Title("代码"), Language("python")]
    status: Annotated[CellStatus, Title("状态")]
    error: Annotated[str | None, Title("错误")]


# 没留下的字数与输出分开记：守护者的话不混进程序的输出。
type Dropped = Annotated[int, Title("前面没留下的"), Unit("字"), Ge(0)]


class Watch(TypedDict):
    status: Annotated[WatchStatus, Title("状态")]
    output: Annotated[str, Title("输出"), Language("ansi")]
    output_dropped: Dropped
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
    # 终端输出：程序自己写的颜色原样留着，检查器照它画，Wakeup 的显示剥成看得见的字（docs/design.rst）。
    output: Annotated[
        str, Title("输出"), Description("最近一格的输出，按到达顺序，至多 10 万字"), UpdateMode("append"), Language("ansi")
    ] = ""
    output_dropped: Dropped = 0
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
        # 这一格过了上界、没有留下的环境的话有几条。
        self._unkept = 0

    @modifies("cell", "output", "output_dropped", "notices", "status")
    def submit(self, source: Annotated[str, MinLen(1), Title("代码"), Language("python")]) -> str:
        """交一格。

        这一格成为最近一格，输出与环境的话清空，kernel 进入执行中；它结束时回到空闲。

        :param source: 这一格的代码。
        :returns: 这一格的票号，例如 ``cell-3``。
        """

        self._cells += 1
        ticket = f"cell-{self._cells}"
        self.cell = Cell(ticket=ticket, source=source, status="queued", error=None)
        self.output = ""
        self.output_dropped = 0
        self.notices = []
        self._unkept = 0
        self.status = "busy"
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

    @irreversible
    @modifies("status")
    def recycle(self) -> None:
        """回收 kernel。

        停下进程，这个对象随之结束。
        """

        self.status = "stopping"

    @guard(submit)
    def _accepting(self) -> str | None:
        match self.status:
            case "idle":
                return None
            case "busy":
                return f"正在执行 {self._ticket()}，等它结束再交"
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
        """读者的入口：把一个事件落到此刻的状态上。旧一生的事件、属于已被覆盖的格子的事件丢掉。"""

        if launch != self.launch:
            return
        match event:
            case CellRunning(ticket):
                if (cell := self._current(ticket)) is not None and cell["status"] == "queued":
                    cell["status"] = "running"
            case CellOutput(ticket, text):
                if self._current(ticket) is not None:
                    self.output, dropped = _windowed(self.output + text)
                    self.output_dropped += dropped
            case CellFinished(ticket, status, error):
                if (cell := self._current(ticket)) is not None and cell["status"] in _UNFINISHED:
                    cell["status"] = status
                    cell["error"] = error
                    if self.status == "busy":
                        self.status = "idle"
            case WatchStarted(name):
                self.watches[name] = Watch(status="running", output="", output_dropped=0, error=None)
            case WatchOutput(name, text):
                if (watch := self.watches.get(name)) is not None:
                    kept, dropped = _windowed(watch["output"] + text)
                    if dropped == 0:
                        # 嵌在映射里的字符串声明不了 UpdateMode：普通赋值会推导成整段 replace，没裁时明说是追加。
                        self.state.append(("watches", name, "output"), text)
                    else:
                        watch["output"] = kept
                        watch["output_dropped"] += dropped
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
        if self.cell is not None and self.cell["status"] in _UNFINISHED:
            self.cell["status"] = "lost"
        for watch in self.watches.values():
            if watch["status"] == "running":
                watch["status"] = "lost"

    def _current(self, ticket: str) -> Cell | None:
        return self.cell if self.cell is not None and self.cell["ticket"] == ticket else None

    def _ticket(self) -> str:
        return "一格" if self.cell is None else self.cell["ticket"]
