"""传输无关的命令请求和提交结果。执行者与客户端通过这些值交换工作。"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass

from hypermorph.state import Snapshot, StateUpdate

type ObjectId = str
type Invokable = Callable[..., object]


@dataclass(frozen=True, slots=True)
class Command:
    """与传输方式无关的公开命令请求。

    :ivar object_id: 命令目标的 Runtime 身份。
    :ivar name: 目标对象公开方法名。
    :ivar args: 按位置传递的参数。
    :ivar kwargs: 按名称传递的参数。
    :ivar caller: 这次请求背后是谁；连接声明一次，每条命令带着它。命令声明了
        :class:`~hypermorph.objects.fields.Caller` 参数时，Runtime 用它填入那个参数。
    """

    object_id: ObjectId
    name: str
    args: tuple[object, ...] = ()
    kwargs: Mapping[str, object] | None = None
    caller: str | None = None

    def arguments(self) -> tuple[tuple[object, ...], Mapping[str, object]]:
        """返回位置参数和关键字参数。

        :returns: 位置参数元组与关键字参数 mapping。
        """

        return self.args, self.kwargs or {}


@dataclass(frozen=True, slots=True)
class CommandResult:
    """一条命令完成提交后的结果。

    :ivar object_id: 被调用对象的 Runtime 身份。
    :ivar value: Python 方法的返回值。
    :ivar snapshot: 命令提交后的完整状态。
    :ivar update: 从提交前状态到当前状态的变化。
    """

    object_id: ObjectId
    value: object
    snapshot: Snapshot
    update: StateUpdate
