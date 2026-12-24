"""看板的读数：照监督记下的每一生读它的边界，再读主机；一台读不出，只少它这一台。

见 :ref:`看板：守护者去问，大家来看`、:ref:`一台出错，只淹这一台`。
"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator, Mapping
from dataclasses import dataclass

import anyio
import psutil

from loommux.contract import logs
from loommux.keeper.housekeeping.board import Machine, Round, Usage
from loommux.keeper.kernel_object.state import wall_clock
from loommux.platforms.keeper import Boundary

_log = logging.getLogger(__name__)

# 看板一轮的间隔：top 的刷新量级。一轮只是每一生读一次边界（Linux 上是三个 cgroup 文件），很便宜。
BOARD_SECONDS = 2.0

_MIB = 1 << 20


@dataclass(frozen=True)
class Life:
    """看板要读的一生：它的边界，以及它是第几次拉起。由监督记下，看板的来源只读它。"""

    launch: int
    boundary: Boundary


# 号到它此刻的那一生。监督在交回进程就绪之前记下、重启或回收之前摘掉；进程自己退出时留着：那一生派生的进程还在
# 它的边界里，看板照样读。读数的次数来自这里，不在事务外读 kernel 对象的属性：重启命令刚把 launch 加一时，边界还是
# 旧的那一生，两样从同一处来才对得上。
type Lives = dict[str, Life]


async def rounds(lives: Mapping[str, Life], seconds: float) -> AsyncIterator[Round]:
    """看板的来源：每 ``seconds`` 秒读一遍每一生的边界，不经过 kernel 与格子；再读一遍主机。

    CPU 是两轮之间的用量之差：每一生的第一轮还没有可比的上一次，为 None；主机的第一轮同理，不交。
    """

    previous: dict[Boundary, tuple[int, float]] = {}
    # 此刻正读不出的边界：开始读不出的那一轮才写日志。
    unread: set[Boundary] = set()
    # psutil 的第一次调用只记下起点。
    psutil.cpu_percent(None)
    first = True
    while True:
        answers: dict[str, Usage] = {}
        sampled: dict[Boundary, tuple[int, float]] = {}
        for kernel, life in list(lives.items()):
            reading = await _usage(kernel, life, unread)
            if reading is None:
                continue
            memory, used = reading
            now = anyio.current_time()
            sampled[life.boundary] = (used, now)
            cpu: float | None = None
            if (last := previous.get(life.boundary)) is not None and now > last[1]:
                cpu = round((used - last[0]) / ((now - last[1]) * 1e6) * 100, 1)
            answers[kernel] = Usage(launch=life.launch, memory_mib=round(memory / _MIB), cpu_percent=cpu, at=wall_clock())
        # 只留这一轮读到的：收走了的一生离开这里。
        previous = sampled
        unread.intersection_update(life.boundary for life in lives.values())
        yield Round(answers, None if first else _machine())
        first = False
        await anyio.sleep(seconds)


async def _usage(kernel: str, life: Life, unread: set[Boundary]) -> tuple[int, int] | None:
    """这一台这一轮的用量；边界已经没了，或者读不出，都是 None。开始读不出时记进 ``unread`` 并写一条日志。"""

    try:
        # 读法由平台定，可能要读文件、遍历进程：放进线程，不占事件循环。
        reading = await anyio.to_thread.run_sync(life.boundary.usage)
    except Exception as error:  # noqa: BLE001 - 写进日志：冒出去，整块看板的来源就坏了，别的 kernel 的读数也跟着停住
        if life.boundary not in unread:
            unread.add(life.boundary)
            logs.event(_log, "kernel.unread", kernel=kernel, launch=life.launch, error=error)
        return None
    unread.discard(life.boundary)
    return reading


def _machine() -> Machine:
    memory = psutil.virtual_memory()
    return Machine(
        available_mib=round(memory.available / _MIB),
        total_mib=round(memory.total / _MIB),
        cpu_percent=round(psutil.cpu_percent(None), 1),
    )
