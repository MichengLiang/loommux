"""kernel 里：不进历史的执行（看一眼）不改 ``_``，作为 IPython 扩展加载（``--ext kernel_wait.in_kernel.underscore``）。

``store_history=False`` 的执行不进 ``In``、不推进执行计数，可 displayhook 照样把最后一行的值设成 ``_``，把原来的
``_``、``__`` 往后挤（实测）。看一眼不该改动使用者以为的“上一格的结果”，所以执行结束时把这三个名字换回去
（``docs/explanation/design.rst`` 的“看一眼”）。

只在最后一次设 ``_`` 的正是这一眼时才换：一眼在子壳的线程里跑，前台这一格可能恰好在这时结束、刚设好 ``_``，那一个不能
被换掉。``pre_run_cell`` 与 ``post_run_cell`` 在前台与子壳里交错触发，按线程记。

“谁最后设了 ``_``”由 displayhook 设它的那一刻记下，不看执行结果里的 ``result``：IPython 的 displayhook 是整个 shell 共用的
一个对象，``run_cell`` 开头把 ``displayhook.exec_result`` 设成这一次的结果，displayhook 往它里面填值。前台这一格还在
``run_cell`` 的准备阶段时一眼开始执行，前台随后把 ``exec_result`` 换成自己的，一眼的值就填进了前台的结果，一眼自己的
``result`` 是 None（kernel-wait#008，实测）。
"""

from __future__ import annotations

import itertools
import threading
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Callable

    from IPython.core.interactiveshell import ExecutionInfo, ExecutionResult, InteractiveShell

_NAMES = ("_", "__", "___")
_ABSENT = object()


class _Underscores:
    """一个 shell 上的记账：每个线程看一眼之前的 ``_``、``__``、``___``，与谁最后经 displayhook 设了 ``_``。"""

    def __init__(self, shell: InteractiveShell) -> None:
        self._shell = shell
        self._update: Callable[[object], None] = shell.displayhook.update_user_ns
        self._before: dict[int, tuple[object, ...]] = {}
        # 每个线程最近一次经 displayhook 设 _ 的序号，与全局最后一次设 _ 的（序号, 线程）。设 _ 与按它换回都在 _settled 下：
        # 换回之前核对“最后一次是我”，到真的换回之间前台不能插进来设一个新的 _。
        self._settled = threading.Lock()
        self._stamps = itertools.count(1)
        self._mine: dict[int, int] = {}
        self._latest: tuple[int, int] | None = None

    def stamped(self, result: object) -> None:
        """displayhook 设 ``_`` 的那一步，换成它：照原样设，再记下是哪个线程、第几次。"""
        with self._settled:
            self._update(result)
            stamp = next(self._stamps)
            self._mine[threading.get_ident()] = stamp
            self._latest = (stamp, threading.get_ident())

    def remember(self, info: ExecutionInfo) -> None:
        if not info.store_history:
            thread = threading.get_ident()
            self._before[thread] = tuple(self._shell.user_ns.get(name, _ABSENT) for name in _NAMES)
            self._mine.pop(thread, None)

    def restore(self, result: ExecutionResult) -> None:
        thread = threading.get_ident()
        kept = self._before.pop(thread, None)
        stamp = self._mine.pop(thread, None)
        # 这一眼没有经 displayhook 设过 _（最后一行不是表达式、出错了），没有要换回的。
        if kept is None or stamp is None:
            return
        with self._settled:
            if self._latest != (stamp, thread):
                return
            for name, value in zip(_NAMES, kept, strict=True):
                if value is _ABSENT:
                    self._shell.user_ns.pop(name, None)
                else:
                    self._shell.user_ns[name] = value


def load_ipython_extension(shell: InteractiveShell) -> None:
    underscores = _Underscores(shell)
    shell.displayhook.update_user_ns = underscores.stamped  # pyright: ignore[reportAttributeAccessIssue] -- 包住实例上的方法
    shell.events.register("pre_run_cell", underscores.remember)
    shell.events.register("post_run_cell", underscores.restore)
