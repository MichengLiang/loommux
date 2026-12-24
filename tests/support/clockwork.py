"""拨得动的两只钟：让电脑睡一觉、有人校时，都不用真的等（:ref:`时刻用墙上的钟，时长不算睡着的那一段`）。

它自己就是一个读数的函数，交给收读数的地方，或用 ``monkeypatch`` 换掉 ``clocks.read``。
"""

from datetime import UTC, datetime, timedelta

from loommux.contract.clocks import Reading

# 与 2026-12-23 那一次同一个时刻：19:02 合上盖子。
DUSK = datetime(2026, 12, 23, 11, 0, tzinfo=UTC)


class Clockwork:
    """墙上的钟 ``wall`` 与单调钟 ``ticks``，由测试拨着走。"""

    def __init__(self, wall: datetime = DUSK) -> None:
        self.wall = wall
        self.ticks = 1000.0

    def __call__(self) -> Reading:
        return Reading(self.wall, self.ticks)

    def runs(self, seconds: float) -> datetime:
        """平常过了这么久，两只一起走；交回此刻墙上的钟。"""

        self.ticks += seconds
        return self.moves(seconds)

    def moves(self, seconds: float) -> datetime:
        """只有墙上的钟动：电脑睡了这么久，或有人把它拨了这么多（往回是负的）；交回此刻墙上的钟。"""

        self.wall += timedelta(seconds=seconds)
        return self.wall
