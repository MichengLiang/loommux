"""kernel 里：化掉格子头，并在写错时说出怎样写（语法在 :mod:`kernel_wait.contract.header`）。"""

from __future__ import annotations

from typing import TYPE_CHECKING

from kernel_wait.contract.header import HELP, MAGIC, PREFIX, HeaderError, arguments_of, parse_text

if TYPE_CHECKING:
    from IPython.core.interactiveshell import InteractiveShell


def dissolve(lines: list[str]) -> list[str]:
    """kernel 里的输入转换：化掉第一行的格子头，正文就是这一格本身。

    不注册成 cell magic：cell magic 是同步的，执行正文只能嵌套 ``run_cell``，嵌套的跑不了顶层 ``await``。格子头换成一个
    空行，回溯的行号仍按写下的格子数；第二行是另一个 cell magic（例如 ``%%bash``）时，它要在第一行才认得，交出第二行起
    的正文，它的行号归它自己的解释器。语法不对或两行格子头时原样留着：IPython 把它当成 cell magic 交给同名的魔法，那里
    报出怎样写。IPython 可能把同一格转换不止一次，所以这是参数的纯函数。
    """
    if not lines or (arguments := arguments_of(lines[0])) is None:
        return lines
    try:
        parse_text(arguments)
    except HeaderError:
        return lines
    body = lines[1:]
    if body and arguments_of(body[0]) is not None:
        return lines
    if body and body[0].startswith("%%"):
        return body
    return ["\n", *body]


def _misread(line: str, cell: str) -> None:
    # 转换器原样留下的格子头才会到这里：语法不对，或者两行格子头。
    from IPython.core.error import UsageError

    try:
        parse_text(line)
    except HeaderError as exc:
        raise UsageError(f"格子头 {PREFIX} 写得不对：{exc}") from None
    raise UsageError(f"一格只有一个格子头，写在第一行；把选项都写在那一行，例如 {PREFIX} --watch test --wait 900")


def _misplaced(line: str) -> None:
    # IPython 把不在第一行的 %%kernel_wait 读成名字带一个百分号的 line magic。
    from IPython.core.error import UsageError

    raise UsageError(f"{PREFIX} 要写在格子的第一行")


def _one_percent(line: str) -> None:
    from IPython.core.error import UsageError

    raise UsageError(f"格子头写成 {PREFIX}，两个百分号，写在格子的第一行")


def load_ipython_extension(shell: InteractiveShell) -> None:
    shell.input_transformers_cleanup.append(dissolve)
    _misread.__doc__ = HELP
    shell.magics_manager.register_function(_misread, "cell", MAGIC)
    shell.magics_manager.register_function(_misplaced, "line", f"%{MAGIC}")
    shell.magics_manager.register_function(_one_percent, "line", MAGIC)
