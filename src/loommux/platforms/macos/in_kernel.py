"""macOS 上 kernel 进程向操作系统要的设施：译本。

接口与每一项的意思在 ``platforms/in_kernel.py`` 的 ``InKernel``，原文在 ``platforms/linux/in_kernel.py``。

只用标准库。fork 之前的钩子、日志管道、等写得进与唤醒与 Linux 一样，直接引用原文：事件循环同样是选择器，同样没有登记唤醒描述符。
拉起时的环境读 ``sysctl`` 的 ``KERN_PROCARGS2``。守夜人是边界的一部分，在 ``platforms/process_tree/macos``。

见 :ref:`macOS 的译本`。
"""

from __future__ import annotations

import ctypes
import os
import sys

from loommux.platforms.linux.in_kernel import before_fork as before_fork
from loommux.platforms.linux.in_kernel import log_descriptor as log_descriptor
from loommux.platforms.linux.in_kernel import wait_writable as wait_writable
from loommux.platforms.linux.in_kernel import wake_on_signal as wake_on_signal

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
