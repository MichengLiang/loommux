"""kernel 里：子进程的环境不替程序上色，分页写明，作为 IPython 扩展加载（``--ext loommux.in_kernel.environment``）。

ipykernel 构造 shell 时（``ZMQInteractiveShell.init_environment``）为 notebook 前端改写 ``os.environ`` 的六项，关不掉。颜色那四项
还原成这一生拉起时守护者交来的样子：``/proc/self/environ`` 是 exec 时的环境，那里没有的就去掉。分页那两项由这里写成 ``cat``，
不靠 ipykernel 恰好设了它们：``!cmd`` 跑在 pty 里，读的一方没有键盘。只动这几项：拉起以后环境里别的差异（ipykernel 设的
``MPLBACKEND``、开机文件加的变量）是有意的。见 :ref:`子进程的环境：上不上色由程序定，分页写明`。
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from IPython.core.interactiveshell import InteractiveShell

_COLORS = ("FORCE_COLOR", "CLICOLOR_FORCE", "CLICOLOR", "TERM")
_PAGERS = ("PAGER", "GIT_PAGER")


def _launched() -> dict[str, str]:
    # os.environ 也是这样解码的：文件系统编码，解不了的字节留成代理字符。
    entries = Path("/proc/self/environ").read_bytes().split(b"\0")
    pairs = (os.fsdecode(entry).partition("=") for entry in entries if entry)
    return {name: value for name, _, value in pairs}


def load_ipython_extension(_shell: InteractiveShell) -> None:
    launched = _launched()
    for name in _COLORS:
        if name in launched:
            os.environ[name] = launched[name]
        else:
            os.environ.pop(name, None)
    for name in _PAGERS:
        os.environ[name] = "cat"
