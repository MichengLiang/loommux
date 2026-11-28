"""筛选（docs/explanation/design.rst 的“最后操作与回收”）：哪些行合一个条件，下一行什么时候合上。用固定时间测。"""

import math
from datetime import UTC, datetime, timedelta

import pytest

from kernel_wait.selection import Filter, Sight, matching, sights_of, until_next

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
    return [pick["name"] for pick in matching(SIGHTS, condition, NOW)]


@pytest.mark.parametrize(
    ("condition", "expected"),
    [
        (Filter(idle_minutes=60, running="exclude"), ["old", "dead"]),
        (Filter(idle_minutes=60, running="include"), ["old", "busy", "dead"]),
        (Filter(idle_minutes=60, running="only"), ["busy"]),
        # 不按时间：手动挑的时候可以这样写；正在回收的不论怎样写都不选。
        (Filter(idle_minutes=None, running="include"), ["old", "fresh", "busy", "dead"]),
        (Filter(idle_minutes=None, running="only"), ["busy"]),
    ],
)
def test_a_row_matches_by_time_and_by_how_running_ones_are_treated(condition: Filter, expected: list[str]) -> None:
    assert names(condition) == expected


def test_a_pick_carries_the_last_operation_to_recycle_with() -> None:
    assert matching(SIGHTS, Filter(idle_minutes=60, running="exclude"), NOW)[0] == {"name": "old", "touched": ago(90)}


def test_the_next_change_is_the_earliest_row_still_ahead_by_time() -> None:
    # fresh 还差 50 分钟；old 与 dead 已经合上，由 matching 交出；在跑的被排除时不算，被包括时 busy 早已合上。
    assert until_next(SIGHTS, Filter(idle_minutes=60, running="exclude"), NOW) == 50 * 60
    assert until_next({"busy": SIGHTS["busy"]}, Filter(idle_minutes=60, running="exclude"), NOW) == math.inf
    assert until_next({"fresh": SIGHTS["fresh"]}, Filter(idle_minutes=60, running="only"), NOW) == math.inf
    # 没有策略、或不按时间：没有哪一行会因为时间合上。
    assert until_next(SIGHTS, None, NOW) == math.inf
    assert until_next(SIGHTS, Filter(idle_minutes=None, running="include"), NOW) == math.inf


def test_sights_come_from_the_board_rows() -> None:
    rows = {"a": {"touched": ago(1), "running": True, "status": "busy", "memory_mib": 12}}
    assert sights_of(rows) == {"a": Sight(ago(1), running=True, status="busy")}


# 一组 kernel（design.rst 的“一组 kernel”）：一行按它的子树判，收掉它带走的就是这些。ab 是 a 的孩子，abc 是 ab 的孩子；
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
    picked = matching(GROUP, Filter(idle_minutes=60, running="exclude"), NOW)
    # a 自己闲了三小时，可组里 a/b 五分钟前刚被用过：组的主人还在用这组资源，a 不合；被忘了的 a/b/c 自己合上。
    # p 闲着，可它的孩子 p/q 在跑：收掉 p 会带走在跑的 p/q，在跑的不选时 p 不合。
    assert [pick["name"] for pick in picked] == ["a/b/c", "ax"]
    assert [pick["name"] for pick in matching(GROUP, Filter(idle_minutes=60, running="include"), NOW)] == ["a/b/c", "ax", "p", "p/q"]


def test_a_group_pick_carries_its_own_last_operation() -> None:
    # 回收时带上的是这一行自己的最后操作：kernel 对象在锁里只核得了自己的。
    picked = matching(GROUP, Filter(idle_minutes=None, running="include"), NOW)
    assert {pick["name"]: pick["touched"] for pick in picked}["a"] == ago(180)


def test_a_group_comes_due_when_its_latest_member_does() -> None:
    # a 要等组里最晚的 a/b：60 - 5 = 55 分钟。
    group = {name: GROUP[name] for name in ("a", "a/b")}
    assert until_next(group, Filter(idle_minutes=60, running="exclude"), NOW) == 55 * 60
