"""筛选（:ref:`最后操作与回收`与“在场”）：哪些行合一个条件，下一行什么时候合上。用固定时间测。

见 :ref:`一组 kernel：号就是组，回收带走子树`、:ref:`在场：有人一直踩，就别收`。

证明的规格：:ref:`筛选`。
"""

import math
from datetime import UTC, datetime, timedelta

import pytest

from loommux.contract.refusals import AwayUndeclaredError
from loommux.keeper.selection import Filter, Household, Sight, household, matching, sights_of, until_next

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


def test_sights_come_from_the_board_rows() -> None:
    rows = {"a": {"touched": ago(1), "running": True, "status": "busy", "attendees": 1, "last_seen": ago(2), "memory_mib": 12}}
    assert sights_of(rows) == {"a": Sight(ago(1), running=True, status="busy", attendees=1, last_seen=ago(2))}


# 一组 kernel：一行按它的子树判，收掉它带走的就是这些。ab 是 a 的孩子，abc 是 ab 的孩子；
# “ax” 只是名字以 a 开头，不在 a 的组里。
GROUP = {
    "a": Sight(ago(180), running=False, status="idle"),
    "a/b": Sight(ago(5), running=False, status="idle"),
    "a/b/c": Sight(ago(200), running=False, status="idle"),
    "ax": Sight(ago(200), running=False, status="idle"),
    "p": Sight(ago(180), running=False, status="idle"),
    "p/q": Sight(ago(190), running=True, status="busy"),
}


def test_a_row_is_judged_by_its_subtree() -> None:
    picked = matching(GROUP, "undeclared", Filter(idle_minutes=60, away_minutes=None, running="exclude"), NOW)
    # a 自己闲了三小时，可组里 a/b 五分钟前刚被用过：组的主人还在用这组资源，a 不合；被忘了的 a/b/c 自己合上。
    # p 闲着，可它的孩子 p/q 在跑：收掉 p 会带走在跑的 p/q，在跑的不选时 p 不合。
    assert [pick["kernel"] for pick in picked] == ["a/b/c", "ax"]
    assert [
        pick["kernel"] for pick in matching(GROUP, "undeclared", Filter(idle_minutes=60, away_minutes=None, running="include"), NOW)
    ] == [
        "a/b/c",
        "ax",
        "p",
        "p/q",
    ]


def test_a_group_pick_carries_its_own_last_operation() -> None:
    # 回收时带上的是这一行自己的最后操作：kernel 对象在锁里只核得了自己的。
    picked = matching(GROUP, "undeclared", Filter(idle_minutes=None, away_minutes=None, running="include"), NOW)
    assert {pick["kernel"]: pick["touched"] for pick in picked}["a"] == ago(180)


def test_a_group_comes_due_when_its_latest_member_does() -> None:
    # a 要等组里最晚的 a/b：60 - 5 = 55 分钟。
    group = {name: GROUP[name] for name in ("a", "a/b")}
    assert until_next(group, {"undeclared": Filter(idle_minutes=60, away_minutes=None, running="exclude")}, NOW) == 55 * 60


# 在场：行上带的是这一家的在场。m 一家有人声明过：m 的主人此刻按住着；
# n 一家声明过、40 分钟前离开；u 从没声明过。
def seen(minutes: float, attendees: int = 0) -> dict[str, object]:
    return {"attendees": attendees, "last_seen": ago(minutes)}


def test_a_household_sums_its_holds_and_takes_its_latest_sight() -> None:
    entries = {"m": seen(50, attendees=1), "m/x": seen(5), "mx": seen(1, attendees=2)}
    # 一家是身份的第一节相同的那些：mx 不在 m 一家。
    assert household(entries, "m/x/y") == Household(1, ago(5))
    assert household(entries, "u") == Household(0, None)


PRESENT = {
    "m": Sight(ago(300), running=False, status="idle", attendees=1, last_seen=ago(50)),
    "m/build": Sight(ago(300), running=False, status="idle", attendees=1, last_seen=ago(50)),
    "n": Sight(ago(10), running=False, status="idle", attendees=0, last_seen=ago(40)),
    "u": Sight(ago(300), running=False, status="idle"),
}


def test_the_declared_group_is_judged_by_how_long_ago_the_household_was_seen() -> None:
    # 按住着的一家不靠时间合上；离开 40 分钟的 n 合“离开 30 分钟”；没声明过的 u 不在这一组。
    picked = matching(PRESENT, "declared", Filter(idle_minutes=None, away_minutes=30, running="exclude"), NOW)
    assert [pick["kernel"] for pick in picked] == ["n"]
    assert [
        pick["kernel"] for pick in matching(PRESENT, "undeclared", Filter(idle_minutes=60, away_minutes=None, running="exclude"), NOW)
    ] == ["u"]
    # 两项都写是“且”：n 最后操作才 10 分钟。
    both = Filter(idle_minutes=60, away_minutes=30, running="exclude")
    assert matching(PRESENT, "declared", both, NOW) == []
    # 不按离开时，有声明的一组照最后操作判，按住着的也照收：在场只在写了离开时挡。
    assert [
        pick["kernel"] for pick in matching(PRESENT, "declared", Filter(idle_minutes=60, away_minutes=None, running="exclude"), NOW)
    ] == [
        "m",
        "m/build",
    ]


def test_away_is_refused_for_the_undeclared_group() -> None:
    with pytest.raises(AwayUndeclaredError):
        matching(PRESENT, "undeclared", Filter(idle_minutes=None, away_minutes=30, running="exclude"), NOW)


def test_the_next_change_takes_the_later_of_both_times_and_skips_a_held_household() -> None:
    # n：离开 40 分钟、最后操作 10 分钟；“离开 60、且最后操作 60”要等两者都到，晚的是最后操作那一项：还差 50 分钟。
    # m 一家按住着，不靠时间合上；u 不在这一组。
    policy = {"declared": Filter(idle_minutes=60, away_minutes=60, running="exclude")}
    assert until_next(PRESENT, policy, NOW) == 50 * 60
    assert until_next({"m": PRESENT["m"]}, {"declared": Filter(idle_minutes=None, away_minutes=1, running="include")}, NOW) == math.inf
