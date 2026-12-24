"""看板：各 kernel 此刻在干什么、占多少资源，一行一个，像 ``top``（:ref:`对象 board`）。

一行有三个来处，各走一个私有入口：

* kernel 此刻的样子（状态、进程号、第几次拉起、最近一格、在跑的监视、最后操作、在不在跑）住在 kernel 对象里。守护者
  给每个 kernel 对象接一根 ``Runtime.views``，投影只取这几项标量（``summary_of``），变化时提交给 ``_see``；对象结束时
  投影耗尽，``_gone`` 删行。一行什么时候有、什么时候没，由投影定，看板不另作判断。
* 读数由守护者从每一生的边界读来（Linux 上是它的 cgroup），不经过 kernel 与格子，每一轮交给 ``_record``。每份读数带着它读的是第几次拉起
  的那一生：重启以后，旧一生迟到的读数不落到新一生的行上。
* 在场住在在场簿（``presence.py``）里。看板接一根它的 ``Runtime.views``，经 ``_present`` 换上；行上带的是这一行所在的
  那一家的数（``selection.household``）：声明的是人，一家按一家算。

它只有一条只读的命令 ``select``：此刻一组里合一个筛选的各行（``selection.py``），人在页面上挑、回收器照策略收用的都是它。

看板单独一个对象：读数若写进 kernel 对象，每一轮都出一个新版本，观察那个 kernel 的人的静默闹钟会被一次次重拨。
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Annotated, Any, TypedDict

from annotated_types import Ge, Le
from hypermorph import Description, LiveObject, Title, Unit, UpdateMode, modifies, state_field

from loommux.contract.refusals import AwayUndeclaredError
from loommux.keeper.housekeeping.presence import Seen
from loommux.keeper.housekeeping.selection import Filter, Group, Pick, household, matching, sights_of
from loommux.keeper.kernel_object.state import CellStatus, KernelStatus, wall_clock

type KernelId = Annotated[str, Title("kernel")]
type Memory = Annotated[int, Unit("MiB"), Ge(0)]
# 这一生的边界里全部进程的 CPU 合计：多核时可以超过 100，没有上界。
type Cpu = Annotated[float, Unit("%"), Ge(0)]


class Usage(TypedDict):
    """一个 kernel 这一轮的读数；``launch`` 是读的那一生是第几次拉起，CPU 在这一生的第一轮还没有可比的上一次，为 None。"""

    launch: int
    memory_mib: int
    cpu_percent: float | None
    at: datetime


class Summary(TypedDict):
    """投影：kernel 对象此刻的几项标量。输出的追加不改变它，所以一格不停打印时看板不跟着出新版本。"""

    description: str
    status: KernelStatus
    pid: int | None
    launch: int
    cell: str | None
    cell_status: CellStatus | None
    watching: int
    touched: datetime
    running: bool


class Row(TypedDict):
    # 看板一行带着这台在做什么：管理员照它判断能不能收，页面的查找也认它（:ref:`号与描述：号不变，描述可改`）。
    description: Annotated[str, Title("描述")]
    status: Annotated[KernelStatus, Title("状态")]
    pid: Annotated[int | None, Title("进程号")]
    launch: Annotated[int, Title("第几次拉起"), Ge(1)]
    cell: Annotated[str | None, Title("最近一格")]
    cell_status: Annotated[CellStatus | None, Title("格子")]
    watching: Annotated[int, Title("在跑的监视"), Ge(0)]
    touched: Annotated[datetime, Title("最后操作")]
    running: Annotated[bool, Title("在跑"), Description("前台一格在执行、最近一眼还没看完，或有运行中的监视")]
    attendees: Annotated[int, Title("按住"), Description("这一家此刻开着的按住连接数（一家：身份的第一节相同的那些）"), Ge(0)]
    last_seen: Annotated[
        datetime | None,
        Title("最后见到"),
        Description("这一家最近一次有人声明在场的时刻；空着是这一家没人声明过，在没声明的一组"),
    ]
    memory_mib: Annotated[Memory | None, Title("内存")]
    cpu_percent: Annotated[Cpu | None, Title("CPU")]
    at: Annotated[datetime | None, Title("读到的时刻")]


class Machine(TypedDict):
    available_mib: Annotated[int, Title("可用内存"), Unit("MiB"), Ge(0)]
    total_mib: Annotated[int, Title("总内存"), Unit("MiB"), Ge(0)]
    cpu_percent: Annotated[float, Title("CPU"), Unit("%"), Ge(0), Le(100)]


@dataclass(frozen=True)
class Round:
    """一轮读数：这一轮读到了的 kernel 的读数，以及主机读数（还没有可比的上一次时为 None）。"""

    answers: Mapping[str, Usage]
    machine: Machine | None


class Board(LiveObject):
    """看板：各 kernel 此刻在干什么、占多少资源。细节（是哪个进程占的、为什么）在那个 kernel 里的体征。"""

    public_errors = (AwayUndeclaredError,)

    kernels: Annotated[
        dict[KernelId, Row],
        Title("各 kernel"),
        Description(
            "状态取自 kernel 对象；内存（MiB）与 CPU（%，多核时可以超过 100）是这一生的边界里全部进程的合计。Linux 上边界是这一生的"
            " cgroup，内存取工作集，逃出进程组的、kernel 退出以后留下的都算；macOS 上是进程组加以 kernel 为根的进程树，内存取 rss"
        ),
        UpdateMode("mapping"),
    ] = state_field(default_factory=dict)
    machine: Annotated[Machine | None, Title("这台机器"), Description("守护者最近一轮读到的主机读数")] = None

    def __init__(self) -> None:
        # 在场簿最近的样子：新开的一行要从它补上这一家的在场，所以留一份。
        self._presence: Mapping[str, Seen] = {}

    @modifies()
    def select(
        self,
        group: Annotated[Group, Title("哪一组"), Description("declared 是有人声明过在场的一家，undeclared 是没有的")],
        condition: Annotated[Filter, Title("筛选")],
    ) -> list[Pick]:
        """挑出合筛选的。

        交回此刻这一组里合这个筛选的每一行：号，与它的最后操作。回收时把这一刻带上（``recycle(seen=)``）：你看到以后有人
        用过它，kernel 拒绝回收。页面的“选中合筛选的”与守护者的自动回收问的是同一条规则。

        :param group: 有声明的一组（declared）看离开多久，没声明的一组（undeclared）看最后操作。
        :param condition: 最后操作超过多少分钟、离开超过多少分钟（只对有声明的一组；空着是不按它），在跑的不选、也选或只选。
        :returns: 合筛选的各行。
        :raises AwayUndeclaredError: 对没声明的一组写了离开多久。
        """

        return matching(sights_of(self.kernels), group, condition, wall_clock())

    def _see(self, kernel: str, summary: Summary) -> None:
        """投影的入口：换上 kernel 此刻的样子。

        还是同一生时读数留着（进程自己退出了也留着：它留下的进程还在这一生的边界里）；
        换了一生（重启）就清空，等新一生的读数。"""

        last = self.kernels.get(kernel)
        if last is not None and last["launch"] != summary["launch"]:
            last = None
        home = household(self._presence, kernel)
        self.kernels[kernel] = Row(
            description=summary["description"],
            status=summary["status"],
            pid=summary["pid"],
            launch=summary["launch"],
            cell=summary["cell"],
            cell_status=summary["cell_status"],
            watching=summary["watching"],
            touched=summary["touched"],
            running=summary["running"],
            attendees=home.attendees,
            last_seen=home.last_seen,
            memory_mib=None if last is None else last["memory_mib"],
            cpu_percent=None if last is None else last["cpu_percent"],
            at=None if last is None else last["at"],
        )

    def _gone(self, kernel: str) -> None:
        """投影耗尽：kernel 对象结束了，它的行随之消失。"""

        self.kernels.pop(kernel, None)

    def _present(self, entries: Mapping[str, Seen]) -> None:
        """在场簿的入口：换上每一行所在那一家的在场。只改变了的行写进去，没变的一家不出新的一行。"""

        self._presence = dict(entries)
        for kernel, row in self.kernels.items():
            home = household(self._presence, kernel)
            if (row["attendees"], row["last_seen"]) != home:
                row["attendees"], row["last_seen"] = home

    def _record(self, reading: Round) -> None:
        """读数的入口：这一轮读到的换上新读数，没读到的留着上一次（at 说明多旧）。

        读的时候还是旧一生、交到时那一行已经换成新一生（重启正好落在这一轮里），这份读数属于旧一生，不要。
        """

        for kernel, usage in reading.answers.items():
            if (row := self.kernels.get(kernel)) is not None and row["launch"] == usage["launch"]:
                row["memory_mib"] = usage["memory_mib"]
                row["cpu_percent"] = usage["cpu_percent"]
                row["at"] = usage["at"]
        if reading.machine is not None:
            self.machine = reading.machine


def summary_of(state: Mapping[str, Any]) -> Summary:
    """从 kernel 对象的状态取出看板要的几项标量（``Runtime.views`` 的投影）。

    “在跑”只在这里判：回收器与页面都读行上的 ``running``，不各写一份（:ref:`最后操作与回收`）。
    """

    cell = state["cell"]
    glance = state["glance"]
    watching = sum(1 for watch in state["watches"].values() if watch["status"] == "running")
    looking = glance is not None and glance["status"] in ("queued", "running")
    return Summary(
        description=state["description"],
        status=state["status"],
        pid=state["pid"],
        launch=state["launch"],
        cell=None if cell is None else cell["ticket"],
        cell_status=None if cell is None else cell["status"],
        watching=watching,
        touched=state["touched"],
        running=state["status"] == "busy" or looking or watching > 0,
    )
