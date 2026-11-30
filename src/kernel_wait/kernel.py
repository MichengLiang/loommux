"""kernel 对象：一个 kernel 的此刻，以及几个立即返回的按钮。

对象身份就是 kernel 的名字。状态只放大家此刻要看的东西：进程的状态、最近一格与它的输出、最近一眼与它的输出、各个监视、环境说的话；
历史在这一生的历史库里（``docs/explanation/design.rst`` 的“这一生的历史”）。命令都是短事务：只改状态、立即返回；
监督看已经提交的状态，在事务外拉起、执行、重启与回收，再经私有入口把结论提交回来（``docs/explanation/design.rst`` 的
"监督看已经提交的状态"）。
"""

from __future__ import annotations

import contextlib
import os
import re
import signal
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Annotated, Literal, TypedDict

from annotated_types import Ge, MinLen
from hypermorph import (
    Description,
    Language,
    LiveObject,
    Multiline,
    ObjectLife,
    Title,
    UpdateMode,
    ValueDescriptions,
    ValueTitles,
    guard,
    irreversible,
    modifies,
    state_field,
)
from IPython.core.history import HistoryAccessor

from kernel_wait import delivery, header
from kernel_wait.events import CellFinished, CellOutput, CellRunning, Event, Notice, WatchFinished, WatchOutput, WatchStarted

# 取值的标题与解释是检查器、help 与远程描述里给人读的话（docs/explanation/design.rst 的"在声明处说话"）；取值本身仍是程序照着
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

# 说话处的一行（traceback 样式）：没登记的说话者按它最里面那一帧的文件与函数认，同一个钩子换一行说话仍是它。
_FRAME = re.compile(r'File "(.*)", line \d+, in (.*)')

type Speaker = tuple[str, str]
"""一个说话者的认法：登记的名字，或说话处的文件与函数。"""


def wall_clock() -> datetime:
    """此刻的墙上时间，带本地时区。最后操作与看板的读数用同一个钟（``docs/explanation/design.rst`` 的“最后操作与回收”）。"""

    return datetime.now().astimezone()


class OperatedSinceError(ValueError):
    """回收时带上的 ``seen`` 已经不是这个 kernel 的最后操作：调用的一方看到以后，又有人操作过它。"""


@dataclass
class _Said:
    """一个说话者在这一格说了多少；越过上界以后，报告照越线的那一句写。"""

    budget: int
    tokens: int = 0
    crossing: Notice | None = None


class Cell(TypedDict):
    ticket: Annotated[str, Title("票号")]
    number: Annotated[int | None, Title("格子号"), Description("In[n] 的 n：IPython 在这一生里数的，开始执行时记下；一眼没有")]
    source: Annotated[str, Title("代码"), Language("python")]
    status: Annotated[CellStatus, Title("状态")]
    error: Annotated[str | None, Title("错误")]
    full_output: Annotated[
        bool,
        Title("完整输出"),
        Description("交的时候说了要一次读完：醒来的那一页整段交付它的输出，不受 8,192 token 的上限"),
    ]
    # 时刻取自 kernel 打在消息头里的 date，耗时由它们算（docs/explanation/design.rst 的“醒来那一页：一行元信息，下面原样”）。
    started: Annotated[datetime | None, Title("开始"), Description("kernel 开始执行这一格的时刻；还没开始、没有执行时为空")]
    finished: Annotated[datetime | None, Title("结束"), Description("kernel 结束这一格的时刻；丢了时是守护者记下它丢了的那一刻")]


