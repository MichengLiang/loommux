"""Windows 上守护者向操作系统要的设施：留好的口。

接口与每一项的意思在 ``platforms/keeper.py`` 的 ``Keeper``，原文在 ``platforms/linux/keeper.py``。每一项的说明写 Windows 上要怎样（loommux#029
的实测），函数体说还没有译本。边界是作业对象，在 ``platforms/job_object``。

守护者起得来，kernel 起不来：守护者开机时调的 ``dump_stacks_on_request`` 什么都不做。拉起路径上走在 ``enclose`` 之前的两样照实测写成
Windows 上的做法，不能先说那一句：``transport`` 在 ``KernelProcess`` 的构造里，在监督的舱壁之外，抛出会带倒整个监督；``hand_over`` 在日志
管道开好、收管道的 ``try`` 之前，抛出会漏掉管道的两端。拉起走到 ``enclose`` 才说，kernel 对象记为没能启动，原因就是这一句。

见 :ref:`Windows：留好的口`。
"""

from __future__ import annotations

import msvcrt
import os
from pathlib import Path

import psutil

from loommux.platforms.windows import UNTRANSLATED


def gone(pid: int) -> bool:
    """``WaitForSingleObject(进程句柄, 0)``：只看不收。"""

    raise NotImplementedError(UNTRANSLATED)


def exit_code(pid: int) -> int | None:
    """``GetExitCodeProcess``：读退出码不关句柄，进程号在句柄关掉之前不会复用。"""

    raise NotImplementedError(UNTRANSLATED)


def exit_descriptor(pid: int) -> int:
    """Windows 上等的是进程句柄，不是描述符；anyio 在 Windows 上只等 socket 可读，要把“句柄有了信号”变成一个可读的 socket（推断）。"""

    raise NotImplementedError(UNTRANSLATED)


def interrupt(pid: int) -> None:
    """jupyter_client 的中断事件（``JPY_INTERRUPT_EVENT``）：只落到 kernel 进程，与“中断只打前台”同义；事件句柄在拉起时按进程号记下。

    实测死循环 0.15 秒、异步格子 0.69 秒停下；阻塞的 C 调用要等它返回（ipykernel 的 ``ParentPollerWindows`` 用 ``interrupt_main``）。
    """

    raise NotImplementedError(UNTRANSLATED)


def kill(pid: int) -> None:
    """``TerminateProcess``。"""

    raise NotImplementedError(UNTRANSLATED)


def cwd(pid: int) -> str | None:
    """读真解释器的工作目录，不是启动器的：kernel 的进程号是启动器的（psutil）。"""

    raise NotImplementedError(UNTRANSLATED)


def client_at(client: tuple[str, int], server_port: int) -> int | None:
    """全机的 TCP 连接一次读完（psutil；没有在 Windows 上跑过）。

    不说还没有译本：它在 MCP 客户端开流时就被问到，那时还没有 kernel，抛出会连门一起弄坏。
    """

    return next(
        (found.pid for found in psutil.net_connections("tcp") if found.laddr == client and found.raddr and found.raddr.port == server_port),
        None,
    )


def transport(directory: Path) -> dict[str, str]:
    """TCP，只听回环地址：Windows 上没有 ZMQ 的 ipc（实测 ``zmq.has("ipc")`` 为假，起 kernel 报 Protocol not supported）。

    译本还要开 jupyter_client 的 CurveZMQ 传输加密：回环上的端口，同一台机器上别的用户也连得上。没有译本时拉起在 ``enclose`` 停下，
    kernel 不会在没加密的端口上跑起来。
    """

    return {"transport": "tcp", "ip": "127.0.0.1"}


def hand_over(descriptor: int) -> tuple[str, dict[str, object]]:
    """环境里写写端的句柄，设成可继承：没有 ``pass_fds``，jupyter_client 以 ``close_fds=False`` 拉起，可继承的句柄都交给子进程。

    kernel 那一侧用 ``msvcrt.open_osfhandle`` 把句柄变回描述符。译本还要让拉起互斥：同时拉起的别的 kernel 也会继承这根管道
    （实测：漏给子孙的句柄让读端等不到结尾）。
    """

    os.set_inheritable(descriptor, True)
    return str(msvcrt.get_osfhandle(descriptor)), {}


def dump_stacks_on_request() -> None:
    """什么都不做：Windows 上没有 ``SIGUSR1``，``faulthandler.register`` 也没有；从外面要栈的路由译本定。

    不说还没有译本：守护者开机时就调它，守护者要起得来，拉起 kernel 时才说那一句。
    """


def unmet() -> str | None:
    """什么都不做：守护者这一侧不因译本缺着起不来，拉起 kernel 时 ``enclose`` 再说还没有译本。"""

    return None
