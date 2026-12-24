"""kernel 对象：一个 kernel 的此刻，以及几个立即返回的按钮。

对象身份就是守护者发给它的号（:ref:`号与描述：号不变，描述可改`）。状态只放大家此刻要看的东西：描述、进程的状态、最近一格与它的输出、最近一眼与它的输出、各个监视、环境说的话；
历史在这一生的历史库里（:ref:`这一生的历史`）。命令都是短事务：只改状态、立即返回；
监督看已经提交的状态，在事务外拉起、执行、重启与回收，再经私有入口把结论提交回来（:ref:`监督看已经提交的状态`）。
输出是一串分段，字原样留着程序自己写的颜色，图是展示交来的整个 bundle；``Wakeup`` 的显示剥成看得见的字（:ref:`读者把 Jupyter 消息译成事件`、
:ref:`存：一串分段`）。

见 :ref:`最后操作与回收`、:ref:`kernel 对象只放此刻`、:ref:`看一眼：不走格子的一扇门`、:ref:`格子头：提交与等待写在一起`、:ref:`一组 kernel：号就是组，回收带走子树`、:ref:`中断只打前台`。
"""

from __future__ import annotations

import contextlib
import json
import logging
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Annotated, Any

from annotated_types import Ge, Gt, MinLen
from hypermorph import (
    Caller,
    Description,
    Language,
    LiveObject,
    Multiline,
    Title,
    UpdateMode,
    guard,
    irreversible,
    modifies,
    state_field,
)
from IPython.core.history import HistoryAccessor
from pydantic import StringConstraints

from loommux.contract import clocks, header, logs, segments
from loommux.contract.estimates import Estimates
from loommux.contract.events import (
    CellFinished,
    CellMoved,
    CellOutput,
    CellRunning,
    Event,
    Notice,
    WatchCancelling,
    WatchFinished,
    WatchMoved,
    WatchOutput,
    WatchReminded,
    WatchStarted,
    WorkingDirectory,
)
from loommux.contract.names import input_coordinate
from loommux.contract.refusals import LetterTooLongError, OperatedSinceError, refusal
from loommux.contract.sideband import Expectation
from loommux.keeper.kernel_object.notices import Ledger
from loommux.keeper.kernel_object.sleeps import Sleeps
from loommux.keeper.kernel_object.state import (
    Cell,
    Entry,
    HistoryCell,
    KernelDescription,
    KernelStatus,
    Line,
    Output,
    Watch,
    WatchName,
    Word,
    wall_clock,
)
from loommux.platforms.keeper import native

_UNFINISHED = ("queued", "running")

# 目录里一行代码至多这么多字：列表的一行放得下的还要少，一行压成几万字的代码不该整段进目录。
_HEAD_LIMIT = 120

_log = logging.getLogger(__name__)


def _seconds(item: Cell | Watch) -> float | None:
    """跑完的一格、一眼或一个监视，干活干了多少秒，日志里的写法；没开始（排队时就丢了、被中止）时没有。"""

    seconds = clocks.worked(item["started"], item["finished"], item["asleep"])
    return None if seconds is None else round(seconds, 3)


def _expectation(expected: Estimates) -> Expectation | None:
    """往 kernel 里说的两个预估（:ref:`期限往里说一层`）；一样也没说时为空。

    直接交格子、什么都没说的人没有拿闹钟等它，kernel 里的代码照没有宿主时那样等。只说了一样时，另一样取默认，同观察者。
    """

    if not expected.written:
        return None
    return Expectation(done_within=expected.done_within, longest_quiet=expected.longest_quiet)


def _stamp(at: datetime | None) -> datetime:
    """约定时刻的起点：kernel 打在那条消息上的时刻；不经过消息的事件（测试里直接构造的）用此刻。

    不用 ``wall_clock``：那是“最后操作”的钟，读 kernel 自己的动静不该拨动它。"""

    return datetime.now(UTC) if at is None else at


def _marked(number: int, cell: Cell | None) -> HistoryCell:
    """历史里的一格是哪一格、成没成、什么时候；``cell`` 为 None 是没有经守护者交的（一格里再执行的一格），这几样不替它编。"""

    if cell is None:
        return HistoryCell(number=number, ticket=None, status=None, started=None, finished=None, asleep=None)
    return HistoryCell(
        number=number,
        ticket=cell["ticket"],
        status=cell["status"],
        started=cell["started"],
        finished=cell["finished"],
        asleep=cell["asleep"],
    )