class Watch(TypedDict):
    status: Annotated[WatchStatus, Title("状态")]
    # 监视的输出与最近一格的一样只在末尾长：声明追加，嵌在 watches 里也只交新长出来的一段。
    output: Annotated[str, Title("输出"), UpdateMode("append"), Language("ansi")]
    error: Annotated[str | None, Title("错误")]
    ticket: Annotated[
        str | None,
        Title("登记它的格子"),
        Description("登记它的那一格的票号；开机文件里登记的、认不出的为空。格子头的 --watch 只等这一格登记的那一个"),
    ]
    full_output: Annotated[
        bool,
        Title("完整输出"),
        Description("登记时说了要一次读完：醒来的那一页整段交付它的输出，不受 8,192 token 的上限"),
    ]
    started: Annotated[datetime | None, Title("开始"), Description("登记的时刻")]
    finished: Annotated[datetime | None, Title("结束"), Description("结束的时刻；还在运行时为空，丢了时是守护者记下它丢了的那一刻")]


class Entry(TypedDict):
    """这一生的历史里的一格。"""

    number: Annotated[int, Title("格子号"), Description("In[n] 的 n")]
    ticket: Annotated[str | None, Title("票号"), Description("这一格的票号；认不出时为空")]
    source: Annotated[str, Title("代码"), Language("python")]
    output: Annotated[
        str | None,
        Title("输出"),
        Description("完整输出；还没写进历史时为空：这一格正在跑，或进程死在这一格"),
        Language("ansi"),
    ]


