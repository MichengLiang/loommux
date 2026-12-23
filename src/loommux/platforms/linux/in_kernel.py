"""Linux 上 kernel 进程向操作系统要的设施：原文。接口与每一项的意思在 ``platforms/in_kernel.py`` 的 ``InKernel``。

只用标准库：kernel 有开机预算。守夜人是边界的一部分，在 ``platforms/systemd_scope``、``platforms/process_tree/linux``。

见 :ref:`两个方向`、:ref:`守夜人与唤醒：职责留在 kernel 里，做法交给平台`。
"""

from __future__ import annotations

import os
import select
import signal
import socket
import subprocess
import sys
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import TYPE_CHECKING

from loommux.platforms import WARDEN_FILE

if TYPE_CHECKING:
    from asyncio import AbstractEventLoop


def launched_environment() -> dict[str, str]:
    """读 ``/proc/self/environ``：exec 时的环境，ipykernel 后来改写 ``os.environ`` 改不到它。"""

    # os.environ 也是这样解码的：文件系统编码，解不了的字节留成代理字符。
    entries = Path("/proc/self/environ").read_bytes().split(b"\0")
    pairs = (os.fsdecode(entry).partition("=") for entry in entries if entry)
    return {name: value for name, _, value in pairs}


def before_fork(callback: Callable[[], object]) -> None:
    """``os.register_at_fork`` 的 before 钩子：按登记的逆序调用，登记得晚的先跑。"""

    os.register_at_fork(before=callback)


def log_descriptor(value: str) -> int:
    """环境里是 fd 号：守护者经 ``pass_fds`` 交来的写端。设成不可继承（使用者的子进程不继承这根管道）、不阻塞。"""

    descriptor = int(value)
    os.set_inheritable(descriptor, False)
    os.set_blocking(descriptor, False)
    return descriptor


def wait_writable(descriptor: int, seconds: float) -> bool:
    """``select`` 等写端。"""

    _, ready, _ = select.select([], [descriptor], [], seconds)
    return bool(ready)


def wake_on_signal(loop: AbstractEventLoop) -> Sequence[object]:
    """asyncio 的 ``add_signal_handler`` 做的那件事：一对 socket，写端登记为唤醒描述符，读端挂在事件循环上，读到的字节丢掉。

    选择器事件循环不登记唤醒描述符时，信号叫不醒睡在等待里的主线程。两端交回给调用方留住：socket 对象被回收就会关掉描述符，
    唤醒随之失效。
    """

    receive, send = socket.socketpair()
    receive.setblocking(False)
    send.setblocking(False)
    loop.add_reader(receive.fileno(), receive.recv, 4096)
    signal.set_wakeup_fd(send.fileno(), warn_on_full_buffer=False)
    return receive, send


# Linux 上几种边界的守夜人共用的两步（systemd_scope、process_tree）：怎样核对守护者、怎样拉起守夜人与边界无关。
# 一个 kernel 进程只起一个守夜人：它的 Popen 随这个进程活着。被回收时，Python 会把还在跑的子进程当作忘了等的报 ResourceWarning。
_KEPT: list[object] = []


def watch_keeper(parent: int) -> int | None:
    """开守护者的 pidfd，再核对父进程仍是它：成立时交回这个 pidfd；守护者在 kernel 启动期间已经不在时为 None。

    孤儿过继是永久的：此刻父进程还是守护者，先打开的 pidfd 就指向活着的它，不会撞上被复用的进程号（:ref:`守护者不在了，这一生自己收掉`）。
    """

    try:
        watched = os.pidfd_open(parent)
    except ProcessLookupError:
        return None
    if os.getppid() != parent:
        os.close(watched)
        return None
    return watched


def start_warden(script: str, watched: int, life: str, home: str) -> None:
    """在新会话里以 ``python -I -S`` 运行守夜人的脚本，参数是守护者的 pidfd、它守的是哪一生（``life``）与这一生的目录 ``home``，再留下它的号。

    pidfd 经 ``pass_fds`` 交过去，这一份随即关掉；subprocess 默认关掉其余的描述符。守夜人不能是 kernel 里的线程：kernel 自己先死时，线程随它
    没了，它派生的进程没人收。新会话：中断与对进程组发的信号都打不到它。
    """

    try:
        warden = subprocess.Popen(
            [sys.executable, "-I", "-S", script, str(watched), life, home],
            pass_fds=(watched,),
            start_new_session=True,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    finally:
        os.close(watched)
    _KEPT.append(warden)
    note_warden(home, warden.pid)


def note_warden(home: str, pid: int) -> None:
    """把守夜人的进程号写进这一生的目录：守护者道别时照它放过守夜人（:ref:`收掉以前先道别`）。"""

    Path(home, WARDEN_FILE).write_text(str(pid))
