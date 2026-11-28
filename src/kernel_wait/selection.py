"""筛选：哪些 kernel 合一个条件。人在页面上挑、回收器照策略收，问的都是这一处。

挑的是同一种东西，只差谁来按回收：人自己按，或者守护者在有一行合条件时替他按（``docs/explanation/design.rst`` 的
“最后操作与回收”）。所以条件是一个值（:class:`Filter`），判断“这一行合不合它”只写在这里；看板的 ``select``、页面与
回收器都用它。
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from datetime import datetime, timedelta
from typing import Annotated, Any, Literal, NamedTuple, TypedDict

from annotated_types import Ge
from hypermorph import Description, Title

from kernel_wait.kernel import KernelStatus

# 普通赋值而不是 type 语句：命令行 serve 的 --recycle-running 拿它当选项的类型，Typer 读注解时不展开 TypeAliasType。
Running = Literal["exclude", "include", "only"]


class Filter(TypedDict):
    """一个筛选：最后操作超过多少分钟，在跑的怎样对待。正在回收的不论怎样写都不选：它已经在收了。"""

    idle_minutes: Annotated[
        Annotated[int, Ge(1)] | None,
        Title("最后操作超过（分钟）"),
        Description("最后一次被使用者操作以来过了这么多分钟；空着是不按时间筛"),
    ]
    running: Annotated[
        Running,
        Title("在跑的"),
        Description("前台一格、子壳一眼或一个运行中的监视算在跑：exclude 不选，include 也选，only 只选"),
    ]


class Pick(TypedDict):
    """合筛选的一行：它的名字，与回收时带上的那一刻（``recycle(seen=)``）。"""

    name: Annotated[str, Title("kernel")]
    touched: Annotated[datetime, Title("最后操作")]


class Sight(NamedTuple):
    """筛选从看板一行里看的几项：最后操作、在不在跑、状态。读数不在其中：它两秒一变，与合不合条件无关。"""

    touched: datetime
    running: bool
    status: KernelStatus


def sights_of(rows: Mapping[str, Mapping[str, Any]]) -> dict[str, Sight]:
    """看板的各行（``kernels``）里筛选要看的那几项。"""

    return {name: Sight(row["touched"], row["running"], row["status"]) for name, row in rows.items()}


def _apart_from_time(sight: Sight, condition: Filter) -> bool:
    """除了时间以外合不合：不在回收，在跑的照条件对待。"""

    if sight.status == "stopping":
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
    状态是这一行自己的（docs/explanation/design.rst 的“一组 kernel”）。没有孩子的 kernel，子树就是它自己。

    一组是一个使用者的：碰过孩子的只能是组的主人，那说明他还在用这组资源。子树的数在这里现算，看板不另存一份。
    """

    prefix = f"{name}/"
    members = [sight for other, sight in sights.items() if other == name or other.startswith(prefix)]
    return Sight(max(member.touched for member in members), any(member.running for member in members), sights[name].status)


def matching(sights: Mapping[str, Sight], condition: Filter, now: datetime) -> list[Pick]:
    """此刻合这个筛选的各行，带着它们的最后操作。

    一行合不合按它的子树判（:func:`_tree`）；交回的 ``touched`` 是这一行自己的：回收时带上它（``recycle(seen=)``），
    kernel 对象在锁里只核得了自己的最后操作。
    """

    minutes = condition["idle_minutes"]
    limit = None if minutes is None else timedelta(minutes=minutes)
    picks: list[Pick] = []
    for name, sight in sights.items():
        tree = _tree(sights, name)
        if _apart_from_time(tree, condition) and (limit is None or now - tree.touched >= limit):
            picks.append(Pick(name=name, touched=sight.touched))
    return picks


def until_next(sights: Mapping[str, Sight], condition: Filter | None, now: datetime) -> float:
    """离下一行合上这个筛选还有几秒；没有会合上的时为无穷。

    只有时间会让一行自己从不合变成合；在跑、状态与最后操作要变，看板的投影先变，等的一方据此重算。已经合上的不算：它们
    由 :func:`matching` 交出。
    """

    if condition is None or (minutes := condition["idle_minutes"]) is None:
        return math.inf
    limit = timedelta(minutes=minutes)
    trees = [_tree(sights, name) for name in sights]
    ahead = [(tree.touched + limit - now).total_seconds() for tree in trees if _apart_from_time(tree, condition)]
    return min((seconds for seconds in ahead if seconds > 0), default=math.inf)
