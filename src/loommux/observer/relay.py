"""等着的事动了，替它往外说一层：在一格里等别的 kernel，那台在动，这一格也算动了。

静默的闹钟问的是“还在往前走吗”，等着的那件事在动，只有等它的这一方看得见。所以观察者的等在 kernel 里进行时，看的那一部分每变一次，
就在自己的父消息头下说一句“动了”（:data:`loommux.contract.sideband.ACTIVITY_MIME`），守护者把时刻记在这一格或这个监视的槽位上；等着这一格的
那一方看的正是槽位，于是套几层都成立。为什么是这个样子，见 :ref:`动静往外说一层`。
"""

from __future__ import annotations

import math
import os
import sys
from collections.abc import Awaitable, Callable
from typing import Any

import anyio

from loommux.contract import logs
from loommux.contract.names import KERNEL_VARIABLE
from loommux.contract.sideband import ACTIVITY_MIME

# 一秒至多说一次：闹钟以秒计，说得再密也不会更准，每说一次守护者却要多提交一个版本。
INTERVAL = 1.0


def voice() -> Callable[[], None] | None:
    """在这里说“动了”的函数；说了也没有人听的地方为 None：不在守护者拉起的 kernel 里，或者是门在替别人等。

    守护者可以托管在一台 kernel 里，它的门也就在这个进程里等：那是隔着门的人在等，不是此刻这一格。
    """

    if logs.DOOR.get() is not None or KERNEL_VARIABLE not in os.environ:
        return None
    # 没有导入过 IPython 的进程（kernel 里起的脚本，继承着同一个环境变量）不为此导入它。
    ipython = sys.modules.get("IPython")
    shell = None if ipython is None else ipython.get_ipython()
    if shell is None:
        return None
    return lambda: shell.display_pub.publish({ACTIVITY_MIME: ""})


async def relayed[T](wait: Callable[[Callable[[], None]], Awaitable[T]], say: Callable[[], None] | None) -> T:
    """做完 ``wait``，交回它的结果；期间它每叫一次交给它的 ``moved``，就往外说一声，一秒至多一声，最后一次不吞。

    :param wait: 收到 ``moved``，动了就叫它一次。
    :param say: 往外说的函数；为 None 时不说。
    """

    if say is None:
        return await wait(lambda: None)
    pace = _Pace(say)
    failure: Exception | None = None
    async with anyio.create_task_group() as tasks:
        tasks.start_soon(pace.keep)
        try:
            return await wait(pace.moved)
        except Exception as error:  # noqa: BLE001 - 原样交回调用方，只是不让任务组把它包成一组
            failure = error
        finally:
            pace.settle()
            tasks.cancel_scope.cancel()
    assert failure is not None
    raise failure


class _Pace:
    """说话的节奏：离上一声够久就当场说，不够就欠着，到点补上。"""

    def __init__(self, say: Callable[[], None]) -> None:
        self._say = say
        self._next = -math.inf
        self._owed = anyio.Event()

    def moved(self) -> None:
        if anyio.current_time() >= self._next:
            self._speak()
        else:
            self._owed.set()

    def settle(self) -> None:
        """欠着一声就现在说。"""

        if self._owed.is_set():
            self._speak()

    async def keep(self) -> None:
        while True:
            await self._owed.wait()
            await anyio.sleep_until(self._next)
            self.settle()

    def _speak(self) -> None:
        self._next = anyio.current_time() + INTERVAL
        self._owed = anyio.Event()
        self._say()


def telling(on: Callable[[Any], object] | None, moved: Callable[[], None]) -> Callable[[Any], object]:
    """看的那一部分 ``on``，变了就叫一次 ``moved``。第一次看到的是基线，不算动；没有 ``on`` 时每个新版本都算，与 Hypermorph 的 ``wait`` 一条规矩。"""

    seen: list[object] = []

    def part(state: Any) -> object:  # noqa: ANN401 - 状态的形状由被看的对象定
        now = object() if on is None else on(state)
        if seen and now != seen[0]:
            moved()
        seen[:] = [now]
        return now

    return part
