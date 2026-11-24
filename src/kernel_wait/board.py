"""看板：各 kernel 此刻占多少资源，一行一个（``docs/spec.rst`` 的"对象 board"）。

读数由守护者在 control 通道上问来（ipykernel 的 ``usage_request``），不经过格子；每一轮经私有入口提交，这个对象没有
命令。看板单独一个对象：读数若写进 kernel 对象，每一轮都出一个新版本，观察那个 kernel 的人的静默闹钟会被一次次重拨。
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Annotated, Any, TypedDict

from annotated_types import Ge, Le
from hypermorph import Description, LiveObject, Title, Unit, UpdateMode, state_field

_MIB = 1 << 20

type KernelName = Annotated[str, Title("kernel")]


class Usage(TypedDict):
    pid: Annotated[int, Title("进程号")]
    memory_mib: Annotated[int, Title("内存"), Unit("MiB"), Ge(0)]
    # 进程树的 CPU 合计：多核时可以超过 100，没有上界。
    cpu_percent: Annotated[float, Title("CPU"), Unit("%"), Ge(0)]
    at: Annotated[datetime, Title("读到的时刻")]


class Machine(TypedDict):
    available_mib: Annotated[int, Title("可用内存"), Unit("MiB"), Ge(0)]
    total_mib: Annotated[int, Title("总内存"), Unit("MiB"), Ge(0)]
    cpu_percent: Annotated[float, Title("CPU"), Unit("%"), Ge(0), Le(100)]


@dataclass(frozen=True)
class Round:
    """一轮读数：这一轮该有行的 kernel（空闲或执行中），以及其中按时回答了的。"""

    alive: frozenset[str]
    answers: Mapping[str, Usage]
    machine: Machine | None


class Board(LiveObject):
    """看板：各 kernel 此刻占多少资源。细节（谁在吃、为什么）在那个 kernel 里的体征。"""

    kernels: Annotated[
        dict[KernelName, Usage],
        Title("各 kernel"),
        Description("kernel 进程连同全部子孙进程的内存（MiB，PSS）与 CPU（%，多核时可以超过 100）"),
        UpdateMode("mapping"),
    ] = state_field(default_factory=dict)
    machine: Annotated[Machine | None, Title("这台机器"), Description("最近一个回答里的主机读数")] = None

    def _record(self, reading: Round) -> None:
        """看板的入口：不再该有行的 kernel 去掉，按时回答的换上新读数，没按时回答的留着上一次（at 说明多旧）。"""

        for name in [name for name in self.kernels if name not in reading.alive]:
            del self.kernels[name]
        for name, usage in reading.answers.items():
            self.kernels[name] = usage
        if reading.machine is not None:
            self.machine = reading.machine


def usage_of(reply: Mapping[str, Any], at: datetime) -> Usage | None:
    """一个 ``usage_reply`` 的内容译成一行；kernel 的环境里没有 psutil 时回答里没有这些读数，不成行。"""

    if not {"pid", "kernel_memory", "kernel_cpu"} <= reply.keys():
        return None
    return Usage(
        pid=int(reply["pid"]),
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
