"""macOS 上守护者向操作系统要的设施：译本。

接口与每一项的意思在 ``platforms/keeper.py`` 的 ``Keeper``，原文在 ``platforms/linux/keeper.py``。中断、杀、只看不收、ipc、交日志管道与要栈，
与 Linux 一样，直接引用原文。macOS 没有 cgroup，边界只有进程树一种，在 ``platforms/process_tree``。

见 :ref:`macOS 的译本`。
"""

from __future__ import annotations

import contextlib
import os
import select

import psutil

from loommux.platforms.linux.keeper import dump_stacks_on_request as dump_stacks_on_request
from loommux.platforms.linux.keeper import exit_code as exit_code
from loommux.platforms.linux.keeper import gone as gone
from loommux.platforms.linux.keeper import hand_over as hand_over
from loommux.platforms.linux.keeper import interrupt as interrupt
from loommux.platforms.linux.keeper import kill as kill
from loommux.platforms.linux.keeper import transport as transport

# 读不到一个进程时的几种情形：已经退出、成了僵尸、或不是这个用户的。
_UNREADABLE = (psutil.NoSuchProcess, psutil.AccessDenied)


def exit_descriptor(pid: int) -> int:
    """kqueue 登记这个进程的退出（``KQ_NOTE_EXIT``），交出 kqueue 的一份描述符：进程退出时它变得可读；不收进程。

    交出的是 ``os.dup`` 的那一份：kqueue 对象被回收时会关掉它自己的描述符。登记时进程已经不在，交回一个已经可读的管道读端。
    """

    queue = select.kqueue()
    try:
        flags = select.KQ_EV_ADD | select.KQ_EV_ONESHOT
        queue.control([select.kevent(pid, filter=select.KQ_FILTER_PROC, flags=flags, fflags=select.KQ_NOTE_EXIT)], 0)
    except ProcessLookupError:
        reading, writing = os.pipe()
        os.write(writing, b"\0")
        os.close(writing)
        return reading
    else:
        return os.dup(queue.fileno())
    finally:
        queue.close()


def cwd(pid: int) -> str | None:
    """psutil 读进程的工作目录；进程已经不在、或读不到时为 None。"""

    with contextlib.suppress(*_UNREADABLE):
        return psutil.Process(pid).cwd()
    return None


def client_at(client: tuple[str, int], server_port: int) -> int | None:
    """逐个进程问它的 TCP 连接：全机一次读完的那个接口在 macOS 上要 root，自己用户的进程逐个读不用。"""

    for process in psutil.process_iter():
        with contextlib.suppress(*_UNREADABLE):
            connections = process.net_connections("tcp")
            if any(found.laddr == client and found.raddr and found.raddr.port == server_port for found in connections):
                return process.pid
    return None


def unmet() -> str | None:
    """什么都不缺：macOS 上的设施（kqueue、``proc_pidinfo``、``sysctl``）都在标准库与系统里。"""

    return None
