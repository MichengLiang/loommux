"""kernel 里：不进历史的执行（看一眼）不改 ``_``，作为 IPython 扩展加载（``--ext kernel_wait.underscore``）。

``store_history=False`` 的执行不进 ``In``、不推进执行计数，可 displayhook 照样把最后一行的值设成 ``_``，把原来的
``_``、``__`` 往后挤（实测）。看一眼不该改动使用者以为的“上一格的结果”，所以执行结束时把这三个名字换回去
（``docs/explanation/design.rst`` 的“看一眼”）。

只在 ``_`` 正是这次执行的结果时才换：一眼在子壳的线程里跑，前台这一格可能恰好在这时结束、刚设好 ``_``，那一个不能
被换掉。``pre_run_cell`` 与 ``post_run_cell`` 在前台与子壳里交错触发，按线程记。
"""

from __future__ import annotations

import threading
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from IPython.core.interactiveshell import ExecutionInfo, ExecutionResult, InteractiveShell

_NAMES = ("_", "__", "___")
_ABSENT = object()


def load_ipython_extension(shell: InteractiveShell) -> None:
    before: dict[int, tuple[object, ...]] = {}

    def remember(info: ExecutionInfo) -> None:
        if not info.store_history:
            before[threading.get_ident()] = tuple(shell.user_ns.get(name, _ABSENT) for name in _NAMES)

    def restore(result: ExecutionResult) -> None:
        kept = before.pop(threading.get_ident(), None)
        if kept is None or result.result is None or shell.user_ns.get("_", _ABSENT) is not result.result:
            return
        for name, value in zip(_NAMES, kept, strict=True):
            if value is _ABSENT:
                shell.user_ns.pop(name, None)
            else:
                shell.user_ns[name] = value

    shell.events.register("pre_run_cell", remember)
    shell.events.register("post_run_cell", restore)
