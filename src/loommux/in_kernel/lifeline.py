"""kernel 里：守护者不在了，这一生自己收掉，作为 IPython 扩展加载（``--ext loommux.in_kernel.lifeline``）。

守护者在重启、回收与自己退出时收掉每一生；它被 SIGKILL，或托管它的宿主不经收束就退出时，来不及做。这时由这一生自己收：
扩展在 kernel 开机时请平台起一个守夜人，守护者一退出，守夜人删掉这一生的目录、收掉这一生（:ref:`守护者不在了，这一生自己收掉`）。
怎样核对、怎样等、怎样收是这一生那一种边界的事（原文是 pidfd 与 ``cgroup.kill``，:ref:`守夜人与唤醒：职责留在 kernel 里，做法交给平台`）；
这里留着 IPython 那一侧：守护者是谁、这一生的目录在哪、用的哪一种边界（守护者写在环境里），守夜人起来以后换掉 ipykernel 自己的三样：父进程轮询，
退出时收后代，与一答应退出就停主循环（:ref:`收掉以前先道别`）。
"""

from __future__ import annotations

import asyncio
import logging
import os
import signal
from collections.abc import Awaitable, Callable
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING

from loommux.contract import logs
from loommux.contract.names import BOUNDARY_VARIABLE
from loommux.platforms.in_kernel import guards

if TYPE_CHECKING:
    from ipykernel.kernelbase import Kernel
    from IPython.core.interactiveshell import InteractiveShell

_log = logging.getLogger(__name__)


# 一个 kernel 进程只有一个 shell、一生：登记过的收场放在这里，照登记的先后等。
_farewells: list[Callable[[], Awaitable[None]]] = []


def before_leaving(farewell: Callable[[], Awaitable[None]]) -> None:
    """登记一样收场：这一生被请走时，主循环停下以前等它做完（:ref:`收掉以前先道别`）。

    开机时由用得着的扩展来登记，这里不认识它们（:ref:`能力认识水电，水电不认识能力`）。``farewell`` 在控制线程的事件循环上调用、等待，那时主壳的循环还在转；
    等不等得完，由守护者的期限管。守夜人没拉起来时，退出照 ipykernel 自己的来，登记过的不会被等。
    """

    _farewells.append(farewell)


async def _take_leave(kernel: Kernel, shell: InteractiveShell) -> None:
    """ipykernel 答应 ``shutdown_request`` 以后、停下各条线程以前，在控制线程上等它；顶替的是它自己收后代的那一段，余下的后代由守护者照边界收。

    依次做三件，哪一件等不完都由守护者的期限管（:ref:`收掉以前先道别`）：

    * 等前台那一格收完尾：道别时它刚被打断，回执还没发出，送回执的线程先停了，就往守护者的标准错误里打上百行回溯。
    * 等登记过的收场（:func:`before_leaving`）：它们多半要在主壳的事件循环上做，循环一停，就再也轮不到了。
    * 给自己进程组里的后代发一次 SIGTERM，不等：Python 退出时先等线程，线程里常常正等着一个子进程，它不走，``atexit`` 就轮不到。
    """

    # 锁归主线程的事件循环，这里在另一个线程上：等不了它，只能隔一会儿看一眼。
    while kernel._main_asyncio_lock.locked():  # noqa: ASYNC110
        await asyncio.sleep(0.01)
    for farewell in _farewells:
        await farewell()
    # _agree 押后的那一步：主循环从这里起可以停了。
    shell.exit_now = True
    kernel._signal_children(signal.SIGTERM)


async def _agree(restart: bool) -> dict[str, object]:
    """顶替 ipykernel 的 ``do_shutdown``：回答照旧，只是先不设 ``exit_now``，由 :func:`_take_leave` 收完尾再设。"""

    return {"status": "ok", "restart": restart}


def load_ipython_extension(shell: InteractiveShell) -> None:
    # 扩展在 ipykernel 的 initialize() 里加载：父进程轮询已经建好，要到 start() 才启动，所以这里关得掉它。
    from ipykernel.kernelapp import IPKernelApp

    app = IPKernelApp.instance()
    # jupyter_client 交的 JPY_PARENT_PID：守护者。
    parent = int(app.parent_handle)
    if not parent:
        logs.event(_log, "lifeline.absent", why="no_daemon")
        return
    # 连接文件所在的目录就是这一生的目录：套接字、连接文件与历史库都在里面（keeper/life/process.py 的 KernelProcess）。
    home = str(Path(app.connection_file).parent)
    if (why := guards[os.environ[BOUNDARY_VARIABLE]].guard_life(parent, home)) is not None:
        logs.event(_log, "lifeline.absent", why=why)
        return
    # 守夜人起来了才关：ipykernel 的父进程轮询有启动竞态（https://github.com/ipython/ipykernel/issues/1605），察觉了也只让
    # kernel 自己退出。同一件事只有一个管的人；上面任何一步没成，它照旧。
    app.poller = None
    # constraint: 收后代也只有一个管的人。ipykernel 7.4 答应 shutdown_request 以后，先给自己进程组里的后代反复发 SIGTERM，等到一个不剩才退出；
    #  被杀掉却没人收尸的（kernel 里一个普通的 Popen）一直算在内，一轮信号要等 14 秒，``atexit`` 轮不到，道别的期限先到了。 @e4321c6e
    app.kernel._progressively_terminate_all_children = partial(_take_leave, app.kernel, shell)
    # constraint: ipykernel 7.4 一答应 shutdown_request 就设 exit_now，0.1 秒以后停下主循环，不等别的：监视的 finally、收到打断还要收拾一会儿的
    #  异步格子，超过这 0.1 秒就被截断。 @2d0c40fd
    app.kernel.do_shutdown = _agree
