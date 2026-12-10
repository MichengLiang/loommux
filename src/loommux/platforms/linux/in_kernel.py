"""Linux 上 kernel 进程向操作系统要的几样：原文。接口与每一项的意思在 ``platforms/in_kernel.py``。

只用标准库：kernel 有开机预算。守夜人的脚本在旁边的 ``warden.py``。

见 :ref:`守夜人与唤醒：职责留在 kernel 里，做法交给平台`、:ref:`守护者不在了，这一生自己收掉`。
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

from loommux.platforms.linux import warden

if TYPE_CHECKING:
    from asyncio import AbstractEventLoop

# 一个 kernel 进程只起一个守夜人：它的 Popen 随这个进程活着。被回收时，Python 会把还在跑的子进程当作忘了等的报 ResourceWarning。
_KEPT: list[object] = []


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


def guard_life(parent: int, home: str) -> str | None:
    """核对守护者还在，在这一生的 scope 里拉起守夜人（``warden.py``），把守护者的 pidfd 交给它。

    systemd-run --scope exec 成 kernel，守护者就是 kernel 的父进程，``parent`` 就是它的进程号。
    """

    life = _cgroup("self")
    # 与守护者读这一生时同一条规则（platforms/linux/keeper.py 的 boundary_of）。kernel 读 /proc/self 时 systemd-run 早已 exec 成它，
    # 读到的就是这一生的 scope；仍再守一层：写错一个 cgroup，收掉的可能是终端、编辑器与它们周围的一切。守护者已经不在时读不到
    # 它的 cgroup，只剩“是一个 scope”这一条。
    try:
        keeper: str | None = _cgroup(str(parent))
    except OSError:
        keeper = None
    if not life.endswith(".scope") or life == keeper:
        return "not_own_scope"
    try:
        watched = os.pidfd_open(parent)
    except ProcessLookupError:
        warden.reap(life, home)
    # 孤儿过继是永久的：此刻父进程还是守护者，先打开的 pidfd 就指向活着的它，不会撞上被复用的进程号。不是，守护者在
    # kernel 启动期间已经不在。
    if os.getppid() != parent:
        warden.reap(life, home)
    try:
        # 守夜人不能是 kernel 里的线程：kernel 自己先死时，线程随它没了，它派生的进程还在这一生里没人收。新会话：中断与
        # 对进程组发的信号都打不到它；pidfd 经 pass_fds 交过去，subprocess 默认关掉其余的描述符。
        _KEPT.append(
            subprocess.Popen(
                [sys.executable, "-I", "-S", warden.__file__, str(watched), life, home],
                pass_fds=(watched,),
                start_new_session=True,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        )
    finally:
        os.close(watched)
    return None


def _cgroup(pid: str) -> str:
    """进程所在的 cgroup 目录（cgroup v2 只有一行 ``0::<路径>``）。"""

    with open(f"/proc/{pid}/cgroup") as entry:
        return "/sys/fs/cgroup" + entry.read().split("::", 1)[1].strip()
