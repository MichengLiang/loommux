"""kernel 里：前台画的图不归看一眼，作为 IPython 扩展加载（``--ext kernel_wait.in_kernel.figures``）。

matplotlib 的 inline 后端把 ``flush_figures`` 挂在 ``post_execute`` 上：画过图以后，它把所有开着的图展示出去、再关掉。看一眼在子壳的
线程里执行，执行完同样触发 ``post_execute``，前台一格画了图、还没结束时，图就进了那一眼的输出，前台的图被关掉（kernel-wait#013，
:ref:`看一眼：不走格子的一扇门`）。

这里在触发的那一刻按线程分：``post_execute`` 在主线程以外触发时，跳过 inline 后端的回调（按它所在的模块认），别的回调照常；主线程上
与别的事件原样。不去换掉挂上的 ``flush_figures``：它在后端第一次被解析时才挂（可能晚于开机），``%matplotlib inline`` 再执行一次又会
把原版挂回来。也因此不在开机时导入 matplotlib。
"""

from __future__ import annotations

import threading
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from IPython.core.events import EventManager
    from IPython.core.interactiveshell import InteractiveShell

# inline 后端的回调住在这个模块里（matplotlib_inline/backend_inline.py 的 configure_inline_support 挂的 flush_figures）。
_INLINE = "matplotlib_inline.backend_inline"


def _main_thread_only(events: EventManager) -> None:
    trigger = events.trigger

    def triggering(event: str, *args: object, **kwargs: object) -> None:
        if event != "post_execute" or threading.current_thread() is threading.main_thread():
            trigger(event, *args, **kwargs)
            return
        # 照 IPython 的 EventManager.trigger 依次调一份拷贝、接住异常报出来，只是跳过 inline 后端的回调。不临时换掉共用的回调表：
        # 主线程可能正同时触发 post_execute，换了它，前台那一次也会跳过 flush_figures。
        for callback in events.callbacks[event][:]:
            if getattr(callback, "__module__", None) == _INLINE:
                continue
            try:
                callback(*args, **kwargs)
            except (Exception, KeyboardInterrupt):  # noqa: BLE001 - 回溯照 IPython 报进格子的输出，那是使用者的回调
                if events.print_on_error:
                    print(f"Error in callback {callback} (for {event}), with arguments args {args},kwargs {kwargs}:")
                events.shell.showtraceback()

    events.trigger = triggering  # pyright: ignore[reportAttributeAccessIssue] -- 包住实例上的方法


def load_ipython_extension(shell: InteractiveShell) -> None:
    _main_thread_only(shell.events)