class Kernel(LiveObject):
    """一个 kernel 的此刻，与它的按钮：交一格、看一眼、翻历史、寄信、改描述、中断、重启、回收，按下都立即返回；等结果用 ``loommux`` 的 ``cell``、``look``、``wait``。"""

    public_errors = (LetterTooLongError, OperatedSinceError)

    # 没有默认：申请时必写（:ref:`号与描述：号不变，描述可改`）。
    description: KernelDescription
    status: Annotated[KernelStatus, Title("状态")] = "starting"
    cwd: Annotated[
        str,
        Title("工作目录"),
        Description("此刻的：%cd、os.chdir 都改它；就绪时与每一格、每一眼、每个监视结束时读一次"),
    ] = ""
    start_dir: Annotated[str, Title("起始目录"), Description("申请时定下的工作目录，每一生从这里开始，重启回到这里")] = ""
    pid: Annotated[int | None, Title("进程号")] = None
    # 版本属于这一生：每一生重新导入，两生之间环境里的包可能升级了。与 pid 一样，重启中仍是旧一生的。
    python: Annotated[str | None, Title("Python"), Description("这一生的 Python 版本；还没有一生就绪过时为空")] = None
    ipython: Annotated[str | None, Title("IPython"), Description("这一生的 IPython 版本；还没有一生就绪过时为空")] = None
    # 监督读的投影不变时不产出：连按两次重启，两次的“重启中”一模一样，带上次数才认得出第二次；结论与事件也凭它认出
    # 自己是不是旧一生的。
    launch: Annotated[int, Title("第几次拉起"), Description("申请时为 1，每次重启加一"), Ge(1)] = 1
    # 只记使用者主动做的事（loommux 0.4 租约的 requested_at 口径）：kernel 自己的输出、格子跑完、监视结束都不算，看也不算；
    # 回收器按它判到期，回收时带上它核对。
    touched: Annotated[
        datetime,
        Title("最后操作"),
        Description("申请、交一格、看一眼、改描述、中断、重启、回收的时刻，取最近的一次；观察、翻历史与 kernel 自己的动静不算"),
    ] = state_field(default_factory=wall_clock)
    cell: Annotated[Cell | None, Title("最近一格"), Description("新一格交进来时覆盖")] = None
    # 这一格没跑完，它打印的都是此刻，不裁。
    output: Annotated[Output, Title("输出"), Description("最近一格的输出，一串分段，按到达顺序，整段")] = state_field(default_factory=list)
    # 最近一眼：走这一生的子壳、不进历史的一次执行，与最近一格并排，下一眼来了覆盖。
    glance: Annotated[Cell | None, Title("最近一眼"), Description("看一眼交进来时覆盖")] = None
    glance_output: Annotated[Output, Title("这一眼的输出"), Description("最近一眼的输出，一串分段，按到达顺序，整段")] = state_field(
        default_factory=list
    )
    watches: Annotated[
        dict[WatchName, Watch],
        Title("监视"),
        Description(
            "每个名字一个槽，同名的新监视覆盖旧的。结束的归它结束时正在跑的那一格，没有格子在跑时结束的归下一格；那一格过去、再交进来一格时退场，"
            "结局还没送到的留下，归新交进来的那一格"
        ),
        UpdateMode("mapping"),
    ] = state_field(default_factory=dict)
    notices: Annotated[
        list[Word],
        Title("环境的话"),
        Description(
            "开机文件装进 kernel 的环境对使用者说的话，归最近一格：它跑着时说的，加上交它时从信箱送来的。"
            "一个说话者每格至多 8,192 token，叫醒人的与不叫的各算各的；越过时，那一种话换成一条报告"
        ),
        UpdateMode("collection"),
    ] = state_field(default_factory=list)
    mailbox: Annotated[
        list[Word],
        Title("信箱"),
        Description(
            "没有格子在跑时环境说的话，不归上一格；交下一格时整批成为它的环境的话，信箱清空。上界与环境的话同一条，送过去的算进那一格"
        ),
        UpdateMode("collection"),
    ] = state_field(default_factory=list)
    heard: Annotated[
        int,
        Title("读到第几句"),
        Description("环境的话与信箱里，号不大于它的都已经画在哪一页上；只升不降。号比它大、又叫醒的，叫醒正等着这台 kernel 的人"),
        Ge(0),
    ] = 0
    error: Annotated[str | None, Title("进程的问题"), Description("进程为什么没能启动，或为什么不在了")] = None

    def __init__(
        self,
        *,
        identity: str,
        cwd: str,
        description: str,
        describe: Callable[[str], str | None] = lambda _identity: None,
        sleeps: Sleeps | None = None,
    ) -> None:
        # 守护者交来的：这个号的 kernel 此刻在做什么，不是 kernel 时为 None。来信的署名用它，一个 kernel 对象读不到别的。
        self._describe = describe
        # 守护者交来的：电脑睡过的每一觉，各台 kernel 问的是同一本。
        self._sleeps = sleeps or Sleeps()
        # 自己在目录里的身份：Hypermorph 的对象不知道自己被打开在哪个 ID 下，守护者申请时交给它。格子头的 --kernel 核对的
        # 就是它，经过这个对象的每扇门都在这里挡住“写着交给另一台”的一格。
        self._id = identity
        self.description = description
        self.cwd = cwd
        self.start_dir = cwd
        # 这个对象发出过几格；票号按它编。事务回滚不退回它，最多跳过一个号。
        self._cells = 0
        # 看过几眼；一眼的票号另起一个序列，与格子的分得开。
        self._looks = 0
        # 听到过几句环境的话；每一句的号按它编，重启不归零。事务回滚不退回它，最多跳过一个号。
        self._words = 0
        # 环境的话的账，上界按格计。格子跑着时说的记进这一格的账；信箱里的另记一本，交下一格时它就是那一格的账：
        # 送过去的信算进那一格（loommux#021）。
        self._ledger = Ledger()
        self._between = Ledger()
        # 最近一次被中断的那一格的票号：中断它的人已经不要它了，欠着的那一页不用再提。
        self._interrupted: str | None = None
        # 这一生里被后来的格子覆盖了的各格，与它们各自的环境的话；最近一格还在槽位上，不在这里。历史库里只有输入与输出，
        # 票号、状态、时刻这几样从这里取（:ref:`每一格的状态与时刻：覆盖之前留下`）。格子号随这一生重数，重启时清空。
        self._covered: list[tuple[Cell, list[Word]]] = []
        # 这一生的历史库：监督在这一生就绪时交来，重启时放下；没有它就是还没有一生就绪。路径由监督在事务外建的目录定，
        # 所以不在打开对象时给。
        self._history: Path | None = None

    @modifies("cell", "output", "notices", "mailbox", "watches", "status", "touched")
    def submit(
        self,
        source: Annotated[str, MinLen(1), Title("代码"), Language("python")],
        full_output: Annotated[bool, Title("完整输出")] = False,
        done_within: Annotated[float | None, Gt(0), Title("预计多久做完")] = None,
        longest_quiet: Annotated[float | None, Gt(0), Title("最长安静多久")] = None,
    ) -> str:
        """交一格。

        这一格成为最近一格，输出清空，kernel 进入执行中；它结束时回到空闲。信箱里的话整批成为这一格的环境的话，信箱清空。
        上一格跑完的那一页还没有人看过时，这一格的环境的话先说一句是哪一格，再接上它那里没人读到的话；看过了的，只接上没人读到的、叫醒人的话。
        结束的监视退场，只留两种，它们归这一格：没有格子在跑时结束的，与结局（``ok``、``error``）还没送到的。

        第一行可以是格子头（``%%loommux``）：这里读它的 ``--full-output``，原文连同格子头交给 kernel，在那里化掉；
        ``--kernel`` 写了另一台就拒收。等谁是观察者的事，这里不读；两个预估没交来时取格子头的。

        :param source: 这一格的代码。
        :param full_output: 要一次读完：醒来的那一页整段交付这一格的输出，不受 8,192 token 的上限。输出本身总是原样
            留在状态与历史里，这里说的只是交付。与格子头的 ``--full-output`` 哪一处说了都算。
        :param done_within: 交它的人预计它多少秒之内做完；与 ``longest_quiet`` 一起在发这一格时写进 execute_request 的 metadata，
            kernel 里在前台等命令的代码没写自己等多久时跟着它。守护者只转交，不在里面等。
        :param longest_quiet: 健康地跑着时两次输出之间最长安静多少秒。两样只说了一样时，另一样取 10 秒。
        :returns: 这一格的票号，例如 ``cell-3``。
        :raises ValueError: 格子头的语法不对，或它的 ``--kernel`` 指的是另一台；这一格不交。
        """

        said = header.read(source)
        header.same_kernel(said, self._id, named_by="这一格交到的 kernel ")
        full_output = full_output or said.full_output
        expectation = _expectation(Estimates.of(done_within, longest_quiet, said))
        self._cells += 1
        ticket = f"cell-{self._cells}"
        self._carry_unheard()
        if self.cell is not None:
            # 输入在历史库里，这里不再留一份。
            covered: Cell = {**self.cell, "source": ""}
            self._covered.append((covered, list(self.notices)))
        self.cell = Cell(
            ticket=ticket,
            number=None,
            source=source,
            status="queued",
            error=None,
            full_output=full_output,
            expectation=expectation,
            started=None,
            finished=None,
            asleep=0.0,
            owed=False,
            moved=None,
        )
        self.output = []
        self.notices, self.mailbox = self.mailbox, []
        self._ledger, self._between = self._between, Ledger()
        # 退场的监视的结局与输出已经在等它的人醒来的那一页上，结局也在登记它的人留着的 Watch 上（loommux 的
        # :ref:`kernel 对象只放此刻`）；作业号这样不重名的名字，留着只会越积越多。留下的两种归这一格，信送到这一格的那一页上
        # （:ref:`约定与安灯：活过了等待的监视`）：两格之间结束的（belongs 还空着，重启时丢了的也是），点名等它的人在这一格
        # 里还读得到它；结局还没送到的，读的人没等到它那一格的最后一页就交了这一格，信不能随它退场。
        for name, watch in list(self.watches.items()):
            if watch["status"] == "running":
                continue
            if watch["belongs"] is None or (watch["status"] in ("ok", "error") and not watch["delivered"]):
                watch["belongs"] = ticket
            else:
                del self.watches[name]
        self.status = "busy"
        self.touched = wall_clock()
        logs.event(_log, "cell.submitted", kernel=self._id, ticket=ticket, full_output=full_output or None, lines=len(source.splitlines()))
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
        header.same_kernel(said, self._id, named_by="这一眼交到的 kernel ")
        full_output = full_output or said.full_output
        self._looks += 1
        ticket = f"look-{self._looks}"
        self.glance = Cell(
            ticket=ticket,
            number=None,
            source=source,
            status="queued",
            error=None,
            full_output=full_output,
            expectation=None,
            started=None,
            finished=None,
            asleep=0.0,
            owed=False,
            moved=None,
        )
        self.glance_output = []
        self.touched = wall_clock()
        logs.event(_log, "look.submitted", kernel=self._id, ticket=ticket, full_output=full_output or None, lines=len(source.splitlines()))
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

        按格子号从 ``first`` 到 ``last``（含两端；``last`` 省略时到最后一格）交回每一格的输入与完整输出，连同它的状态、起止时刻与
        环境的话；给了 ``ticket`` 时只交回那一格，这张票在这一生里没有开始执行过（被中止、丢失、属于上一生，或是一眼）时交回
        空列表。守护者在 kernel 外面读这一生的历史库，不经过格子：kernel 忙着、卡住、进程已经退出时都照样交回。结果只交给调用的
        一方。只要一列格子，不要输出，用 ``contents``。

        :param first: 从第几格起。
        :param last: 到第几格止，含这一格。
        :param ticket: 只翻这张票的那一格；给了它就不再给 ``first`` 与 ``last``。
        :returns: 按格子号排的每一格。
        :raises ValueError: 同时给了 ``ticket`` 与 ``first`` 或 ``last``。
        """

        told = self._told()
        if ticket is not None:
            if first != 1 or last is not None:
                raise ValueError("给了 ticket 就只翻那一格，不再给 first 与 last")
            number = next((number for number, (cell, _) in told.items() if cell["ticket"] == ticket), None)
            if number is None:
                return []
            first = last = number
        entries = []
        for number, (source, output) in self._rows(first, last, output=True):
            cell, notices = told.get(number, (None, None))
            entries.append(
                Entry(
                    **_marked(number, cell),
                    source=source,
                    # 记录器把一串分段写成 JSON（:ref:`回看：Out`）；NULL 说这一格还没写下。
                    output=None if output is None else json.loads(output),
                    error=None if cell is None else cell["error"],
                    full_output=None if cell is None else cell["full_output"],
                    notices=notices,
                )
            )
        return entries

    @modifies()
    def contents(
        self,
        first: Annotated[int, Ge(1), Title("从第几格")] = 1,
        last: Annotated[int, Ge(1), Title("到第几格")] | None = None,
    ) -> list[Line]:
        """列出这一生的格子。

        同 ``history``，只是不带输出，代码只给格子头以后的第一行：先看这一列，看定哪一格，再用 ``history`` 取那一格。

        :param first: 从第几格起。
        :param last: 到第几格止，含这一格。
        :returns: 按格子号排，一格一行。
        """

        told = self._told()
        return [
            Line(**_marked(number, told.get(number, (None, None))[0]), head=header.head(source)[:_HEAD_LIMIT])
            for number, source in self._rows(first, last, output=False)
        ]

    def _told(self) -> dict[int, tuple[Cell, list[Word]]]:
        """这一生里开始执行过的、经守护者交的各格与它们的环境的话，按格子号：覆盖之前留下的，加上还在槽位上的那一格。"""

        told = [*self._covered, *([] if self.cell is None else [(self.cell, self.notices)])]
        return {number: (cell, list(notices)) for cell, notices in told if (number := cell["number"]) is not None}

    def _rows(self, first: int, last: int | None, *, output: bool) -> list[tuple[int, Any]]:
        """历史库里从 ``first`` 到 ``last`` 的各行，按格子号排：（格子号, 输入），要输出时是（格子号,（输入, 输出））。"""

        # 守卫保证这一生已经就绪，监督交来了历史库；不存在时不能交给 HistoryAccessor，它会建一个空库。
        assert self._history is not None
        if not self._history.exists():
            return []
        with HistoryAccessor(hist_file=str(self._history)) as accessor:
            # 一生一个库，会话只有一个；仍取最后一个，不写死它的号。
            if (session := accessor.get_last_session_id()) is None:
                return []
            rows = accessor.get_range(session, first, None if last is None else last + 1, raw=True, output=output)
            return sorted(((number, row) for _, number, row in rows), key=lambda row: row[0])

    @modifies("cell", "watches", "heard")
    def delivered(
        self,
        names: Annotated[list[str], Title("监视的名字")],
        cell: Annotated[str | None, Title("票号")] = None,
        heard: Annotated[int, Ge(0), Title("读到第几句")] = 0,
    ) -> None:
        """醒来那一页画了这几个监视的结局、跑完了的这一格与到第几句为止的话：信不再送，这一格不再欠着一页，话不再画、不再叫醒人。

        等待的一方（``cell``、``wait``）画完一页时说。只记画过没有，不记谁读、有几个人读；读的人看了一页，不是对
        kernel 做了什么，所以不算最后操作。还在跑的与没有的名字不理。

        :param names: 那一页画了结局的监视。
        :param cell: 那一页画了的、跑完了的那一格的票号；已经不是最近一格时不理。
        :param heard: 那一页画到第几句环境的话（最大的那个号）；比已经记着的小时不理。
        """

        for name in names:
            if (watch := self.watches.get(name)) is not None and watch["status"] != "running":
                watch["delivered"] = True
        if cell is not None and (drawn := self._current(cell)) is not None:
            drawn["owed"] = False
        self._read_to(heard)

    @modifies("cell", "heard")
    def left(self, ticket: Annotated[str, Title("票号")], heard: Annotated[int, Ge(0), Title("读到第几句")]) -> None:
        """等这一格的人在它跑完以前先走了：它欠着一页。

        等待的一方（``cell``、``wait``）说：那一页画的是它还在跑；或者等的人被取消了。之后哪一页画了它跑完的样子，就不欠了
        （``delivered``）。一直没有，下一格的环境的话先提这一格。同样不算最后操作。

        :param ticket: 那一格的票号；已经不是最近一格时不理。
        :param heard: 走的时候读到第几句环境的话，同 ``delivered``；一页都没拿到的是 0。
        """

        if (cell := self._current(ticket)) is not None:
            cell["owed"] = True
        self._read_to(heard)

    def _read_to(self, heard: int) -> None:
        # 只升不降：几位读者一先一后地报，晚到的小号不把读过的变回没读过（:ref:`有话到了：第三个先回来的条件`）。不超过说过的最后一句：
        # 还没说出口的话，谁也没读过。
        self.heard = max(self.heard, min(heard, self._words))

    @modifies("touched")
    def interrupt(self) -> None:
        """中断正在执行的格子。

        像终端里的 Ctrl+C，只到前台：信号只发给 kernel 进程，不发给它的进程组。这一格以 ``KeyboardInterrupt`` 结束（异步的格子是
        一次取消，``CancelledError``）；监视、看一眼与子进程都收不到这个信号。子进程停不停，看起它的一方：

        * ``subprocess.run`` 接到中断时 kill 掉子进程（SIGKILL，不给它收尾），``!cmd`` 也自己收；
        * ``subprocess.Popen`` 起、留在变量里的照常跑，停它用 ``p.terminate()``；
        * ``%%bash`` 退出时，它起的进程留下接着跑；``await anyio.run_process(...)`` 要等子进程自己结束。

        外部命令交给 shellwork（开机就在，教程在 ``projects/shellwork/IPYTHON.md``）：每个作业在自己的
        进程组里，这个信号碰不到它。作业号写在它的结局行里，``shellwork.jobs`` 一行一个作业，``shellwork.jobs[-1]`` 是最近起的那个。

        * 这一格在 ``run()`` 里等一个作业，作业卡住了：不按中断，在看一眼里 ``shellwork.jobs[-1].cancel()``。作业整组收掉（先 SIGTERM，
          三秒后 SIGKILL），``run()`` 看到它结束就返回，名字照常赋上。
        * 只想不等了：按中断。``run()`` 的等待结束，作业照常跑，转为待处理：名叫 ``%3`` 的监视跟着它，每一页亮 ⏰。
          ``test = run(...)`` 这样的赋值没有完成，从 ``shellwork.jobs["%3"]`` 找回。想中断以后名字还在，先放到后台再等：
          ``test = shellwork.run("uv run pytest -q", background=True, done_within=97)``（上次 88 秒，加一成），下一格 ``test.wait(还要几秒)``。
        * 监视 ``%3`` 只是跟着作业 ``%3``：取消它只是不跟了，作业照常跑；停作业是 ``shellwork.jobs["%3"].cancel()``。

        Python 里的协程登记成监视，停它是 ``watches["名字"].cancel()``，前台正忙时在看一眼里写。

        这一生起的一切，``Popen`` 起的服务、shellwork 的作业、留下的孤儿进程，都在这一生里：``restart``、``recycle`` 时先请它们停下，余下的一起收掉。
        只有自己请 systemd 搬走的（例如新版 Chrome）不在，要起它的一方收。

        看一眼在子壳里跑，中断打不断它；卡住的一眼只能 ``restart``。
        """

        # 它只写下最后操作，不改监督看的任何一项，所以信号就在这里发，不经过监督。事务若回滚，丢的只是这一条记录，
        # 信号本身是真发出去了的。守卫保证这一格正在执行，进程号就在。
        assert self.pid is not None
        self.touched = wall_clock()
        self._interrupted = self._ticket()
        # 不对进程组发：组里混着监视起的子进程，执行格子期间起的那些收到 SIGINT 就会退出。前台在 kernel 里面才分得清。
        # 进程恰好已经退出：没有要中断的，它退出的结论由监督交回。
        with contextlib.suppress(ProcessLookupError):
            native.interrupt(self.pid)
        logs.event(_log, "kernel.interrupted", kernel=self._id)

    @modifies("notices", "mailbox")
    def post(
        self,
        text: Annotated[str, StringConstraints(pattern=r"\S"), Title("信"), Multiline()],
        *,
        sender: Annotated[str, Caller()],
    ) -> None:
        """寄一封信。

        信落在用这台 kernel 的人的下一页末尾。他正在 ``cell`` 或 ``wait`` 里等着这一台，信一到就先回来；闲着，等他的下一页；说完话停下的，
        叫不醒他。不算操作过这台 kernel。进程退出了、正在重启的也收得到，新的一生的第一格读到它。

        署名取自寄信的那条连接，不用写：一台 kernel 寄来的，写着它的号与此刻的描述，``✉ 来自 kernel 8（改 store.py）：……``；别处寄来的，
        写连接的署名（命令行的 ``--caller``）。

        :param text: 信的正文，可以有几行。
        :raises LetterTooLongError: 连同归在同一格里、你已经寄来的，超过 8,192 token，一页装不下：长的写成文件，信里写路径。
        """

        about = self._describe(sender)
        who = sender if about is None else f"kernel {sender}（{about}）"
        letter = Notice(text=f"✉ 来自 {who}：{text}", speaker=f"来信·{sender}")
        # 环境的话越线时换成一条报告，说话的是工具，它自己听不到也无妨；信的另一头有人，越线要当场告诉他，不能换成报告以后石沉大海。
        if (room := (self._ledger if self._cell_running() else self._between).room(letter)) < 0:
            raise LetterTooLongError(
                f"信没有寄出：连同归在同一格里、你已经寄给 {self._id} 号的，超出一页 {-room:,} token。长的写成文件，信里写路径"
            )
        self._hear(letter)
        logs.event(_log, "letter.posted", kernel=self._id, sender=sender)

    @modifies("description", "touched")
    def set_description(self, description: KernelDescription) -> None:
        """改这台 kernel 的描述：它此后在做什么，一行。

        任务变了就改一句：看板、页面与 MCP ``use`` 的开场白上读到的是这一句。号不变，握着号的地方都不受影响；正在跑的这一生
        环境里只有号，没有描述。
        """

        # 改描述是使用者发来的命令，算一次操作（:ref:`最后操作与回收`）。
        self.description = description
        self.touched = wall_clock()
        logs.event(_log, "kernel.described", kernel=self._id, description=description)

    @irreversible
    @modifies("status", "launch", "touched", "cell", "glance", "watches")
    def restart(self) -> None:
        """重启 kernel。

        想要一台干净的，就重启：命名空间乱了，改过源码而手上还是旧的，看一眼卡住了，进程退出了。换掉的只是进程，号、描述、起始目录
        与子 kernel 都留着。变量、``Out``、监视与作业会没有，重建不了的先写进文件。旧的一生先收尾再走：正在跑的那一格被中断，还在跑的监视被取消、
        ``finally`` 跑完，``atexit`` 跑到，没 ``close`` 的文件写完，留在后台的进程先收到 SIGTERM；不听劝的，至多多等 4 秒。

        还没跑完的格子、一眼与监视当场记为丢了，等它们的人随即醒来。之后接着 ``wait``，等到新一生启动好，醒来就能交格子。
        """

        self.status = "restarting"
        self.launch += 1
        self.touched = now = wall_clock()
        self._covered.clear()
        self._history = None
        # 与回收同一个道理：重启是使用者结束这一生的决定，没跑完的随它没了，等它们的人当场醒来，不等新一生起来。launch 已经
        # 加一，旧一生迟到的事件都会被放下，这些格子不会再变。
        self._lose(now)
        logs.event(_log, "kernel.restarted", kernel=self._id, launch=self.launch)

    @irreversible
    @modifies("status", "touched", "cell", "glance", "watches")
    def recycle(
        self,
        seen: Annotated[
            datetime | None,
            Title("看到的最后操作"),
            Description("留空就是无条件回收；填看板上写着的最后操作，那以后有人用过它就不收"),
        ] = None,
    ) -> None:
        """回收 kernel。

        停下进程，这个对象随之结束；它组里的子 kernel 一起回收。走以前先收尾，同 ``restart``；还没启动好的不等它，直接收。

        :param seen: 调用的一方看到的最后操作。给了它而这个 kernel 在那以后又被操作过时，不回收：页面上的回收
            与自动回收看到的是片刻之前的样子，这期间有人用过它，就不该收。不给就是无条件回收。
        :raises OperatedSinceError: ``seen`` 已经不是最后操作；什么都不改。
        """

        # 结论带上它看的是哪一份，由领域在锁里核对（Hypermorph#112）。
        if seen is not None and seen != self.touched:
            raise OperatedSinceError(f"这个 kernel 在你看到以后又被操作过（最后操作 {self.touched.astimezone():%H:%M:%S}），没有回收")
        self.status = "stopping"
        self.touched = now = wall_clock()
        # 回收是结束这一生的决定：没跑完的当场记为丢了。等着它们的人立即醒来，对象最后的状态里也不留一格“执行中”。
        self._lose(now)
        logs.event(_log, "kernel.recycled", kernel=self._id)

    @guard(submit)
    def _accepting(self) -> str | None:
        if self.status == "busy":
            # busy 从 submit 被接受起，到这一格结束：槽位上一定有它。
            assert self.cell is not None
            return refusal("busy", busy_with=input_coordinate(self.cell["ticket"], self.cell["number"]))
        return self._unreachable()

    @guard(look)
    def _lookable(self) -> str | None:
        # 前台忙不碍事：一眼走子壳。槽位只有一个，后来的一眼没有地方显示，与忙时拒收同一个道理。
        if self.glance is not None and self.glance["status"] in _UNFINISHED and self.status in ("idle", "busy"):
            return refusal("glance_busy", busy_with=self.glance["ticket"])
        return None if self.status == "busy" else self._unreachable()

    @guard(post)
    def _postable(self) -> str | None:
        # 只有正在回收的收不到：它不会再有下一页。
        return refusal("stopping") if self.status == "stopping" else None

    def _unreachable(self) -> str | None:
        """进程此刻接不了代码的原因；空闲时为 None。"""

        return None if self.status in ("idle", "busy") else refusal(self.status)

    @guard(interrupt)
    def _interruptible(self) -> str | None:
        if self.status != "busy" or self.cell is None:
            return "没有正在执行的格子"
        if self.cell["status"] == "queued":
            # kernel 只在处理消息期间装上中断处理，平时忽略 SIGINT（ipykernel 7.4）：这之前发出的中断会落空。
            return f"{self.cell['ticket']} 还没开始执行：kernel 只在执行格子时接收中断"
        return None

    @guard(history, contents)
    def _browsable(self) -> str | None:
        # 进程自己退出（dead）以后照样能翻：这一生的历史留到重启或回收。还没就绪就退出的那一生没有历史。
        return refusal(self.status) if self._history is None or self.status == "stopping" else None

    @guard(restart)
    def _restartable(self) -> str | None:
        match self.status:
            case "starting" | "stopping":
                return refusal(self.status)
            case "restarting":
                return "已经在重启"
            case _:
                return None

    @guard(recycle)
    def _recyclable(self) -> str | None:
        return "已经在回收" if self.status == "stopping" else None

    def _accept(self, launch: int, event: Event) -> None:
        """读者的入口：把一个事件落到此刻的状态上。

        格子与一眼按票号落到各自的槽位；旧一生的事件、属于已被覆盖的格子
        或一眼的事件丢掉。"""

        if launch != self.launch:
            return
        match event:
            case CellRunning():
                self._running(event)
            case CellOutput(ticket, piece):
                self._output(ticket, piece)
            case CellFinished():
                self._finished(event)
            case CellMoved():
                self._moved(event)
            case WatchStarted() | WatchOutput() | WatchMoved() | WatchFinished() | WatchReminded() | WatchCancelling():
                self._watch_event(event)
            case Notice():
                self._hear(event)
            case WorkingDirectory(path):
                if path != self.cwd:
                    self.cwd = path

    def _output(self, ticket: str, piece: segments.Segment) -> None:
        if self._current(ticket) is not None:
            segments.append(self.output, piece)
        elif self._glancing(ticket) is not None:
            segments.append(self.glance_output, piece)

    def _moved(self, event: CellMoved) -> None:
        # 结束以后没有人再等它：迟到的不记，免得白提交一个版本。
        if (cell := self._slot(event.ticket)) is not None and cell["status"] in _UNFINISHED:
            cell["moved"] = _stamp(event.at)

    def _running(self, event: CellRunning) -> None:
        if (cell := self._slot(event.ticket)) is not None and cell["status"] == "queued":
            cell["status"] = "running"
            cell["started"] = event.at
            # 睡前打下的“开始”，可能醒来对过钟以后才处理到：那一次对钟没有改到它。
            if event.at is not None:
                cell["asleep"] = self._sleeps.asleep(event.at)
        # 一眼不进历史：它带的号是下一格的（它不推进计数），不记。
        if (cell := self._current(event.ticket)) is not None:
            cell["number"] = event.number

    def _finished(self, event: CellFinished) -> None:
        if (cell := self._slot(event.ticket)) is None or cell["status"] not in _UNFINISHED:
            return
        cell["status"] = event.status
        cell["error"] = event.error
        cell["finished"] = event.at
        self._ended(cell, glance=self._current(event.ticket) is None)
        # 普通监视此刻就等，等它的是登记它的那一格：那一格结束的时刻就是它的约定，过了那一页还在跑就是待处理。
        if self._current(event.ticket) is not None:
            for watch in self.watches.values():
                if watch["ticket"] == event.ticket and watch["kind"] == "plain" and watch["remind"] is None:
                    watch["remind"] = _stamp(event.at)
        # 一眼看完不动 status：它与前台这一格无关。
        if self._current(event.ticket) is not None and self.status == "busy":
            self.status = "idle"

    def _watch_event(self, event: WatchStarted | WatchOutput | WatchMoved | WatchFinished | WatchReminded | WatchCancelling) -> None:
        match event:
            case WatchStarted():
                self._watch_started(event)
            case WatchOutput(name, piece):
                if (watch := self.watches.get(name)) is not None:
                    segments.append(watch["output"], piece)
            case WatchMoved(name, at):
                if (watch := self.watches.get(name)) is not None and watch["status"] == "running":
                    watch["moved"] = _stamp(at)
            case WatchFinished():
                self._watch_finished(event)
            case WatchReminded():
                self._watch_reminded(event)
            case WatchCancelling(name):
                # 取消从请求那一刻起就算处理过：它要等请求它的那一格跑完才落地，画那一页时监视还在跑。
                if (watch := self.watches.get(name)) is not None and watch["status"] == "running":
                    watch["cancelling"] = True

    def _watch_started(self, event: WatchStarted) -> None:
        if event.service:
            kind, remind = "service", None
        elif event.remind is None:
            kind, remind = "plain", None
        else:
            kind, remind = "appointment", _stamp(event.at) + timedelta(seconds=event.remind)
        # 登记的那一刻往前推：登记可能只是换个人看着它，它早就在跑（:ref:`醒来那一页：一行元信息，下面原样`）。
        started = None if event.at is None else self._sleeps.back(event.at, event.elapsed)
        self.watches[event.name] = Watch(
            status="running",
            output=[],
            error=None,
            ticket=event.ticket,
            full_output=event.full_output,
            started=started,
            finished=None,
            asleep=0.0 if started is None else self._sleeps.asleep(started),
            kind=kind,
            remind=remind,
            belongs=None,
            delivered=False,
            reminded_by=None,
            cancelling=False,
            moved=None,
        )
        logs.event(_log, "watch.registered", kernel=self._id, name=event.name, ticket=event.ticket)

    def _watch_finished(self, event: WatchFinished) -> None:
        if (watch := self.watches.get(event.name)) is not None and watch["status"] == "running":
            watch["status"] = event.status
            watch["error"] = event.error
            watch["finished"] = event.at
            self._watch_ended(event.name, watch)

    def _watch_reminded(self, event: WatchReminded) -> None:
        watch = self.watches.get(event.name)
        # 服务没有约定；结束了的不再需要。普通的改约以后就是带约定的：不再拖住格子，到点才亮。
        if watch is not None and watch["status"] == "running" and watch["kind"] != "service":
            watch["kind"] = "appointment"
            watch["remind"] = _stamp(event.at) + timedelta(seconds=event.seconds)
            watch["reminded_by"] = event.ticket

    def _hear(self, notice: Notice) -> None:
        """留下环境的一句话，照它的说话者在这一格的上界（:class:`loommux.keeper.kernel_object.notices.Ledger`）。

        格子跑着时说的归这一格；没有格子在跑时（上一格结束以后、重启之后还没交格子）说的放进信箱，交下一格时归那一格。
        不归上一格：那一格已经过去，翻历史的人看到的是它跑着时的样子（:ref:`环境的话：信封、上界与来源`）。"""

        self._words += 1
        if self._cell_running():
            ledger = self._ledger
            self.notices = ledger.hear(self.notices, notice, self._words)
        else:
            ledger = self._between
            self.mailbox = ledger.hear(self.mailbox, notice, self._words)
        # 只记越线的那一刻：体征每一格都说话，按次数记会刷满日志；内容不记。
        if (crossing := ledger.crossing) is not None:
            speaker, tokens, budget = crossing
            logs.event(_log, "notice.over_budget", kernel=self._id, speaker=speaker, over=tokens - budget)

    def _carry_unheard(self) -> None:
        """最近一格就要过去了：它那里没有人读到的话，接到信箱最前面。

        欠着一页的，先说一声是哪一格，再把没读到的全接上（:ref:`没看过就过去了的一格`）。不欠的，只接叫醒人的：平常的话随它过去
        （:ref:`有话到了：第三个先回来的条件`）。"""

        cell = self.cell
        if cell is None:
            return
        missed = [word for word in self.notices if word["number"] > self.heard and (cell["owed"] or word["wakes"])]
        opening = self._opening(cell, missed) if cell["owed"] else []
        self._between.bring(self._ledger, missed)
        self.mailbox = [*opening, *missed, *self.mailbox]

    def _opening(self, cell: Cell, missed: list[Word]) -> list[Word]:
        """欠着一页的那一格就要过去了，替它说的那一句。

        中断它的人已经不要它了，随上一生丢了的也没有输出可看：这两种没有漏掉的话就不提。"""

        interrupted = cell["ticket"] == self._interrupted
        if not missed and (interrupted or cell["status"] == "lost"):
            return []
        where = input_coordinate(cell["ticket"], cell["number"])
        match cell["status"]:
            case "lost":
                said = f"↩ {where} 没跑完就随上一生丢了，那一页你没有看到"
            case "aborted":
                said = f"↩ {where} 没有执行，kernel 中止了它，那一页你没有看到"
            case status:
                how = "被中断了" if interrupted else "出错了" if status == "error" else "跑完了"
                said = f"↩ {where} {how}，你还没看过：输出在 Out[{cell['number']}]"
        if missed:
            said += "。它那一页上还有这些话："
        self._words += 1
        # 读的人自己先走的，不用为这一句把他从下一格叫回来。
        return [Word(number=self._words, text=said, wakes=False)]

    def _ready(self, launch: int, pid: int, history: Path, versions: tuple[str, str], cwd: str | None) -> None:
        """进程启动或重启完成，这一生的历史库在 ``history``，Python 与 IPython 版本是 ``versions``，此刻在 ``cwd``（读不到时为 None）。

        重启前还没结束的格子与监视随旧进程消失。"""

        # 这一次拉起已经记为没了（进程在就绪之前就退出，或守护者读它的消息出了错）：就绪来得晚，不复活它。
        if launch != self.launch or self.status == "dead":
            return
        self._lose()
        self.pid = pid
        self.python, self.ipython = versions
        # 开机文件可能 chdir：此刻在哪读进程的；读不到时这一生是从起始目录起来的，上一生 %cd 到的地方不是此刻。
        self.cwd = self.start_dir if cwd is None else cwd
        self._history = history
        self.error = None
        # 新的一生还没交过格子：上一生留下的最近一格、最近一眼与它们的输出不是此刻（loommux#011）。按票号等它们的人在按下
        # 重启时已经醒来；读得慢、跳过了那一版的，读到空槽位，那一页照样说它丢了。监视按名字留着：点名等的人读得到它丢了，
        # 过了新一生的第一格才退场。
        # 环境的话随最近一格清空；信箱留着（loommux#021）：里面的信还没送到谁眼前，交给新一生的第一格。
        self._carry_unheard()
        self.cell = None
        self.output = []
        self.notices = []
        self._ledger = Ledger()
        self.glance = None
        self.glance_output = []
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
        """进程自己退出了：崩溃、被杀、``os._exit``。

        正在回收时只记下来，不改状态：回收已经提交、监督还没撤下退出的监听时进程恰好退出，退回 dead 会让守卫重新放行，
        监督也读不到 stopping，就不去收它了。
        """

        if launch != self.launch:
            return
        self._lose()
        self.pid = None
        self.error = reason
        if self.status != "stopping":
            self.status = "dead"

    def _lose(self, now: datetime | None = None) -> None:
        # 丢了没有消息可取时刻：进程已经不在，记守护者发现它的那一刻；回收时是按下回收的那一刻。
        now = wall_clock() if now is None else now
        for cell, glance in ((self.cell, False), (self.glance, True)):
            if cell is not None and cell["status"] in _UNFINISHED:
                cell["status"] = "lost"
                cell["finished"] = now
                self._ended(cell, glance=glance)
        for name, watch in self.watches.items():
            if watch["status"] == "running":
                watch["status"] = "lost"
                watch["finished"] = now
                self._watch_ended(name, watch)

    def _woke(self) -> None:
        """电脑刚睡醒：还在跑的格子、一眼与监视，把这一觉记到自己身上，之后画出的那一页与页面上数着走的秒数就都是干活的时间。"""

        for item in (self.cell, self.glance, *self.watches.values()):
            if item is not None and item["status"] == "running" and item["started"] is not None:
                item["asleep"] = self._sleeps.asleep(item["started"])

    def _slept(self, item: Cell | Watch) -> float:
        """跑完的一格、一眼或一个监视，中间睡了多久；没开始、不知道几点的是 0。"""

        started, finished = item["started"], item["finished"]
        return 0.0 if started is None or finished is None else self._sleeps.asleep(started, finished)

    def _ended(self, cell: Cell, *, glance: bool) -> None:
        """一格或一眼跑完了：记下它跨过的睡眠，结局写进日志。开始、干活多久、睡了多久都写全（:ref:`每一件事的三样时间`）；没开始就丢了的三样都空着。"""

        cell["asleep"] = self._slept(cell)
        if glance:
            logs.event(
                _log,
                "look.finished",
                kernel=self._id,
                ticket=cell["ticket"],
                status=cell["status"],
                started=logs.moment(cell["started"]),
                seconds=_seconds(cell),
                asleep=cell["asleep"] or None,
            )
        else:
            logs.event(
                _log,
                "cell.finished",
                kernel=self._id,
                ticket=cell["ticket"],
                number=cell["number"],
                status=cell["status"],
                started=logs.moment(cell["started"]),
                seconds=_seconds(cell),
                asleep=cell["asleep"] or None,
            )

    def _watch_ended(self, name: str, watch: Watch) -> None:
        # 两格之间结束的，belongs 空着，交下一格时归它。重启时丢了的也在这里，_lose 先把那一格记为丢了，所以它们同样归新一生
        # 的第一格，点名等它的人在那之前读得到它随上一生丢了。
        if (cell := self.cell) is not None and cell["status"] in _UNFINISHED:
            watch["belongs"] = cell["ticket"]
        watch["asleep"] = self._slept(watch)
        logs.event(
            _log,
            "watch.finished",
            kernel=self._id,
            name=name,
            ticket=watch["ticket"],
            status=watch["status"],
            started=logs.moment(watch["started"]),
            seconds=_seconds(watch),
            asleep=watch["asleep"] or None,
        )

    def _cell_running(self) -> bool:
        """此刻有没有格子在跑：看最近一格的槽位，不看 ``status``（重启中与刚就绪一样没有格子在跑）。环境的话与监视的结局按它归一格。"""
        return self.cell is not None and self.cell["status"] in _UNFINISHED

    def _current(self, ticket: str) -> Cell | None:
        return self.cell if self.cell is not None and self.cell["ticket"] == ticket else None

    def _glancing(self, ticket: str) -> Cell | None:
        return self.glance if self.glance is not None and self.glance["ticket"] == ticket else None

    def _slot(self, ticket: str) -> Cell | None:
        """票号此刻占着的槽位：最近一格或最近一眼；已被覆盖时为 None。"""
        return self._current(ticket) or self._glancing(ticket)

    def _ticket(self) -> str:
        return "一格" if self.cell is None else self.cell["ticket"]
