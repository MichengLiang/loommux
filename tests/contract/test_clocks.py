"""两只钟：两次读数之间睡了多久，与跑了的时间里干活的有多少（:ref:`时刻用墙上的钟，时长不算睡着的那一段`）。"""

from datetime import UTC, datetime, timedelta

import pytest
from clockwork import Clockwork

from loommux.contract import clocks

T0 = datetime(2026, 12, 23, 19, 0, tzinfo=UTC)


@pytest.mark.parametrize(
    ("moved", "asleep"),
    [
        (0, 0),
        (4.999, 0),
        (5, 5),
        (5401.6, 5401.6),
        (-3600, 0),
    ],
    ids=["awake", "just-under", "just-asleep", "a-lid-closed", "set-back"],
)
def test_sleep_is_what_the_wall_clock_gained_from_five_seconds_up(moved: float, asleep: float) -> None:
    clock = Clockwork()
    before = clock()
    clock.runs(30)
    clock.moves(moved)
    assert clocks.asleep_between(before, clock()) == asleep


def test_time_worked_leaves_out_the_sleep() -> None:
    ended = T0 + timedelta(seconds=5528.3)
    assert clocks.worked(T0, ended, 5401.6) == pytest.approx(126.7)
    assert clocks.worked(T0, ended, 0.0) == pytest.approx(5528.3)
    # 没开始就丢了的、还不知道几时结束的，说不出跑了多久。
    assert clocks.worked(None, ended, 0.0) is None and clocks.worked(T0, None, 0.0) is None
    # 钟在中途被往回拨过。
    assert clocks.worked(ended, T0, 0.0) == 0


def test_the_two_clocks_are_read_together() -> None:
    first, second = clocks.read(), clocks.read()
    assert first.wall.tzinfo is not None and first.ticks <= second.ticks
    assert clocks.asleep_between(first, second) == 0
