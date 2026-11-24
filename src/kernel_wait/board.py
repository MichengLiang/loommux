"""看板：各 kernel 此刻在干什么、占多少资源，一行一个，像 ``top``（``docs/spec.rst`` 的"对象 board"）。

一行有两个来处，各走一个私有入口，这个对象没有命令：

* kernel 此刻的样子（状态、进程号、最近一格、在跑的监视）住在 kernel 对象里。守护者给每个 kernel 对象接一根
  ``Runtime.views``，投影只取这几项标量（``glance_of``），变化时提交给 ``_see``；对象结束时投影耗尽，``_gone`` 删行。
  看板是观众，行的生死归投影。
* 读数由守护者在 control 通道上问来（ipykernel 的 ``usage_request``），不经过格子，每一轮交给 ``_record``。

看板单独一个对象：读数若写进 kernel 对象，每一轮都出一个新版本，观察那个 kernel 的人的静默闹钟会被一次次重拨。
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Annotated, Any, TypedDict

from annotated_types import Ge, Le
from hypermorph import Description, LiveObject, Title, Unit, UpdateMode, state_field

from kernel_wait.kernel import CellStatus, KernelStatus

_MIB = 1 << 20

# 只有这两种状态的 kernel 有一个在回答的进程；别的状态下读数没有所指（进程不在了，或正换成新的）。
_ANSWERING = ("idle", "busy")

type KernelName = Annotated[str, Title("kernel")]
type Memory = Annotated[int, Unit("MiB"), Ge(0)]
# 进程树的 CPU 合计：多核时可以超过 100，没有上界。
type Cpu = Annotated[float, Unit("%"), Ge(0)]


class Usage(TypedDict):
    """一个 kernel 这一轮的读数。"""

    memory_mib: int
    cpu_percent: float
    at: datetime


class Glance(TypedDict):
    """投影：kernel 对象此刻的几项标量。输出的追加不改变它，所以一格不停打印时看板不跟着出新版本。"""

    status: KernelStatus
    pid: int | None
    cell: str | None
    cell_status: CellStatus | None
    watching: int


class Row(TypedDict):
    status: Annotated[KernelStatus, Title("状态")]
    pid: Annotated[int | None, Title("进程号")]
    cell: Annotated[str | None, Title("最近一格")]
    cell_status: Annotated[CellStatus | None, Title("格子")]
    watching: Annotated[int, Title("在跑的监视"), Ge(0)]
    memory_mib: Annotated[Memory | None, Title("内存")]
    cpu_percent: Annotated[Cpu | None, Title("CPU")]
    at: Annotated[datetime | None, Title("读到的时刻")]


class Machine(TypedDict):
    available_mib: Annotated[int, Title("可用内存"), Unit("MiB"), Ge(0)]
    total_mib: Annotated[int, Title("总内存"), Unit("MiB"), Ge(0)]
    cpu_percent: Annotated[float, Title("CPU"), Unit("%"), Ge(0), Le(100)]


@dataclass(frozen=True)
class Round:
    """一轮读数：按时回答了的 kernel 的读数，以及最近一个回答里的主机读数。"""

    answers: Mapping[str, Usage]
    machine: Machine | None


class Board(LiveObject):
    """看板：各 kernel 此刻在干什么、占多少资源。细节（谁在吃、为什么）在那个 kernel 里的体征。"""

    kernels: Annotated[
        dict[KernelName, Row],
        Title("各 kernel"),
        Description("状态取自 kernel 对象；内存（MiB，PSS）与 CPU（%，多核时可以超过 100）是 kernel 进程连同全部子孙进程的合计"),
        UpdateMode("mapping"),
    ] = state_field(default_factory=dict)
    machine: Annotated[Machine | None, Title("这台机器"), Description("最近一个回答里的主机读数")] = None

    def _see(self, name: str, glance: Glance) -> None:
        """投影的入口：换上 kernel 此刻的样子；读数只在它仍在回答时留着，不在回答的状态时清空。"""

        last = self.kernels.get(name) if glance["status"] in _ANSWERING else None
        self.kernels[name] = Row(
            status=glance["status"],
            pid=glance["pid"],
            cell=glance["cell"],
            cell_status=glance["cell_status"],
            watching=glance["watching"],
            memory_mib=None if last is None else last["memory_mib"],
            cpu_percent=None if last is None else last["cpu_percent"],
            at=None if last is None else last["at"],
        )

    def _gone(self, name: str) -> None:
        """投影耗尽：kernel 对象结束了，它的行随之消失。"""

        self.kernels.pop(name, None)

    def _record(self, reading: Round) -> None:
        """读数的入口：按时回答的换上新读数，没按时回答的留着上一次（at 说明多旧）。

        问的时候空闲或执行中、回答到时已经不是（重启或回收正好发生在这一轮里）的 kernel，这份读数属于旧进程，不要。
        """

        for name, usage in reading.answers.items():
            if (row := self.kernels.get(name)) is not None and row["status"] in _ANSWERING:
                row["memory_mib"] = usage["memory_mib"]
                row["cpu_percent"] = usage["cpu_percent"]
                row["at"] = usage["at"]
        if reading.machine is not None:
            self.machine = reading.machine


def glance_of(state: Mapping[str, Any]) -> Glance:
    """从 kernel 对象的状态取出看板要的几项标量（``Runtime.views`` 的投影）。"""

    cell = state["cell"]
    return Glance(
        status=state["status"],
        pid=state["pid"],
        cell=None if cell is None else cell["ticket"],
        cell_status=None if cell is None else cell["status"],
        watching=sum(1 for watch in state["watches"].values() if watch["status"] == "running"),
    )


def usage_of(reply: Mapping[str, Any], at: datetime) -> Usage | None:
    """一个 ``usage_reply`` 的内容译成读数；kernel 的环境里没有 psutil 时回答里没有这些读数。"""

    if not {"kernel_memory", "kernel_cpu"} <= reply.keys():
        return None
    return Usage(
        memory_mib=round(reply["kernel_memory"] / _MIB),
        cpu_percent=round(float(reply["kernel_cpu"]), 1),
        at=at,
    )


def machine_of(reply: Mapping[str, Any]) -> Machine | None:
    memory = reply.get("host_virtual_memory")
    if memory is None:
        return None
    return Machine(
        available_mib=round(memory["available"] / _MIB),
        total_mib=round(memory["total"] / _MIB),
        cpu_percent=round(float(reply.get("host_cpu_percent", 0.0)), 1),
    )
