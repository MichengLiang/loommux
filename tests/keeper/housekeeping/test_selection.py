"""筛选（:ref:`最后操作与回收`与“在场”）：哪些行合一个条件，下一行什么时候合上。用固定时间测。

见 :ref:`一组 kernel：号就是组，回收带走子树`、:ref:`在场：有人一直踩，就别收`。

证明的规格：:ref:`筛选`。
"""

import math
from datetime import UTC, datetime, timedelta

import pytest

from loommux.contract.refusals import AwayUndeclaredError
from loommux.keeper.housekeeping.selection import Filter, Household, Sight, household, matching, sights_of, until_next

NOW = datetime(2026, 11, 28, 12, 0, tzinfo=UTC)


def ago(minutes: float) -> datetime:
    return NOW - timedelta(minutes=minutes)


SIGHTS = {
    "old": Sight(ago(90), running=False, status="idle"),
    "fresh": Sight(ago(10), running=False, status="idle"),
    "busy": Sight(ago(120), running=True, status="busy"),
    "dead": Sight(ago(61), running=False, status="dead"),
    "leaving": Sight(ago(300), running=False, status="stopping"),
}


def names(condition: Filter) -> list[str]:
    return [pick["kernel"] for pick in matching(SIGHTS, "undeclared", condition, NOW)]


@pytest.mark.parametrize(
    ("condition", "expected"),
    [
        (Filter(idle_minutes=60, away_minutes=None, running="exclude"), ["old", "dead"]),
        (Filter(idle_minutes=60, away_minutes=None, running="include"), ["old", "busy", "dead"]),
        (Filter(idle_minutes=60, away_minutes=None, running="only"), ["busy"]),
        # 不按时间：手动挑的时候可以这样写；正在回收的不论怎样写都不选。
        (Filter(idle_minutes=None, away_minutes=None, running="include"), ["old", "fresh", "busy", "dead"]),
        (Filter(idle_minutes=None, away_minutes=None, running="only"), ["busy"]),
    ],
)
def test_a_row_matches_by_time_and_by_how_running_ones_are_treated(condition: Filter, expected: list[str]) -> None:
    assert names(condition) == expected


def test_a_pick_carries_the_last_operation_to_recycle_with() -> None:
    assert matching(SIGHTS, "undeclared", Filter(idle_minutes=60, away_minutes=None, running="exclude"), NOW)[0] == {
        "kernel": "old",
        "touched": ago(90),
    }


def test_the_next_change_is_the_earliest_row_still_ahead_by_time() -> None:
    # fresh 还差 50 分钟；old 与 dead 已经合上，由 matching 交出；在跑的被排除时不算，被包括时 busy 早已合上。
    assert until_next(SIGHTS, {"undeclared": Filter(idle_minutes=60, away_minutes=None, running="exclude")}, NOW) == 50 * 60
    assert (
        until_next({"busy": SIGHTS["busy"]}, {"undeclared": Filter(idle_minutes=60, away_minutes=None, running="exclude")}, NOW) == math.inf
    )
    assert (
        until_next({"fresh": SIGHTS["fresh"]}, {"undeclared": Filter(idle_minutes=60, away_minutes=None, running="only")}, NOW) == math.inf
    )
    # 没有策略、或不按时间：没有哪一行会因为时间合上。
    assert until_next(SIGHTS, {}, NOW) == math.inf
    assert until_next(SIGHTS, {"undeclared": Filter(idle_minutes=None, away_minutes=None, running="include")}, NOW) == math.inf


@pytest.mark.parametrize(("seconds_ago", "left"), [(3600, math.inf), (3599.5, 0.5)], ids=["due-this-very-moment", "half-a-second-to-go"])
def test_a_row_due_this_very_moment_is_no_longer_ahead(seconds_ago: float, left: float) -> None:
    # 到了的由 matching 交出，没到的由这里说还有几秒：每一刻恰好归一边。
    sights = {"4": Sight(ago(seconds_ago / 60), running=False, status="idle")}
    condition = Filter(idle_minutes=60, away_minutes=None, running="exclude")
    assert until_next(sights, {"undeclared": condition}, NOW) == pytest.approx(left)
    assert bool(matching(sights, "undeclared", condition, NOW)) is (left == math.inf)


def test_sights_come_from_the_board_rows() -> None:
    rows = {"1": {"touched": ago(1), "running": True, "status": "busy", "attendees": 1, "last_seen": ago(2), "memory_mib": 12}}
    assert sights_of(rows) == {"1": Sight(ago(1), running=True, status="busy", attendees=1, last_seen=ago(2))}


# 一组 kernel：一行按它的子树判，收掉它带走的就是这些。1/1 是 1 的孩子，1/1/1 是 1/1 的孩子；
# 11 只是号以 1 开头，不在 1 的组里。
GROUP = {
    "1": Sight(ago(180), running=False, status="idle"),
    "1/1": Sight(ago(5), running=False, status="idle"),
    "1/1/1": Sight(ago(200), running=False, status="idle"),
    "11": Sight(ago(200), running=False, status="idle"),
    "2": Sight(ago(180), running=False, status="idle"),
    "2/1": Sight(ago(190), running=True, status="busy"),
}


