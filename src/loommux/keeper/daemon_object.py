"""``daemon`` 对象：申请 kernel、发号的地方，与自动回收存下的策略。

见 :ref:`号与描述：号不变，描述可改`、:ref:`最后操作与回收`、:ref:`kernel 里的 Kernels：每一生知道自己是谁、守护者在哪`。
"""

from __future__ import annotations

import functools
import logging
import os
from collections.abc import Awaitable, Callable, Mapping
from pathlib import Path
from typing import Annotated

from hypermorph import Description, LiveObject, Title, modifies, state_field
from pydantic import TypeAdapter

from loommux.contract import logs
from loommux.contract.names import child_of, kernel_id_problem
from loommux.contract.refusals import (
    AwayUndeclaredError,
    BrokenCodeError,
    KeeperLeavingError,
    KeeperOutdatedError,
    NoDirectoryError,
    NoParentError,
    TimelessPolicyError,
)
from loommux.keeper.housekeeping.selection import Filter, Group, check
from loommux.keeper.kernel_object.state import KernelDescription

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

    经客户端设定时 Runtime 照 ``Filter`` 的声明校验（分钟数从 1 到一年）；直接构造 ``Daemon`` 不经过
    Runtime，这里照同一份声明再校验一次：0 分钟写了时间，“要写时间”那一条拦不住它，存下来同样是一开就收。"""

    return {group: _rule(group, _filter().validate_python(condition)) for group, condition in (policy or {}).items()}


@functools.cache
def _filter() -> TypeAdapter[Filter]:
    return TypeAdapter(Filter)


class Daemon(LiveObject):
    """守护者：申请 kernel 的地方。守护者按申请的先后发号，kernel 在 Runtime 的目录里，号就是对象身份。"""

    public_errors = (
        NoParentError,
        NoDirectoryError,
        KeeperLeavingError,
        KeeperOutdatedError,
        BrokenCodeError,
        TimelessPolicyError,
        AwayUndeclaredError,
    )

    python: Annotated[str, Title("解释器"), Description("启动 kernel 的解释器，就是守护者自己的")] = ""
    boundary: Annotated[
        str,
        Title("边界"),
        Description(
            "每一生以什么为界：systemd_scope 是 systemd 用户实例的 scope（一个 cgroup），process_tree 是进程组加以 kernel 为根的进程树，"
            "job_object 是 Windows 的作业对象"
        ),
    ] = ""
    code: Annotated[
        str,
        Title("代码"),
        Description(
            "拉起与重启的每一生从哪一份 loommux 起：守护者启动时留下的那一份，refresh_code 换上的另说。版本，盘上有 git 时再加提交，与有没有没提交的改动"
        ),
    ] = ""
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
        boundary: str,
        code: str,
        refresh: Callable[[], Awaitable[str]],
        startup: list[str],
        open_kernel: Callable[[str, str, str], None],
        check_parent: Callable[[str], None],
        recycle_when: Mapping[Group, Filter] | None = None,
        url: str | None = None,
    ) -> None:
        self.python = python
        self.boundary = boundary
        self.code = code
        self._refresh = refresh
        self.startup = startup
        self.recycle_when = checked_policy(recycle_when)
        self.url = url
        self._open_kernel = open_kernel
        self._check_parent = check_parent
        # 每一组发到第几号，顶层的钥匙是 None。只增不减：回收的号不再发，发了号而那次事务没有提交也不收回，所以号唯一、
        # 不保证连续。父 kernel 的号不再发给别人，按它记的那一份就只属于它这一生。不进状态：它是发号的账，不是谁要看的此刻。
        self._issued: dict[str | None, int] = {}
        # 守护者开始退出了。不写成守卫：守卫的答案随提交发布，而 refresh_code 试开时占着这个对象的锁，要一两秒，退出不等它。
        self._leaving = False

    def _refuse_from_now_on(self) -> None:
        """守护者开始退出：此后的申请都拒绝，申请到的也不会有人拉起。"""

        self._leaving = True

    def create(
        self,
        description: KernelDescription,
        cwd: Annotated[str | None, Title("工作目录")] = None,
        parent: Annotated[str | None, Title("放进哪一组")] = None,
    ) -> str:
        """申请一个 kernel，交回守护者发给它的号。

        守护者按申请的先后发号：顶层的是 1、2、3……，组里的在父 kernel 名下另起，7 的孩子是 7/1、7/2……；回收了的号不再发。
        当场打开这个号的 kernel 对象（启动中），由监督拉起进程；进程起不来时它变成"没能启动"，原因写在它的 error 里。

        :param description: 这台 kernel 在做什么，一行；之后可以改。它不参与寻址，可以与别的 kernel 相同。
        :param cwd: kernel 的工作目录，开头的 ``~`` 是家目录；省略时取守护者此刻的工作目录，相对路径按它解析。
        :param parent: 放进哪个 kernel 的组，写它的号：孩子的号在它名下另起，那个 kernel 被回收时孩子随之回收。
        :returns: 发给它的号；寻址、``--kernel``、``Kernels.get`` 都写它。
        :raises NoParentError: ``parent`` 写的不是号（拒收的话说出号怎样写），没有这个号的 kernel，或它正在回收。
        :raises NoDirectoryError: ``cwd`` 不存在，或不是目录。
        :raises KeeperLeavingError: 守护者正在退出。
        """

        if self._leaving:
            logs.event(_log, "kernel.create_refused", parent=parent, cwd=cwd, reason="leaving")
            raise KeeperLeavingError("守护者正在退出，不再开新的 kernel")
        directory = Path(cwd or os.getcwd()).expanduser().resolve()
        # 工作目录改不了，等进程起不来再说，这台就废了；所以同样在发号之前判。
        if not directory.is_dir():
            logs.event(_log, "kernel.create_refused", parent=parent, cwd=str(directory), reason="no_directory")
            raise NoDirectoryError(f"工作目录 {directory} {'不是目录' if directory.exists() else '不存在'}")
        if parent is not None:
            # 拒收在发号之前判：被拒的申请不占号。三扇门的申请都经过这里，写法在这一处核对。
            try:
                if (problem := kernel_id_problem(parent)) is not None:
                    raise NoParentError(problem)
                self._check_parent(parent)
            except NoParentError:
                logs.event(_log, "kernel.create_refused", parent=parent, reason="no_parent")
                raise
        issued = self._issued.get(parent, 0) + 1
        self._issued[parent] = issued
        identity = child_of(parent, issued)
        self._open_kernel(identity, str(directory), description)
        logs.event(_log, "kernel.created", kernel=identity, description=description, parent=parent, cwd=str(directory))
        return identity

    @modifies("code")
    async def refresh_code(self) -> str:
        """以后拉起与重启的 kernel，用盘上此刻的代码。

        改了 loommux 里只在 kernel 里跑的那一半（``in_kernel/``），不必重启守护者：说这一声，此后拉起的与重启的就用新的，正在跑的不动。
        换上之前先核对、再试开一台，要一两秒；这期间别人申请 kernel 会等着。没有东西要换时什么都不做。

        :returns: 此后用的是哪一份，就是 ``code``：版本与提交，换过的再说什么时候换的、换成哪个提交。
        :raises KeeperOutdatedError: 守护者与 kernel 照同一份说话的约定也变了：只换一边对不上，要重启守护者。只改说明不算。
        :raises BrokenCodeError: 盘上此刻的不成语法，或试开一台没有起来。没有换，原来的照常用。
        """

        try:
            code = await self._refresh()
        except (KeeperOutdatedError, BrokenCodeError) as refused:
            reason = "keeper_outdated" if isinstance(refused, KeeperOutdatedError) else "broken"
            logs.event(_log, "code.refresh_refused", reason=reason, said=str(refused))
            raise
        if code != self.code:
            self.code = code
            logs.event(_log, "code.refreshed", code=self.code)
        return self.code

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
