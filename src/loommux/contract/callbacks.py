"""照 IPython 的样子报一个事件回调的错：kernel 里接管了 ``events.trigger`` 的几个扩展照它说话。

:mod:`loommux.in_kernel.figures` 与 :mod:`loommux.in_kernel.interrupt` 各自接管一部分事件的触发，自己依次调回调；回调出了错，
要报得与 IPython 的 ``EventManager.trigger`` 一样（一行 ``Error in callback …``，再一段回溯进格子的输出），那是使用者自己的回调。
报法只写在这里：各抄一份时，IPython 改了它的样子，就只改得到其中一处。它不导入 IPython，拿到的 ``events`` 就是那个对象。
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Callable

    from IPython.core.events import EventManager


def report(events: EventManager, callback: Callable[..., object], event: str, args: tuple[object, ...], kwargs: dict[str, object]) -> None:
    """报一个回调的错，照 IPython 9.19.1 的 ``EventManager.trigger``：在处理那个异常的 ``except`` 里调用。"""
    if events.print_on_error:
        print(f"Error in callback {callback} (for {event}), with arguments args {args},kwargs {kwargs}:")
    events.shell.showtraceback()
