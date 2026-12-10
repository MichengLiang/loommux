"""macOS 上 kernel 进程向操作系统要的几样：译本。

接口与每一项的意思在 ``platforms/in_kernel.py``，原文在 ``platforms/linux/in_kernel.py``。

只用标准库。fork 之前的钩子、日志管道、等写得进与唤醒与 Linux 一样，直接引用原文：事件循环同样是选择器，同样没有登记唤醒描述符。
拉起时的环境读 ``sysctl`` 的 ``KERN_PROCARGS2``；守夜人的脚本在旁边的 ``warden.py``。

见 :ref:`macOS 的译本`。
"""

from __future__ import annotations

import ctypes
import os
import subprocess
import sys

from loommux.platforms.linux.in_kernel import before_fork as before_fork
from loommux.platforms.linux.in_kernel import log_descriptor as log_descriptor
from loommux.platforms.linux.in_kernel import wait_writable as wait_writable
from loommux.platforms.linux.in_kernel import wake_on_signal as wake_on_signal
from loommux.platforms.macos import warden

# 一个 kernel 进程只起一个守夜人：它的 Popen 随这个进程活着。被回收时，Python 会把还在跑的子进程当作忘了等的报 ResourceWarning。
_KEPT: list[object] = []

# sys/sysctl.h 的编号。
_CTL_KERN = 1
_KERN_ARGMAX = 8
_KERN_PROCARGS2 = 49


def launched_environment() -> dict[str, str]:
    """读 ``sysctl`` 的 ``KERN_PROCARGS2``：exec 时内核拷进进程的参数与环境，ipykernel 后来改写 ``os.environ`` 改不到它。

    ``os.environ`` 与 ``posix.environ`` 是同一个字典，改写一个就改写了另一个，取不回 exec 时的样子。
    """

    argmax = ctypes.c_int()
    _sysctl((_CTL_KERN, _KERN_ARGMAX), ctypes.byref(argmax), ctypes.sizeof(argmax))
    buffer = ctypes.create_string_buffer(argmax.value)
    size = _sysctl((_CTL_KERN, _KERN_PROCARGS2, os.getpid()), buffer, argmax.value)
    return _environment(buffer.raw[:size])


def _sysctl(name: tuple[int, ...], into: object, capacity: int) -> int:
    """调 ``sysctl(3)`` 读 ``name``，写进 ``into``（至多 ``capacity`` 字节），交回实际写了多少字节。"""

    libc = ctypes.CDLL(None, use_errno=True)
    # 写全参数类型：size_t 按 int 传，arm64 上高 32 位是垃圾。
    libc.sysctl.argtypes = (
        ctypes.POINTER(ctypes.c_int),
        ctypes.c_uint,
        ctypes.c_void_p,
        ctypes.POINTER(ctypes.c_size_t),
        ctypes.c_void_p,
        ctypes.c_size_t,
    )
    libc.sysctl.restype = ctypes.c_int
    size = ctypes.c_size_t(capacity)
    if libc.sysctl((ctypes.c_int * len(name))(*name), len(name), into, ctypes.byref(size), None, 0) != 0:
        number = ctypes.get_errno()
        raise OSError(number, os.strerror(number))
    return size.value


def _environment(buffer: bytes) -> dict[str, str]:
    """``KERN_PROCARGS2`` 的缓冲里的环境。

    缓冲依次是：int 的 argc；exec 的路径，后面补齐若干 NUL；argc 个以 NUL 结尾的参数；以 NUL 结尾的环境串，到第一个空串为止；再往后
    是内核给的 apple 串（``executable_path=…`` 之类），长得像环境却不是。参数里可以有空串，所以按 argc 数，不按“跳过空串”数。
    """

    argc = int.from_bytes(buffer[:4], sys.byteorder)
    start = buffer.index(b"\0", 4)
    while start < len(buffer) and buffer[start] == 0:
        start += 1
    environment: dict[str, str] = {}
    for entry in buffer[start:].split(b"\0")[argc:]:
        if not entry:
            break
        # os.environ 也是这样解码的：文件系统编码，解不了的字节留成代理字符。
        name, _, value = os.fsdecode(entry).partition("=")
        environment[name] = value
    return environment


def guard_life(parent: int, home: str) -> str | None:
    """核对 kernel 是它自己进程组的组长、守护者仍是父进程，拉起守夜人（``warden.py``），参数是守护者与 kernel 的进程号。

    jupyter_client 在 POSIX 上开新会话、直接 exec 成 kernel，守护者就是 kernel 的父进程，``parent`` 就是它的进程号。kqueue 不随 fork
    传给子进程，等守护者的登记与登记以后的核对都由守夜人自己做，这里不登记。
    """

    kernel = os.getpid()
    # 与守护者认这一生时同一条规则（platforms/macos/keeper.py 的 boundary_of）：守夜人收的时候对这个进程组发 SIGKILL，认错了组，
    # 收掉的可能是终端、编辑器与它们周围的一切。kernel 是组长，组里就只有它与它的后代：别的会话里的进程进不了这个组。
    if os.getpgrp() != kernel:
        return "not_own_group"
    # 孤儿过继是永久的：父进程已经不是守护者，守护者在 kernel 启动期间就不在了。
    if os.getppid() != parent:
        warden.reap(kernel, home)
    # 守夜人不能是 kernel 里的线程：kernel 自己先死时，线程随它没了。新会话：中断与对进程组发的信号都打不到它。
    _KEPT.append(
        subprocess.Popen(
            [sys.executable, "-I", "-S", warden.__file__, str(parent), str(kernel), home],
            start_new_session=True,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    )
    return None
