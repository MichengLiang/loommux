"""进程树在 macOS 上：kernel 那一侧，起这一生的守夜人。接口与意思在 ``platforms/in_kernel.py`` 的 ``Guard``。

只用标准库。守夜人的脚本在旁边的 ``warden.py``。

见 :ref:`macOS 的译本`。
"""

from __future__ import annotations

import os
import subprocess
import sys

from loommux.platforms.linux.in_kernel import note_warden
from loommux.platforms.process_tree.macos import warden

# 一个 kernel 进程只起一个守夜人：它的 Popen 随这个进程活着。被回收时，Python 会把还在跑的子进程当作忘了等的报 ResourceWarning。
_KEPT: list[object] = []


def guard_life(parent: int, home: str) -> str | None:
    """核对 kernel 是它自己进程组的组长、守护者仍是父进程，拉起守夜人（``warden.py``），参数是守护者与 kernel 的进程号。

    jupyter_client 在 POSIX 上开新会话、直接 exec 成 kernel，守护者就是 kernel 的父进程，``parent`` 就是它的进程号。kqueue 不随 fork
    传给子进程，等守护者的登记与登记以后的核对都由守夜人自己做，这里不登记。
    """

    kernel = os.getpid()
    # 与守护者认这一生时同一条规则（:func:`loommux.platforms.process_tree.keeper.boundary_of`）：守夜人收的时候对这个进程组发 SIGKILL，认错了组，
    # 收掉的可能是终端、编辑器与它们周围的一切。kernel 是组长，组里就只有它与它的后代：别的会话里的进程进不了这个组。
    if os.getpgrp() != kernel:
        return "not_own_group"
    # 孤儿过继是永久的：父进程已经不是守护者，守护者在 kernel 启动期间就不在了。
    if os.getppid() != parent:
        warden.reap(kernel, home)
    # 守夜人不能是 kernel 里的线程：kernel 自己先死时，线程随它没了。新会话：中断与对进程组发的信号都打不到它。
    started = subprocess.Popen(
        [sys.executable, "-I", "-S", warden.__file__, str(parent), str(kernel), home],
        start_new_session=True,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    _KEPT.append(started)
    note_warden(home, started.pid)
    return None
