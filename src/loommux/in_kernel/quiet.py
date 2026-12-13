"""kernel 里：看一眼的值显示与否只看它自己的分号，作为 IPython 扩展加载（``--ext loommux.in_kernel.quiet``）。

IPython 的 displayhook 判断“输入以分号结尾就不显示”时读历史里最后一格（``DisplayHook.quiet`` 读 ``input_hist_parsed[-1]``）。
看一眼不进历史，读到的是上一格前台格子：上一格以分号结尾，这一眼的值就不显示；反过来，这一眼自己的分号不起作用
（loommux#009，:ref:`看一眼：不走格子的一扇门`）。上游 2023 年改成读正在执行的那一格（ipython#14163），因为读的是没转换的
源码、魔法命令那一行分词出错而撤回（ipython#14195、#14198），此后一直是读历史的写法。

这里只管不进历史的执行：``pre_run_cell`` 按线程记下它转换以后的源码（魔法命令已经变成 Python），判断时用它；进历史的执行照旧
读历史，那一格正是它自己。一眼在子壳的线程里跑，前台可能同时在跑，两边各读各的，与 ``underscore`` 按线程记账同一个道理。
"""

from __future__ import annotations

import contextlib
import threading
import tokenize
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Callable

    from IPython.core.interactiveshell import ExecutionInfo, ExecutionResult, InteractiveShell


class _Quiet:
    """一个 shell 上的记账：每个线程此刻那一次不进历史的执行，转换以后的源码。"""

    def __init__(self, shell: InteractiveShell) -> None:
        self._shell = shell
        self._from_history: Callable[[], bool | None] = shell.displayhook.quiet
        self._cells: dict[int, str] = {}

    def remember(self, info: ExecutionInfo) -> None:
        if info.store_history or info.raw_cell is None:
            return
        # 转换时就认出写错了的（没收尾的 heredoc）：IPython 随后自己报它，走不到显示值这一步；从钩子里抛出去，同一个错就报两遍。
        with contextlib.suppress(SyntaxError):
            self._cells[threading.get_ident()] = self._shell.transform_cell(info.raw_cell)

    def forget(self, result: ExecutionResult | None) -> None:
        del result
        self._cells.pop(threading.get_ident(), None)

    def quiet(self) -> bool:
        """displayhook 判断要不要压掉这次的值的那一步，换成它。"""
        cell = self._cells.get(threading.get_ident())
        if cell is None:
            return bool(self._from_history())
        try:
            # 没有一个词元时 IPython 交回 None：没有分号，不压掉。
            return bool(self._shell.displayhook.semicolon_at_end_of_expression(cell))
        except tokenize.TokenError:
            # 转换以后仍分不了词（例如没写完的字符串）：这次执行本来就编译不过，走不到显示值这一步；照不压掉答。
            return False


def load_ipython_extension(shell: InteractiveShell) -> None:
    quiet = _Quiet(shell)
    shell.displayhook.quiet = quiet.quiet  # pyright: ignore[reportAttributeAccessIssue] -- 包住实例上的方法
    shell.events.register("pre_run_cell", quiet.remember)
    shell.events.register("post_run_cell", quiet.forget)