def test_a_row_is_judged_by_its_subtree() -> None:
    picked = matching(GROUP, "undeclared", Filter(idle_minutes=60, away_minutes=None, running="exclude"), NOW)
    # 1 自己闲了三小时，可组里 1/1 五分钟前刚被用过：组的主人还在用这组资源，1 不合；被忘了的 1/1/1 自己合上。
    # 2 闲着，可它的孩子 2/1 在跑：收掉 2 会带走在跑的 2/1，在跑的不选时 2 不合。
    assert [pick["kernel"] for pick in picked] == ["1/1/1", "11"]
    assert [
        pick["kernel"] for pick in matching(GROUP, "undeclared", Filter(idle_minutes=60, away_minutes=None, running="include"), NOW)
    ] == [
        "1/1/1",
        "11",
        "2",
        "2/1",
    ]


def test_a_group_pick_carries_its_own_last_operation() -> None:
    # 回收时带上的是这一行自己的最后操作：kernel 对象在锁里只核得了自己的。
    picked = matching(GROUP, "undeclared", Filter(idle_minutes=None, away_minutes=None, running="include"), NOW)
    assert {pick["kernel"]: pick["touched"] for pick in picked}["1"] == ago(180)


def test_a_group_comes_due_when_its_latest_member_does() -> None:
    # 1 要等组里最晚的 1/1：60 - 5 = 55 分钟。
    group = {kernel: GROUP[kernel] for kernel in ("1", "1/1")}
    assert until_next(group, {"undeclared": Filter(idle_minutes=60, away_minutes=None, running="exclude")}, NOW) == 55 * 60


# 在场：行上带的是这一家的在场。3 一家有人声明过：3 的主人此刻按住着；
# 4 一家声明过、40 分钟前离开；5 从没声明过。
def seen(minutes: float, attendees: int = 0) -> dict[str, object]:
    return {"attendees": attendees, "last_seen": ago(minutes)}


def test_a_household_sums_its_holds_and_takes_its_latest_sight() -> None:
    entries = {"3": seen(50, attendees=1), "3/1": seen(5), "33": seen(1, attendees=2)}
    # 一家是号的第一节相同的那些：33 不在 3 一家。
    assert household(entries, "3/1/1") == Household(1, ago(5))
    assert household(entries, "5") == Household(0, None)


PRESENT = {
    "3": Sight(ago(300), running=False, status="idle", attendees=1, last_seen=ago(50)),
    "3/1": Sight(ago(300), running=False, status="idle", attendees=1, last_seen=ago(50)),
    "4": Sight(ago(10), running=False, status="idle", attendees=0, last_seen=ago(40)),
    "5": Sight(ago(300), running=False, status="idle"),
}


def test_the_declared_group_is_judged_by_how_long_ago_the_household_was_seen() -> None:
    # 按住着的一家不靠时间合上；离开 40 分钟的 4 合“离开 30 分钟”；没声明过的 5 不在这一组。
    picked = matching(PRESENT, "declared", Filter(idle_minutes=None, away_minutes=30, running="exclude"), NOW)
    assert [pick["kernel"] for pick in picked] == ["4"]
    assert [
        pick["kernel"] for pick in matching(PRESENT, "undeclared", Filter(idle_minutes=60, away_minutes=None, running="exclude"), NOW)
    ] == ["5"]
    # 两项都写是“且”：4 最后操作才 10 分钟。
    both = Filter(idle_minutes=60, away_minutes=30, running="exclude")
    assert matching(PRESENT, "declared", both, NOW) == []
    # 不按离开时，有声明的一组照最后操作判，按住着的也照收：在场只在写了离开时挡。
    assert [
        pick["kernel"] for pick in matching(PRESENT, "declared", Filter(idle_minutes=60, away_minutes=None, running="exclude"), NOW)
    ] == [
        "3",
        "3/1",
    ]


@pytest.mark.parametrize(("minutes", "due"), [(29.99, False), (30, True), (30.01, True)], ids=["just-before", "at-the-limit", "just-after"])
@pytest.mark.parametrize("counted", ["idle", "away"])
def test_a_row_comes_due_the_moment_its_time_reaches_the_limit(counted: str, minutes: float, due: bool) -> None:
    # 数的是最后操作还是离开，规矩相同：满了那么多分钟才合上。另一项时间放得很远，看得出数的是哪一项。
    long_ago = ago(300)
    if counted == "idle":
        sight = Sight(ago(minutes), running=False, status="idle", last_seen=long_ago)
        condition = Filter(idle_minutes=30, away_minutes=None, running="exclude")
    else:
        sight = Sight(long_ago, running=False, status="idle", last_seen=ago(minutes))
        condition = Filter(idle_minutes=None, away_minutes=30, running="exclude")
    assert [pick["kernel"] for pick in matching({"4": sight}, "declared", condition, NOW)] == (["4"] if due else [])


def test_away_is_refused_for_the_undeclared_group() -> None:
    with pytest.raises(AwayUndeclaredError):
        matching(PRESENT, "undeclared", Filter(idle_minutes=None, away_minutes=30, running="exclude"), NOW)


def test_the_next_change_takes_the_later_of_both_times_and_skips_a_held_household() -> None:
    # 4：离开 40 分钟、最后操作 10 分钟；“离开 60、且最后操作 60”要等两者都到，晚的是最后操作那一项：还差 50 分钟。
    # 3 一家按住着，不靠时间合上；5 不在这一组。
    policy = {"declared": Filter(idle_minutes=60, away_minutes=60, running="exclude")}
    assert until_next(PRESENT, policy, NOW) == 50 * 60
    assert until_next({"3": PRESENT["3"]}, {"declared": Filter(idle_minutes=None, away_minutes=1, running="include")}, NOW) == math.inf
