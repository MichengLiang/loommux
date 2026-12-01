"""看板的读数：照监督记下的每一生读它的 cgroup，再读主机。"""

from __future__ import annotations

from collections.abc import AsyncIterator, Mapping
from dataclasses import dataclass
from pathlib import Path

import anyio
import psutil

from kernel_wait.keeper.board import Machine, Round, Usage
from kernel_wait.keeper.state import wall_clock

# 看板一轮的间隔：top 的刷新量级。一轮只是每一生读三个 cgroup 文件，很便宜。
BOARD_SECONDS = 2.0

_MIB = 1 << 20


@dataclass(frozen=True)
class Life:
    """看板要读的一生：它的 cgroup 目录，以及它是第几次拉起。由监督记下，看板的来源只读它。"""

    launch: int
    cgroup: Path


# 名字到它此刻的那一生。监督在交回进程就绪之前记下、重启或回收之前摘掉；进程自己退出时留着：那一生派生的进程还在
# cgroup 里，看板照样读。读数的次数来自这里，不在事务外读 kernel 对象的属性：重启命令刚把 launch 加一时，cgroup 还是
# 旧的那一生，两样从同一处来才对得上（docs/explanation/design.rst 的“看板：守护者去问，大家来看”）。
type Lives = dict[str, Life]


async def rounds(lives: Mapping[str, Life], seconds: float) -> AsyncIterator[Round]:
    """看板的来源：每 ``seconds`` 秒读一遍每一生的 cgroup，不经过 kernel 与格子；再读一遍主机。

    CPU 是两轮之间的用量之差：每一生的第一轮还没有可比的上一次，为 None；主机的第一轮同理，不交。
    """

    previous: dict[Path, tuple[int, float]] = {}
    # psutil 的第一次调用只记下起点。
    psutil.cpu_percent(None)
    first = True
    while True:
        answers: dict[str, Usage] = {}
        sampled: dict[Path, tuple[int, float]] = {}
        for name, life in list(lives.items()):
            reading = await _cgroup_reading(life.cgroup)
            if reading is None:
                continue
            memory, used = reading
            now = anyio.current_time()
            sampled[life.cgroup] = (used, now)
            cpu: float | None = None
            if (last := previous.get(life.cgroup)) is not None and now > last[1]:
                cpu = round((used - last[0]) / ((now - last[1]) * 1e6) * 100, 1)
            answers[name] = Usage(launch=life.launch, memory_mib=round(memory / _MIB), cpu_percent=cpu, at=wall_clock())
        # 只留这一轮读到的：收走了的一生离开这里。
        previous = sampled
        yield Round(answers, None if first else _machine())
        first = False
        await anyio.sleep(seconds)


async def _cgroup_reading(cgroup: Path) -> tuple[int, int] | None:
    """一生的 cgroup 此刻的（工作集字节数, CPU 累计微秒）；scope 已经被 systemd 收走时为 None。

    工作集是 ``memory.current`` 减去 ``memory.stat`` 的 ``inactive_file``：不活跃的文件页随时可以回收，写过一个大文件不该
    显得占了那么多（docker stats 与 Kubernetes 的同一个口径）。
    """

    directory = anyio.Path(cgroup)
    try:
        current = int(await (directory / "memory.current").read_text())
        memory = _fields(await (directory / "memory.stat").read_text())
        cpu = _fields(await (directory / "cpu.stat").read_text())
    except FileNotFoundError:
        return None
    return max(current - memory["inactive_file"], 0), cpu["usage_usec"]


def _fields(text: str) -> dict[str, int]:
    """``memory.stat`` 与 ``cpu.stat`` 的一行一项：``名字 数``。"""

    return {key: int(value) for key, value in (line.split() for line in text.splitlines())}


def _machine() -> Machine:
    memory = psutil.virtual_memory()
    return Machine(
        available_mib=round(memory.available / _MIB),
        total_mib=round(memory.total / _MIB),
        cpu_percent=round(psutil.cpu_percent(None), 1),
    )
