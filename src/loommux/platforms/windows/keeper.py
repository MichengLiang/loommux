"""Windows 上守护者向操作系统要的几样：留好的口。

接口与每一项的意思在 ``platforms/keeper.py``，原文在 ``platforms/linux/keeper.py``。每一项的说明写 Windows 上要怎样（loommux#029 的实测），
函数体说还没有译本。

守护者起得来，kernel 起不来：守护者开机时调的 ``dump_stacks_on_request`` 什么都不做。拉起路径上走在 ``enclose`` 之前的两样照实测写成
Windows 上的做法，不能先说那一句：``transport`` 在 ``KernelProcess`` 的构造里，在监督的舱壁之外，抛出会带倒整个监督；``hand_over`` 在日志
管道开好、收管道的 ``try`` 之前，抛出会漏掉管道的两端。拉起走到 ``enclose`` 才说，kernel 对象记为没能启动，原因就是这一句。

见 :ref:`Windows：留好的口`。
"""

from __future__ import annotations

import msvcrt
import os
from collections.abc import Sequence
from pathlib import Path

import psutil

from loommux.platforms.windows import UNTRANSLATED


class Job:
    """这一生的边界：一个作业对象（``JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE``），守护者持有它唯一的句柄；守护者消失时系统收掉整组。"""

    def reap(self) -> None:
        """关掉作业的句柄，系统收掉作业里的全部进程（实测：启动器、真解释器与全部后代，含 ``DETACHED_PROCESS`` 与请求 breakaway 的）。"""

        raise NotImplementedError(UNTRANSLATED)

    def usage(self) -> tuple[int, int] | None:
        """作业的 CPU 记账与进程清单可读（``QueryInformationJobObject``），内存用 psutil 按清单汇总。"""

        raise NotImplementedError(UNTRANSLATED)


def enclose(argv: Sequence[str], label: str) -> list[str]:
    """kernel 要在真解释器起来之前进作业：venv 的 ``Scripts\\python.exe`` 是启动器，再派生真解释器，起完再装只装进启动器。

    实测可行的一条路：挂起拉起（``creationflags=CREATE_SUSPENDED``，jupyter_client 原样交给 ``Popen``），装进作业，再恢复。另一条：照
    systemd-run 的样子写一个先进作业、再派生 kernel 的小壳，与原文同形。

    拉起 kernel 时第一处说还没有译本的地方：它在 ``start_kernel`` 取 KernelSpec 时被调用，日志管道已由调用方收好，异常交给监督。
    """

    raise NotImplementedError(UNTRANSLATED)


def boundary_of(pid: int) -> Job:
    """作业在拉起时就装好了，就绪以后核对 kernel 在作业里（``IsProcessInJob``）。"""

    raise NotImplementedError(UNTRANSLATED)


def settled(pid: int) -> Job | None:
    """作业在拉起时就有了，没有要等的握手。"""

    raise NotImplementedError(UNTRANSLATED)


def gone(pid: int) -> bool:
    """``WaitForSingleObject(进程句柄, 0)``：只看不收。"""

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


def unstarted_reason() -> str | None:
    """拉起时开边界的若是一个小壳（见 ``enclose``），它说的话从这里交出。"""

    raise NotImplementedError(UNTRANSLATED)


def dump_stacks_on_request() -> None:
    """什么都不做：Windows 上没有 ``SIGUSR1``，``faulthandler.register`` 也没有；从外面要栈的路由译本定。

    不说还没有译本：守护者开机时就调它，守护者要起得来，拉起 kernel 时才说那一句。
    """
