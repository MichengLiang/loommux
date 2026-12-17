"""进程树在 Linux 上：kernel 那一侧，起这一生的守夜人。接口与意思在 ``platforms/in_kernel.py`` 的 ``Guard``。

只用标准库。守夜人的脚本在旁边的 ``warden.py``；核对守护者与拉起守夜人是 Linux 的设施（``platforms/linux/in_kernel.py``）。

见 :ref:`进程树在 Linux 上`、:ref:`守护者不在了，这一生自己收掉`。
"""

from __future__ import annotations

import os

from loommux.platforms.linux.in_kernel import start_warden, watch_keeper
from loommux.platforms.process_tree.linux import warden


def guard_life(parent: int, home: str) -> str | None:
    """核对 kernel 是它自己进程组的组长、守护者仍是父进程，拉起守夜人（``warden.py``），把守护者的 pidfd 交给它。

    jupyter_client 在 POSIX 上开新会话、直接 exec 成 kernel，守护者就是 kernel 的父进程，``parent`` 就是它的进程号。
    """

    kernel = os.getpid()
    # 与守护者认这一生时同一条规则（:func:`loommux.platforms.process_tree.keeper.boundary_of`）：守夜人收的时候对这个进程组发 SIGKILL，
    # 认错了组，收掉的可能是终端、编辑器与它们周围的一切。kernel 是组长，组里就只有它与它的后代：别的会话里的进程进不了这个组。
    if os.getpgrp() != kernel:
        return "not_own_group"
    if (watched := watch_keeper(parent)) is None:
        warden.reap(kernel, warden.started(kernel), home)
    start_warden(warden.__file__, watched, str(kernel), home)
    return None
