"""kernel 里：不进历史的执行（看一眼）只显示值，不记下它，作为 IPython 扩展加载（``--ext loommux.in_kernel.underscore``）。

``store_history=False`` 的执行不进 ``In``、不推进执行计数，displayhook 却照样记下最后一行的值：``update_user_ns`` 把它记成 ``_``、
``_n`` 与 ``_oh[n]``，``log_output`` 把它记进 ``%history -o`` 与 ``%notebook`` 读的那一份。``n`` 是执行计数减一，所以改的是上一格、
或正在跑的那一格的。这里包住这两步：这个线程上正在执行的不进历史，就不记；显示是另一步，照常。

不在事后换回：displayhook 记着自己上次写下的 ``_``，换回时漏了那本账，它就当作使用者自己赋过 ``_``，从此不再更新（loommux#027）；
前台又可能恰好在这时结束，还要认出最后一次设 ``_`` 的是谁（loommux#008）。没有记下，就没有要换回的
（:ref:`看一眼：不走格子的一扇门`）。
"""

from __future__ import annotations

import threading
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Callable

    from IPython.core.interactiveshell import ExecutionInfo, ExecutionResult, InteractiveShell


class _Running(threading.local):
    """这个线程上正在执行的各次，外面的在前，各记进不进历史。一眼在子壳的线程里跑，前台同时在主线程上跑，各看各的。"""

    def __init__(self) -> None:
        self._stores: list[bool] = []

    def enter(self, info: ExecutionInfo) -> None:
        self._stores.append(bool(info.store_history))

    def leave(self, result: ExecutionResult | None) -> None:
        # 空白的一次只触发 post_run_cell，不触发 pre_run_cell（IPython 9.19.1 的 run_cell_async）：它没有压入，弹出的会是外面
        # 那一次。结果是 None：IPython 还没交回结果就被中断打断了（loommux#028）。
        if result is not None and result.info is not None and not (result.info.raw_cell or "").strip():
            return
        if self._stores:
            self._stores.pop()

    def recording[**P](self, record: Callable[P, None]) -> Callable[P, None]:
        """包住记下值的一步：最里面那一次不进历史时跳过。不在任何一次执行里（例如使用者自己的线程）照常记。"""

        def recorded(*args: P.args, **kwargs: P.kwargs) -> None:
            if not self._stores or self._stores[-1]:
                record(*args, **kwargs)

        return recorded


def load_ipython_extension(shell: InteractiveShell) -> None:
    running = _Running()
    hook = shell.displayhook
    hook.update_user_ns = running.recording(hook.update_user_ns)  # pyright: ignore[reportAttributeAccessIssue] -- 包住实例上的方法
    hook.log_output = running.recording(hook.log_output)  # pyright: ignore[reportAttributeAccessIssue] -- 同上
    shell.events.register("pre_run_cell", running.enter)
    shell.events.register("post_run_cell", running.leave)
