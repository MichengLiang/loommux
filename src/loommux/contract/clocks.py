"""两只钟：几点用墙上的，多久用睡着时会停的（:ref:`时刻用墙上的钟，时长不算睡着的那一段`）。

电脑睡着时单调钟停住，墙上的钟醒来以后一步跳过去。所以同时读两只，两次读数之间墙上多走的，就是睡着的。多少秒以上才算睡着、
睡着的怎样从耗时里减掉，只写在这里：守护者记哪一格跨过了睡眠，观察者量自己等了多久，醒来那一页与日志算干活的时间，都照它。
页面的那一份在 ``web/src/biz/duration.ts``。
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import UTC, datetime

# 墙上的钟一下子多走了这么多秒，才算睡过：校时也会拨一两秒。
ASLEEP_FROM = 5.0


@dataclass(frozen=True)
class Reading:
    """同一刻的两只钟：墙上的时刻（带时区），与单调钟走到的秒数。"""

    wall: datetime
    ticks: float


def read() -> Reading:
    """此刻的两只钟。"""

    return Reading(datetime.now(UTC), time.monotonic())


def asleep_between(earlier: Reading, later: Reading) -> float:
    """两次读数之间睡了多少秒；没睡过是 0。墙上的钟被往回拨，或只差几秒，都不算睡过。"""

    skipped = (later.wall - earlier.wall).total_seconds() - (later.ticks - earlier.ticks)
    return round(skipped, 3) if skipped >= ASLEEP_FROM else 0.0


def worked(started: datetime | None, ended: datetime | None, asleep: float) -> float | None:
    """干活干了多少秒：两个时刻之差，减去中间睡着的。

    少一个时刻（排队时就丢了、被中止）时没有。墙上的钟中途被往回拨过，结束会早于开始，算 0。"""

    if started is None or ended is None:
        return None
    return max((ended - started).total_seconds() - asleep, 0.0)
