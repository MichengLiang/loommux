"""拥有者的退出：等完自己拥有的工作，再交出正文或退出途中的取消（合同见 :ref:`拥有者的退出等收尾做完`）。

AnyIO 的屏蔽作用域只挡 AnyIO 自己的取消。asyncio 后端上，直接打给任务的 ``Task.cancel()`` 照样在屏蔽里的
等待处抛出 ``CancelledError``；只靠屏蔽，块会在清理完成之前离开。屏蔽里 AnyIO 不投递自己的取消，所以在这里
接到的 ``asyncio.CancelledError`` 是原生的（或进屏蔽之前已经排上的那一份，同样留到等完再交）。Trio 上取消只经
取消作用域，屏蔽就够，这里的 ``except`` 不会命中；不过正文的取消穿过 trio 的 nursery 时，穿出来的可能是另一个
``Cancelled`` 对象，调用方把它记作途中的取消，所以“正文本身因取消离开”按当前后端的取消类型判断，不认对象。

等的只能是一份本身不交付失败的完成信号（``anyio.Event.wait``、``TaskHandle.wait`` 这一类）：被打断以后重新等的
是同一份完成，动作只做一次；收尾动作自己的结果由调用方另行领取，交进 :meth:`OwnedExit.add`。
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable

import anyio
import anyio.abc


class OwnedExit:
    """一次拥有者退出的交付：正文的异常、退出途中第一份取消与清理失败。

    :param body: 正文以什么异常离开块；正常结束为 ``None``。
    """

    def __init__(self, body: BaseException | None) -> None:
        self._body = body
        self._cancel: BaseException | None = None
        self._failures: list[BaseException] = []

    async def wait(self, done: Callable[[], Awaitable[object]]) -> None:
        """等到 ``done`` 交出完成；途中的原生取消记下，接着等同一份完成。"""

        with anyio.CancelScope(shield=True):
            while True:
                try:
                    await done()
                except asyncio.CancelledError as cancel:
                    self.cancelled(cancel)
                else:
                    return

    def cancelled(self, cancel: BaseException) -> None:
        """记下退出途中到达的一份取消；只留第一份，之后的是同一次退出里重复的请求。"""

        if self._cancel is None:
            self._cancel = cancel

    def add(self, failure: BaseException) -> None:
        """记下一份清理失败。与正文的异常是同一个对象时不另算。"""

        if failure is not self._body:
            self._failures.append(failure)

    def deliver(self, label: str) -> None:
        """交出结果，规则见 :ref:`拥有者的退出等收尾做完` 的交付几条。

        正文本身因取消离开时，退出途中再来的取消是重复的请求，不另算；正文以别的异常离开时，那份取消照样交出：
        取消要作为原因交出来，吞掉它，发出取消、等它生效的一方就当它没发生。只有正文的异常时留给它自己传出，不包进
        异常组；两份以上成组，次序是正文、取消、清理失败。

        取消异常原样重抛，不 ``uncancel()``、不重建：任务的取消计数归发出取消的人。

        :param label: 成组时异常组的说明。
        """

        # 按后端的取消类型认：asyncio 上就是 asyncio.CancelledError；trio 上正文的 Cancelled 与穿出 nursery 的那一个
        # 可能不是同一个对象，后者也是重复的请求。
        cancel = None if isinstance(self._body, anyio.get_cancelled_exc_class()) else self._cancel
        errors = [error for error in (self._body, cancel, *self._failures) if error is not None]
        if len(errors) > 1:
            raise BaseExceptionGroup(label, errors) from None
        if errors and errors[0] is not self._body:
            raise errors[0]


def body_error(group: anyio.abc.TaskGroup, error: BaseException) -> BaseException | None:
    """正文在任务组里接到 ``error`` 时，记成正文的那一份；任务组为叫醒正文而发出的取消不算，交回 ``None``。

    子任务失败时，任务组取消自己的作用域，正文在等待处收到一份取消。那份取消属于任务组，不是调用方的：记成正文，
    它就会跟子任务的失败一起交出，只写 ``except Exception`` 的调用方接不住（:ref:`拥有者的退出等收尾做完`）。只在
    正文接到异常的那一刻判断：拥有者离开时自己取消任务组，之后 ``cancel_called`` 同样成立。
    """

    if isinstance(error, anyio.get_cancelled_exc_class()) and group.cancel_scope.cancel_called:
        return None
    return error
