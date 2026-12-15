"""Runtime 边界的公开异常，以及事务调用链与来源所有权的上下文变量。

对象、命令与生命周期边界上的拒绝（对象不在、身份被占、命令不可用、Runtime 已经关闭……）都是
:class:`RuntimeBoundaryError` 的子类，定义在这里，经 ``hypermorph`` 包根与 ``hypermorph.runtime`` 导出。
两个上下文变量记着此刻在哪一次调用的事务里、哪一个来源在提交，Runtime 据此拒绝重入与认出来源。
"""

from __future__ import annotations

from contextvars import ContextVar
from typing import TYPE_CHECKING, ClassVar

import anyio

if TYPE_CHECKING:
    from hypermorph.commands import ObjectId

    from .runtime import Runtime
    from .sources import _SourceState

_invocations: ContextVar[tuple[tuple[Runtime, ObjectId, anyio.Event], ...]] = ContextVar("hypermorph_invocations", default=())
_source_owner: ContextVar[tuple[Runtime, _SourceState] | None] = ContextVar("hypermorph_source_owner", default=None)


class RuntimeBoundaryError(Exception):
    """Runtime 对象、命令和生命周期边界错误的基类。

    :cvar defect: 这一种错误是不是缺陷：为真时有人写错了（重入事务、没有进入上下文……），服务端写日志；为假时是预料之中的
        拒绝（对象不在、参数不对、此刻不可用……），告诉调用方就够。没有另说的子类算缺陷：多一行日志，好过漏掉一处错。
        它是类的性质，不随实例过线。
    """

    defect: ClassVar[bool] = True


class DuplicateObjectError(RuntimeBoundaryError):
    """对象身份已被占用，或实例已由 Runtime 持有时抛出。"""


class ObjectNotFoundError(RuntimeBoundaryError):
    """命令或观察请求引用未打开对象时抛出。"""

    defect = False


class RuntimeClosedError(RuntimeBoundaryError):
    """Runtime 关闭后仍有新操作提交时抛出。"""

    defect = False


class RuntimeContextError(RuntimeBoundaryError):
    """Runtime 未进入上下文，或操作来自另一 AnyIO 后端时抛出。"""


class RuntimeReentrancyError(RuntimeBoundaryError):
    """事务重入 Runtime 异步边界或来源等待自身收束时抛出。"""


class UndeliverableMessageError(RuntimeBoundaryError):
    """消息的接收方没有打开，或没有 ``_receive`` 入口；发送它的事务因此失败。"""


class CommandNotFoundError(RuntimeBoundaryError):
    """公开调用的命令名不在对象的描述里时抛出；拒绝发生在碰实例之前。"""

    defect = False


class CommandArgumentsError(RuntimeBoundaryError):
    """参数无法绑定到方法签名时抛出，领域方法正文尚未执行。"""

    defect = False


class CommandUnavailableError(RuntimeBoundaryError):
    """命令此刻不能执行：它出现在对象已提交的不可用表里（见 :ref:`守卫：一条规则，三处使用`）。

    判断发生在取得对象锁之后、进入方法之前，使用的是界面与模型此刻看到的那张
    表，因此拒绝的理由与屏幕上显示的原因相同。命令排队期间状态可能已经改变，
    所以判断不在接纳时做。

    :ivar command: 被拒绝的命令名。
    :ivar reason: 守卫给出的原因。
    """

    defect = False
    executed = False
    committed = False

    def __init__(self, command: str, reason: str) -> None:
        """记录命令与原因。

        :param command: 被拒绝的命令名。
        :param reason: 守卫给出的原因。
        """

        super().__init__(command, reason)
        self.command = command
        self.reason = reason

    def __str__(self) -> str:
        """说明哪条命令此刻不能执行以及原因。"""

        return f"{self.command} is unavailable: {self.reason}"