class Kernel(LiveObject):
    """一个 kernel 的此刻。格子只启动：登记监视的格子很快结束，等待发生在观察者那一侧。"""

    public_errors = (OperatedSinceError,)

    status: Annotated[KernelStatus, Title("状态")] = "starting"
    cwd: Annotated[str, Title("工作目录")] = ""
    pid: Annotated[int | None, Title("进程号")] = None
    # 监督读的投影不变时不产出：连按两次重启，两次的“重启中”一模一样，带上次数才认得出第二次；结论与事件也凭它认出
    # 自己是不是旧一生的。
    launch: Annotated[int, Title("第几次拉起"), Description("申请时为 1，每次重启加一"), Ge(1)] = 1
    # 只记使用者主动做的事（loommux 租约的 requested_at 口径）：kernel 自己的输出、格子跑完、监视结束都不算，看也不算；
    # 回收器按它判到期，回收时带上它核对（docs/explanation/design.rst 的“最后操作与回收”）。
    touched: Annotated[
        datetime,
        Title("最后操作"),
        Description("申请、交一格、看一眼、中断、重启、回收的时刻，取最近的一次；看、翻历史与 kernel 自己的动静不算"),
    ] = state_field(default_factory=wall_clock)
    cell: Annotated[Cell | None, Title("最近一格"), Description("新一格交进来时覆盖")] = None
    # 终端输出：程序自己写的颜色原样留着，检查器照它画，Wakeup 的显示剥成看得见的字（docs/explanation/design.rst）。这一格没跑完，
    # 它打印的都是此刻，不裁（docs/explanation/design.rst 的“kernel 对象只放此刻”）。
    output: Annotated[str, Title("输出"), Description("最近一格的输出，按到达顺序，整段"), UpdateMode("append"), Language("ansi")] = ""
    # 最近一眼：走这一生的子壳、不进历史的一次执行，与最近一格并排，下一眼来了覆盖（docs/explanation/design.rst 的“看一眼”）。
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
        Description("开机文件装进 kernel 的环境对使用者说的话；一个说话者每格至多 8,192 token，越过时它的话换成一条报告"),
        UpdateMode("collection"),
    ] = state_field(default_factory=list)
    error: Annotated[str | None, Title("进程的问题"), Description("进程为什么没能启动，或为什么不在了")] = None

    def __init__(self, *, name: str, cwd: str, parent: ObjectLife | None = None) -> None:
        # 自己在目录里的身份：Hypermorph 的对象不知道自己被打开在哪个 ID 下，守护者申请时交给它。格子头的 --kernel 核对的
        # 就是它，经过这个对象的每扇门都在这里挡住“写着交给另一台”的一格（docs/explanation/design.rst 的“格子头”）。
        self._name = name
        self.cwd = cwd
        # 子 kernel 的父 kernel 是哪一生：名字说出属于哪一组，说不出是哪一次。守护者看目录时，这一生不在了就连带回收它，
        # 同名再开的新父 kernel 不认旧的孩子（docs/explanation/design.rst 的“一组 kernel”）。不进状态：它是守护者的接线。
        self._parent = parent
        # 这个对象发出过几格；票号按它编。事务回滚不退回它，最多跳过一个号。
        self._cells = 0
        # 看过几眼；一眼的票号另起一个序列，与格子的分得开。
        self._looks = 0
        # 环境的话的账（docs/explanation/design.rst 的“环境的话：信封、上界与来源”）：每个说话者在这一格说了多少；notices 里每一条
        # 是谁说的，与 notices 一一对应。上界按格计，交新的一格时清空。
        self._said: dict[Speaker, _Said] = {}
        self._speakers: list[Speaker] = []
        # 这一生里每张开始执行过的票是第几格。票号是这个对象数的，格子号是 kernel 里的 IPython 数的，两半在读者那里
        # 碰头（docs/explanation/design.rst 的“这一生的历史”）；翻历史凭票号找格子号要用它。格子号随这一生重数，重启时清空。
        self._numbers: dict[str, int] = {}
        # 这一生的历史库：监督在这一生就绪时交来。路径由监督在事务外建的目录定，所以不在打开对象时给。
        self._history: Path | None = None

    @modifies("cell", "output", "notices", "status", "touched")
    def submit(
        self,
        source: Annotated[str, MinLen(1), Title("代码"), Language("python")],
        full_output: Annotated[bool, Title("完整输出")] = False,
    ) -> str:
        """交一格。

        这一格成为最近一格，输出与环境的话清空，kernel 进入执行中；它结束时回到空闲。

        第一行可以是格子头（``%%kernel_wait``）：这里读它的 ``--full-output``，原文连同格子头交给 kernel，在那里化掉；
        ``--kernel`` 写了另一台就拒收；等待的说法是观察者的，这里不读。

        :param source: 这一格的代码。
        :param full_output: 要一次读完：醒来的那一页整段交付这一格的输出，不受 8,192 token 的上限。输出本身总是原样
            留在状态与历史里，这里说的只是交付。与格子头的 ``--full-output`` 哪一处说了都算。
        :returns: 这一格的票号，例如 ``cell-3``。
        :raises ValueError: 格子头的语法不对，或它的 ``--kernel`` 指的是另一台；这一格不交。
        """

        said = header.read(source)
        header.same_kernel(said, self._name, named_by="这一格交到的 kernel ")
        full_output = full_output or said.full_output
        self._cells += 1
        ticket = f"cell-{self._cells}"
        self.cell = Cell(
            ticket=ticket, number=None, source=source, status="queued", error=None, full_output=full_output, started=None, finished=None
        )
        self.output = ""
        self.notices = []
        self._said = {}
        self._speakers = []
        self.status = "busy"
        self.touched = wall_clock()
        return ticket

    @modifies("glance", "glance_output", "touched")
    def look(
        self,
        source: Annotated[str, MinLen(1), Title("代码"), Language("python")],
        full_output: Annotated[bool, Title("完整输出")] = False,
    ) -> str:
        """看一眼。

        这段代码在这一生的子壳里执行：不进历史，不推进执行计数，``_`` 不变，最后一行的值照常显示；前台正忙着照样能看。
        这一眼成为最近一眼，它的输出清空。中断打不断它，卡住时只能重启。

        :param source: 要看的代码，例如 ``progress`` 或 ``%who``。
        :param full_output: 要一次读完，同 ``submit``；格子头同样读，``--kernel`` 同样核对。
        :returns: 这一眼的票号，例如 ``look-2``。
        :raises ValueError: 格子头的语法不对，或写了 ``--watch``：一眼在子壳的线程里执行，监视住在主线程的事件循环上，
            不从一眼里登记；或它的 ``--kernel`` 指的是另一台。这一眼不交。
        """

        said = header.read(source, "look")
        header.same_kernel(said, self._name, named_by="这一眼交到的 kernel ")
        full_output = full_output or said.full_output
        self._looks += 1
        ticket = f"look-{self._looks}"
        self.glance = Cell(
            ticket=ticket, number=None, source=source, status="queued", error=None, full_output=full_output, started=None, finished=None
        )
        self.glance_output = ""
        self.touched = wall_clock()
        return ticket

    @modifies()
    def history(
        self,
        first: Annotated[int, Ge(1), Title("从第几格")] = 1,
        last: Annotated[int, Ge(1), Title("到第几格")] | None = None,
        *,
        ticket: Annotated[str | None, Title("票号")] = None,
    ) -> list[Entry]:
        """翻这一生的历史。

        按格子号从 ``first`` 到 ``last``（含两端；``last`` 省略时到最后一格）交回每一格的输入与完整输出；给了 ``ticket``
        时只交回那一格，这张票在这一生里没有开始执行过（被中止、丢失、属于上一生，或是一眼）时交回空列表。守护者在
        kernel 外面读这一生的历史库，不经过格子：kernel 忙着、卡住、进程已经退出时都照样交回。结果只交给调用的一方。

        :param first: 从第几格起。
        :param last: 到第几格止，含这一格。
        :param ticket: 只翻这张票的那一格；给了它就不再给 ``first`` 与 ``last``。
        :returns: 按格子号排的每一格。
        :raises ValueError: 同时给了 ``ticket`` 与 ``first`` 或 ``last``。
        """

        if ticket is not None:
            if first != 1 or last is not None:
                raise ValueError("给了 ticket 就只翻那一格，不再给 first 与 last")
            if (number := self._numbers.get(ticket)) is None:
                return []
            first = last = number
        # 守卫保证这一生已经就绪，监督交来了历史库；不存在时不能交给 HistoryAccessor，它会建一个空库。
        assert self._history is not None
        if not self._history.exists():
            return []
        tickets = {number: ticket for ticket, number in self._numbers.items()}
        with HistoryAccessor(hist_file=str(self._history)) as accessor:
            # 一生一个库，会话只有一个；仍取最后一个，不写死它的号。
            if (session := accessor.get_last_session_id()) is None:
                return []
            rows = accessor.get_range(session, first, None if last is None else last + 1, raw=True, output=True)
            entries = [
                Entry(number=line, ticket=tickets.get(line), source=source, output=output)
                for _, line, (source, output) in rows  # pyright: ignore[reportGeneralTypeIssues] -- output=True 时是三元组
            ]
        return sorted(entries, key=lambda entry: entry["number"])

    @modifies("touched")
    def interrupt(self) -> None:
        """中断正在执行的格子。

        只对 kernel 进程发 SIGINT，不发给它的进程组：结束的是前台格子，监视与它们起的子进程照常运行；进程恰好已经不在时
        什么都不做。
        """

        # 它只写下最后操作，不改监督看的任何一项，所以信号就在这里发，不经过监督（docs/explanation/design.rst 的“监督看已经
        # 提交的状态”）。事务若回滚，丢的只是这一条记录，信号本身是真发出去了的。守卫保证这一格正在执行，进程号就在。
        assert self.pid is not None
        self.touched = wall_clock()
        # 不对进程组发：组里混着监视起的子进程，执行格子期间起的那些收到 SIGINT 就会退出。前台在 kernel 里面才分得清
        # （docs/explanation/design.rst 的“中断只打前台”）。
        # 进程恰好已经退出：没有要中断的，它退出的结论由监督交回。
        with contextlib.suppress(ProcessLookupError):
            os.kill(self.pid, signal.SIGINT)

    @irreversible
    @modifies("status", "launch", "touched")
    def restart(self) -> None:
        """重启 kernel。

        旧进程里的变量与监视随它消失，还没结束的格子与监视记为 lost；开机文件再执行一遍。
        """

        self.status = "restarting"
        self.launch += 1
        self.touched = wall_clock()
        self._numbers.clear()

    @irreversible
    @modifies("status", "touched", "cell", "glance", "watches")
    def recycle(
        self,
        seen: Annotated[
            datetime | None,
            Title("看到的最后操作"),
            Description("留空就是无条件回收；填看板或卡片上写着的最后操作，那以后有人用过它就不收"),
        ] = None,
    ) -> None:
        """回收 kernel。

        停下进程，这个对象随之结束。

        :param seen: 调用的一方看到的最后操作。给了它而这个 kernel 在那以后又被操作过时，不回收：页面上的回收（卡片与
            批量）与自动回收看到的是片刻之前的样子，这期间有人用过它，就不该收。不给就是无条件回收。
        :raises OperatedSinceError: ``seen`` 已经不是最后操作；什么都不改。
        """

        # 结论带上它看的是哪一份，由领域在锁里核对（Hypermorph#112；docs/explanation/design.rst 的“最后操作与回收”）。
        if seen is not None and seen != self.touched:
            raise OperatedSinceError(f"这个 kernel 在你看到以后又被操作过（最后操作 {self.touched.astimezone():%H:%M:%S}），没有回收")
        self.status = "stopping"
        self.touched = now = wall_clock()
        # 回收是结束这一生的决定：没跑完的当场记为丢了。等着它们的人立即醒来，对象最后的状态里也不留一格“执行中”。
        self._lose(now)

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

    @guard(history)
    def _browsable(self) -> str | None:
        # 进程自己退出（dead）以后照样能翻：这一生的历史留到重启或回收。
        match self.status:
            case "starting":
                return "kernel 还在启动"
            case "restarting":
                return "kernel 正在重启"
            case "stopping":
                return "kernel 正在回收"
            case "failed":
                return "kernel 没能启动：restart 或 recycle"
            case _:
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
            case CellRunning():
                self._running(event)
            case CellOutput(ticket, text):
                if self._current(ticket) is not None:
                    self.output += text
                elif self._glancing(ticket) is not None:
                    self.glance_output += text
            case CellFinished():
                self._finished(event)
            case WatchStarted() | WatchOutput() | WatchFinished():
                self._watch_event(event)
            case Notice():
                self._hear(event)

    def _running(self, event: CellRunning) -> None:
        if (cell := self._slot(event.ticket)) is not None and cell["status"] == "queued":
            cell["status"] = "running"
            cell["started"] = event.at
        # 一眼不进历史：它带的号是下一格的（它不推进计数），不记。
        if (cell := self._current(event.ticket)) is not None:
            cell["number"] = event.number
            self._numbers[event.ticket] = event.number

    def _finished(self, event: CellFinished) -> None:
        if (cell := self._slot(event.ticket)) is None or cell["status"] not in _UNFINISHED:
            return
        cell["status"] = event.status
        cell["error"] = event.error
        cell["finished"] = event.at
        # 一眼看完不动 status：它与前台这一格无关。
        if self._current(event.ticket) is not None and self.status == "busy":
            self.status = "idle"

    def _watch_event(self, event: WatchStarted | WatchOutput | WatchFinished) -> None:
        match event:
            case WatchStarted(name, ticket, full_output, at):
                self.watches[name] = Watch(
                    status="running", output="", error=None, ticket=ticket, full_output=full_output, started=at, finished=None
                )
            case WatchOutput(name, text):
                if (watch := self.watches.get(name)) is not None:
                    watch["output"] += text
            case WatchFinished(name, status, error, at):
                if (watch := self.watches.get(name)) is not None and watch["status"] == "running":
                    watch["status"] = status
                    watch["error"] = error
                    watch["finished"] = at

    def _hear(self, notice: Notice) -> None:
        """留下环境的一句话，照它的说话者在这一格的上界（``docs/reference/spec.rst`` 的“环境的话的上界”）。

        越过上界的那一句到来时，这个说话者留下的话拿掉，在它第一句的位置换成一条报告；它之后再说的不留，报告里的数
        跟着长。
        """

        key = _speaker(notice)
        said = self._said.setdefault(key, _Said(budget=notice.budget or delivery.LIMIT))
        said.tokens += delivery.tokens(delivery.visible(notice.text))
        if said.crossing is not None:
            self.notices[self._speakers.index(key)] = _report(said.crossing, said.tokens, said.budget)
            return
        if said.tokens <= said.budget:
            self.notices.append(notice.text)
            self._speakers.append(key)
            return
        said.crossing = notice
        # 它第一句之前的都是别人的：拿掉它的话以后，那个位置的下标不变。
        first = self._speakers.index(key) if key in self._speakers else len(self._speakers)
        kept = [(text, speaker) for text, speaker in zip(self.notices, self._speakers, strict=True) if speaker != key]
        kept.insert(first, (_report(notice, said.tokens, said.budget), key))
        self.notices = [text for text, _ in kept]
        self._speakers = [speaker for _, speaker in kept]

    def _ready(self, launch: int, pid: int, history: Path) -> None:
        """进程启动或重启完成，这一生的历史库在 ``history``。重启前还没结束的格子与监视随旧进程消失。"""

        if launch != self.launch:
            return
        self._lose()
        self.pid = pid
        self._history = history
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

    def _lose(self, now: datetime | None = None) -> None:
        # 丢了没有消息可取时刻：进程已经不在，记守护者发现它的那一刻；回收时是按下回收的那一刻。
        now = wall_clock() if now is None else now
        for cell in (self.cell, self.glance):
            if cell is not None and cell["status"] in _UNFINISHED:
                cell["status"] = "lost"
                cell["finished"] = now
        for watch in self.watches.values():
            if watch["status"] == "running":
                watch["status"] = "lost"
                watch["finished"] = now

    def _current(self, ticket: str) -> Cell | None:
        return self.cell if self.cell is not None and self.cell["ticket"] == ticket else None

    def _glancing(self, ticket: str) -> Cell | None:
        return self.glance if self.glance is not None and self.glance["ticket"] == ticket else None

    def _slot(self, ticket: str) -> Cell | None:
        """票号此刻占着的槽位：最近一格或最近一眼；已被覆盖时为 None。"""
        return self._current(ticket) or self._glancing(ticket)

    def _ticket(self) -> str:
        return "一格" if self.cell is None else self.cell["ticket"]


