"""筛选：哪些 kernel 合一个条件。人在页面上挑、回收器照策略收，问的都是这一处。

挑的是同一种东西，只差谁来按回收：人自己按，或者守护者在有一行合条件时替他按（``docs/explanation/design.rst`` 的
“最后操作与回收”）。所以条件是一个值（:class:`Filter`），判断“这一行合不合它”只写在这里；看板的 ``select``、页面与
回收器都用它。

筛选总是对一组说的：有人声明过在场的一家，与没有的（design.rst 的“在场：有人一直踩，就别收”）。“一家”怎样数在场也只写在
这里（:func:`household`），看板投影在场簿时用它，行上带的就是这一家的数。
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from datetime import datetime, timedelta
from typing import Annotated, Any, Literal, NamedTuple, NotRequired, TypedDict

from annotated_types import Ge
from hypermorph import Description, Title

from kernel_wait.kernel import KernelStatus

# 普通赋值而不是 type 语句：命令行 serve 的 --recycle-running 拿它当选项的类型，Typer 读注解时不展开 TypeAliasType。
Running = Literal["exclude", "include", "only"]
# 有没有人声明过在场：没声明过是没有信号，不是人走了，所以两组看的时间不同（design.rst 的“在场”）。
Group = Literal["declared", "undeclared"]


class Filter(TypedDict):
    """一个筛选：最后操作超过多少分钟，离开超过多少分钟，在跑的怎样对待。正在回收的不论怎样写都不选：它已经在收了。"""

    idle_minutes: Annotated[
        Annotated[int, Ge(1)] | None,
        Title("最后操作超过（分钟）"),
        Description("最后一次被使用者操作以来过了这么多分钟；空着是不按它筛"),
    ]
    # 可以不写：没声明过的一组用不上它，老写法照旧成立。
    away_minutes: NotRequired[
        Annotated[
            Annotated[int, Ge(1)] | None,
            Title("离开超过（分钟）"),
            Description("此刻这一家没人按住，离最晚一次见到人过了这么多分钟；只对有声明的一组；空着是不按它筛"),
        ]
    ]
    running: Annotated[
        Running,
        Title("在跑的"),
        Description("前台一格、子壳一眼或一个运行中的监视算在跑：exclude 不选，include 也选，only 只选"),
    ]


class AwayUndeclaredError(ValueError):
    """筛选对没声明的一组写了离开多久：那一组从没有人声明过在场，没有离开的时刻。"""


class Pick(TypedDict):
    """合筛选的一行：它的名字，与回收时带上的那一刻（``recycle(seen=)``）。"""

    name: Annotated[str, Title("kernel")]
    touched: Annotated[datetime, Title("最后操作")]


class Sight(NamedTuple):
    """筛选从看板一行里看的几项：最后操作、在不在跑、状态，与这一家的在场。读数不在其中：它两秒一变，与合不合条件无关。

    ``last_seen`` 为 None 是这一家没声明过在场，这一行在没声明的一组。
    """

    touched: datetime
    running: bool
    status: KernelStatus
    attendees: int = 0
    last_seen: datetime | None = None


class Household(NamedTuple):
    """一家的在场：此刻按住的有几处，最近一次见到人的时刻（None 是这一家没人声明过）。"""

    attendees: int
    last_seen: datetime | None


def family(name: str) -> str:
    """一家：身份的第一节。``a``、``a/build``、``a/build/x`` 是一家（design.rst 的“在场”的“按一家算”）。"""

    return name.partition("/")[0]


def household(entries: Mapping[str, Mapping[str, Any]], name: str) -> Household:
    """这一行所在的那一家在场簿上的数：按住数相加，最后见到取最晚的。

    声明的是人：主刀按住自己的主 kernel，它的孩子与父亲都还在用，所以不按子树、按一家。
    """

    home = family(name)
    members = [entry for member, entry in entries.items() if family(member) == home]
    seen = [entry["last_seen"] for entry in members]
    return Household(sum(entry["attendees"] for entry in members), max(seen) if seen else None)


def group_of(sight: Sight) -> Group:
    return "undeclared" if sight.last_seen is None else "declared"


def sights_of(rows: Mapping[str, Mapping[str, Any]]) -> dict[str, Sight]:
    """看板的各行（``kernels``）里筛选要看的那几项。"""

    return {name: Sight(row["touched"], row["running"], row["status"], row["attendees"], row["last_seen"]) for name, row in rows.items()}


def check(group: Group, condition: Filter) -> None:
    """离开只对有声明的一组有意义：对没声明的一组写了它就拒收。"""

    if group == "undeclared" and condition.get("away_minutes") is not None:
        raise AwayUndeclaredError("没声明过在场的一组没有离开的时刻：离开多久只对有声明的一组写；这一组看最后操作")


def _apart_from_time(sight: Sight, condition: Filter) -> bool:
    """除了时间以外合不合：不在回收，在跑的照条件对待；写了离开多久时，这一家此刻没人按住。"""

    if sight.status == "stopping":
        return False
    if condition.get("away_minutes") is not None and sight.attendees > 0:
        return False
    match condition["running"]:
        case "exclude":
            return not sight.running
        case "only":
            return sight.running
        case "include":
            return True


def _tree(sights: Mapping[str, Sight], name: str) -> Sight:
    """收掉这一行带走的子树（它自己，与身份以 ``它/`` 开头的各行）：最后操作取其中最晚的，在跑看其中有没有一个在跑；
    状态与在场是这一行自己的——在场已经是这一家的数（docs/explanation/design.rst 的“一组 kernel”）。没有孩子的 kernel，
    子树就是它自己。

    一组是一个使用者的：碰过孩子的只能是组的主人，那说明他还在用这组资源。子树的数在这里现算，看板不另存一份。
    """

    prefix = f"{name}/"
    members = [sight for other, sight in sights.items() if other == name or other.startswith(prefix)]
    own = sights[name]
    return own._replace(touched=max(member.touched for member in members), running=any(member.running for member in members))


def _due(tree: Sight, condition: Filter) -> datetime | None:
    """这一行因为时间合上的那一刻：写了的几项时间都到，取其中晚的；一项都没写为 None。"""

    moments: list[datetime] = []
    if (idle := condition["idle_minutes"]) is not None:
        moments.append(tree.touched + timedelta(minutes=idle))
    if (away := condition.get("away_minutes")) is not None:
        # 有声明的一组才写它（check），所以这一家有最后见到。
        assert tree.last_seen is not None
        moments.append(tree.last_seen + timedelta(minutes=away))
    return max(moments) if moments else None


def _members(sights: Mapping[str, Sight], group: Group) -> list[str]:
    return [name for name, sight in sights.items() if group_of(sight) == group]


def matching(sights: Mapping[str, Sight], group: Group, condition: Filter, now: datetime) -> list[Pick]:
    """此刻这一组里合这个筛选的各行，带着它们的最后操作。

    一行合不合按它的子树判（:func:`_tree`）；交回的 ``touched`` 是这一行自己的：回收时带上它（``recycle(seen=)``），
    kernel 对象在锁里只核得了自己的最后操作。

    :raises AwayUndeclaredError: 对没声明的一组写了离开多久。
    """

    check(group, condition)
    picks: list[Pick] = []
    for name in _members(sights, group):
        tree = _tree(sights, name)
        due = _due(tree, condition)
        if _apart_from_time(tree, condition) and (due is None or due <= now):
            picks.append(Pick(name=name, touched=sights[name].touched))
    return picks


def due(sights: Mapping[str, Sight], policy: Mapping[Group, Filter], now: datetime) -> list[Pick]:
    """按一份策略（每组至多一条筛选），此刻每一组里合它那一条的各行：回收器照它收。"""

    return [pick for group, condition in policy.items() for pick in matching(sights, group, condition, now)]


def until_next(sights: Mapping[str, Sight], policy: Mapping[Group, Filter], now: datetime) -> float:
    """离下一行合上它那一组的筛选还有几秒；没有会合上的时为无穷。

    只有时间会让一行自己从不合变成合；在跑、状态、最后操作与在场要变，看板的投影先变，等的一方据此重算。已经合上的
    不算：它们由 :func:`matching` 交出。这一家有人按住时，时间不会让它合上。
    """

    ahead: list[float] = []
    for group, condition in policy.items():
        for name in _members(sights, group):
            tree = _tree(sights, name)
            if _apart_from_time(tree, condition) and (due := _due(tree, condition)) is not None:
                ahead.append((due - now).total_seconds())
    return min((seconds for seconds in ahead if seconds > 0), default=math.inf)
