"""Linux 上 kernel 进程向操作系统要的设施：原文。接口与每一项的意思在 ``platforms/in_kernel.py`` 的 ``InKernel``。

只用标准库：kernel 有开机预算。守夜人是边界的一部分，在 ``platforms/systemd_scope``、``platforms/process_tree/linux``。

见 :ref:`两个方向`、:ref:`守夜人与唤醒：职责留在 kernel 里，做法交给平台`。
"""

from __future__ import annotations

import os
import select
import signal
import socket
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import TYPE_CHECKING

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