def _speaker(notice: Notice) -> Speaker:
    """认出说话者：登记的名字；没登记时说话处最里面那一帧的文件与函数；两样都没有的，都算同一个认不出的。"""

    if notice.speaker is not None:
        return ("名字", notice.speaker)
    if not notice.spoke:
        return ("地方", "")
    innermost = notice.spoke[-1]
    return ("地方", f"{match[1]}:{match[2]}" if (match := _FRAME.fullmatch(innermost)) else innermost)


def _report(notice: Notice, tokens: int, budget: int) -> str:
    """说话者越过上界时留下的那一条：像 traceback 一样列出说话与登记的地方，读的人与写工具的人顺着它找得到。"""

    who = "没有登记的说话者" if notice.speaker is None else f"「{notice.speaker}」"
    whose = "默认" if notice.budget is None else "登记时给的"
    lines = [f"⚠ 环境的话越过上界：{who}在这一格说了 {tokens:,} token，上界 {budget:,}（{whose}）；它在这一格说的话没有留下。"]
    lines += ["说话的地方：", *(f"  {line}" for line in notice.spoke)] if notice.spoke else ["说话的地方：不知道"]
    if notice.registered:
        lines += ["登记的地方：", *(f"  {line}" for line in notice.registered)]
    return "\n".join(lines)
