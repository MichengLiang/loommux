"""kernel 里：交来的源码原样执行，不剥会话提示符，作为 IPython 扩展加载（``--ext loommux.in_kernel.verbatim``）。

IPython 在认出 cell magic 之前对整格执行清理转换。IPython 9 的 ``classic_prompt`` 为人往终端里粘贴 doctest 而写：只要有一行
匹配 ``^\\s*>>>``，就剥掉整格每一行的 ``>>>``、``...`` 前缀并 dedent，cell magic 的正文与赋值的三引号字符串一样被改，
不报错。交一格的人交的是源码，不是粘贴的会话记录，所以这里把 ``classic_prompt`` 与 ``ipython_prompt`` 摘掉；别的清理转换
（开头的空行与公共缩进、格子头）照旧。见 :ref:`交来的就是要跑的：不剥提示符`。
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from IPython.core.inputtransformer2 import classic_prompt, ipython_prompt

if TYPE_CHECKING:
    from IPython.core.interactiveshell import InteractiveShell


def load_ipython_extension(shell: InteractiveShell) -> None:
    # 按身份摘：两个剥离器是模块级的单例；同一张表上别的扩展登记的转换（格子头）不动。
    cleanup = shell.input_transformer_manager.cleanup_transforms
    cleanup[:] = [transform for transform in cleanup if transform not in (classic_prompt, ipython_prompt)]
