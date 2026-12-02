"""``daemon`` 对象：申请 kernel 的地方，与自动回收存下的策略。

见 :ref:`最后操作与回收`、:ref:`kernel 里的 Kernels：每一生知道自己是谁、守护者在哪`。
"""

from __future__ import annotations

import functools
import logging
import os
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Annotated

from annotated_types import MinLen
from hypermorph import Description, DuplicateObjectError, LiveObject, Title, modifies, state_field
from pydantic import TypeAdapter

from kernel_wait.contract import logs
from kernel_wait.contract.refusals import AwayUndeclaredError, NameTakenError, NoParentError, SlashInNameError, TimelessPolicyError
from kernel_wait.keeper.selection import Filter, Group, check

type Policy = dict[Group, Filter]

_log = logging.getLogger(__name__)


def _rule(group: Group, condition: Filter) -> Filter:
    """存成自动回收的一条必须有时间（:ref:`最后操作与回收`）；手动挑时没有这一条，人看着结果才按。

    离开只对有声明的一组有意义（``selection.check``）。"""

    check(group, condition)
    if condition["idle_minutes"] is None and condition["away_minutes"] is None:
        raise TimelessPolicyError(
            "自动回收的筛选要写时间（最后操作或离开超过多少分钟）：没有时间，每个 kernel 一申请就合上，存下来就是一开就收"
        )
    return condition


def checked_policy(policy: Mapping[Group, Filter] | None) -> Policy:
    """托管时交进来的策略。

    经客户端设定时 Runtime 照 ``Filter`` 的声明校验（分钟数不小于 1）；直接构造 ``Daemon`` 不经过
    Runtime，这里照同一份声明再校验一次：0 分钟写了时间，“要写时间”那一条拦不住它，存下来同样是一开就收。"""

    return {group: _rule(group, _filter().validate_python(condition)) for group, condition in (policy or {}).items()}


@functools.cache
def _filter() -> TypeAdapter[Filter]:
    return TypeAdapter(Filter)


class Daemon(LiveObject):
    """守护者：申请 kernel 的地方。kernel 在 Runtime 的目录里，名字就是对象身份。"""

    public_errors = (NameTakenError, SlashInNameError, NoParentError, TimelessPolicyError, AwayUndeclaredError)

    python: Annotated[str, Title("解释器"), Description("启动 kernel 的解释器，就是守护者自己的")] = ""
    startup: Annotated[list[str], Title("开机文件"), Description("每个 kernel 开机与重启时依次执行")] = state_field(default_factory=list)
    # 默认关：回收撤不回来，变量与这一生的历史随之没了。
    recycle_when: Annotated[
        Policy,
        Title("自动回收"),
        Description("每组至多一条存下来的筛选，合它的 kernel 由守护者收掉；没写的那一组不自动收"),
    ] = state_field(default_factory=dict)
    # 门由宿主开，应用看不见它：地址由宿主交进来。
    url: Annotated[
        str | None,
        Title("地址"),
        Description("kernel 里的 Kernels 连回来的地址，拉起每一生时交给它；空着时 kernel 里用不了 Kernels"),
    ] = None

    def __init__(
        self,
        *,
        python: str,
        startup: list[str],
        open_kernel: Callable[[str, str, str | None], None],
        recycle_when: Mapping[Group, Filter] | None = None,
        url: str | None = None,
    ) -> None:
        self.python = python
        self.startup = startup
        self.recycle_when = checked_policy(recycle_when)
        self.url = url
        self._open_kernel = open_kernel

    def create(
        self,
        name: Annotated[str, MinLen(1), Title("名字")],
        cwd: Annotated[str | None, Title("工作目录")] = None,
        parent: Annotated[str | None, Title("放进哪一组")] = None,
    ) -> None:
        """申请一个 kernel。

        当场打开身份为 name 的 kernel 对象（启动中），由监督拉起进程；进程起不来时它变成"没能启动"，原因写在它的 error 里。

        :param name: kernel 的名字；不给 parent 时它就是对象身份。名字里不能有 ``/``。
        :param cwd: kernel 的工作目录；省略时取守护者此刻的工作目录，相对路径按它解析。
        :param parent: 放进哪个 kernel 的组：身份是 ``parent/name``，那个 kernel 被回收时它随之回收。
        :raises NameTakenError: 身份已经被占用（包括 daemon、board 与 presence）。
        :raises SlashInNameError: 名字里有 ``/``。
        :raises NoParentError: 没有叫 parent 的 kernel，或它正在回收。
        """

        if "/" in name:
            logs.event(_log, "kernel.create_refused", kernel=name, parent=parent, reason="slash_in_name")
            raise SlashInNameError(f"名字 {name} 里有 /：组用 parent 说，身份由守护者拼成 parent/name")
        identity = name if parent is None else f"{parent}/{name}"
        directory = str(Path(cwd or os.getcwd()).resolve())
        try:
            self._open_kernel(identity, directory, parent)
        except DuplicateObjectError:
            logs.event(_log, "kernel.create_refused", kernel=identity, parent=parent, reason="name_taken")
            raise NameTakenError(f"名字 {identity} 已经在用") from None
        except NoParentError:
            logs.event(_log, "kernel.create_refused", kernel=identity, parent=parent, reason="no_parent")
            raise
        logs.event(_log, "kernel.created", kernel=identity, parent=parent, cwd=directory)

    @modifies("recycle_when")
    def set_recycle_when(
        self,
        group: Annotated[Group, Title("哪一组"), Description("declared 是有人声明过在场的一家，undeclared 是没有的")],
        condition: Annotated[Filter | None, Title("筛选")] = None,
    ) -> None:
        """设定自动回收。

        把这个筛选存成这一组的自动回收，这一组里合它的 kernel 由守护者收掉，与人在页面上照它挑出来、按下回收是同一件事；
        不给就是关掉这一组的。另一组的不变。立即生效：回收器照新的筛选重算。

        :param group: 有声明的一组（declared）通常写离开多久，没声明的一组（undeclared）写最后操作多久。
        :param condition: 最后操作或离开超过多少分钟（至少写一项；离开只对有声明的一组），在跑的不选、也选或只选；不给就是关。
        :raises TimelessPolicyError: 筛选没有时间：每个 kernel 一申请就合上，存下来就是一开就收。
        :raises AwayUndeclaredError: 对没声明的一组写了离开多久。
        """

        policy: Policy = {other: rule for other, rule in self.recycle_when.items() if other != group}
        if condition is not None:
            policy[group] = _rule(group, condition)
        self.recycle_when = policy
        logs.event(_log, "recycle.policy", group=group, filter=policy.get(group))
