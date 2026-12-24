"""电脑睡过的每一觉：对钟、认出刚睡过一觉、说出一段时间里睡了多久（:ref:`时刻用墙上的钟，时长不算睡着的那一段`）。

守护者一本，各台 kernel 对象都问它。只记在内存里：守护者睡过的觉，它在的时候才有格子跨过它们。
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta

from loommux.contract import clocks


@dataclass(frozen=True)
class Sleep:
    """一觉。``began`` 是睡着以前最后一次对钟，``woke`` 是醒来以后发现它的那一次，都是墙上的钟；``seconds`` 是睡了多久。"""

    began: datetime
    woke: datetime
    seconds: float

    @property
    def middle(self) -> datetime:
        """正中间的那一刻。被跳过去的那一段墙上时间谁也没有活过，没有哪一格的时刻落在它附近：早于它的在睡前，晚于它的在醒后。"""

        return self.began + (self.woke - self.began) / 2


class Sleeps:
    """睡过的每一觉，照先后。

    要算的那一刻自己先对一次钟（:meth:`notice`）：醒来就结束的那一格，等不到下一次按时对钟。"""

    def __init__(self, read: Callable[[], clocks.Reading] | None = None) -> None:
        # 调用的那一刻才取 clocks.read：测试换掉它，经过这里的一切都跟着换。
        self._read = read or (lambda: clocks.read())
        self._last = self._read()
        self.all: list[Sleep] = []

    def notice(self) -> None:
        """对一次钟；自上一次以来睡过，就记下一觉。"""

        reading = self._read()
        if seconds := clocks.asleep_between(self._last, reading):
            self.all.append(Sleep(self._last.wall, reading.wall, seconds))
        # 不到门槛的一点差在这里丢掉，不攒着：攒够几次校时，会凭空多出一觉。
        self._last = reading

    def asleep(self, started: datetime, ended: datetime | None = None) -> float:
        """从 ``started`` 到 ``ended`` 睡了多少秒；``ended`` 不给就是到此刻。"""

        self.notice()
        return round(sum(each.seconds for each in self.all if started < each.middle and (ended is None or each.middle < ended)), 3)

    def back(self, at: datetime, seconds: float) -> datetime:
        """从 ``at`` 往前推 ``seconds`` 秒，那时是墙上的几点；这几秒是单调钟量的，推过一觉时，把那一觉也跨过去。"""

        # 没有先跑过的，开始就是这一刻。往下走会去猜它在一觉的哪一边：睡醒不到一秒登记的，会被推到睡着以前。
        if not seconds:
            return at
        self.notice()
        moment = at - timedelta(seconds=seconds)
        for each in reversed(self.all):
            if each.middle >= at:
                continue
            slept = timedelta(seconds=each.seconds)
            # 推到了醒来以前，才算跨过。睡前的那一刻在墙上要再早一觉那么长，两种说法的正中间落在这一觉的哪一边，就是哪一种。
            if moment - slept / 2 >= each.middle:
                break
            moment -= slept
        return moment
