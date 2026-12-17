"""kernel 里：守护者不在了，这一生自己收掉，作为 IPython 扩展加载（``--ext loommux.in_kernel.lifeline``）。

守护者在重启、回收与自己退出时收掉每一生；它被 SIGKILL，或托管它的宿主不经收束就退出时，来不及做。这时由这一生自己收：
扩展在 kernel 开机时请平台起一个守夜人，守护者一退出，守夜人删掉这一生的目录、收掉这一生（:ref:`守护者不在了，这一生自己收掉`）。
怎样核对、怎样等、怎样收是这一生那一种边界的事（原文是 pidfd 与 ``cgroup.kill``，:ref:`守夜人与唤醒：职责留在 kernel 里，做法交给平台`）；
这里留着 IPython 那一侧：守护者是谁、这一生的目录在哪、用的哪一种边界（守护者写在环境里），守夜人起来以后关掉 ipykernel 自己的父进程轮询。
"""

from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import TYPE_CHECKING

from loommux.contract import logs
from loommux.contract.names import BOUNDARY_VARIABLE
from loommux.platforms.in_kernel import guards

if TYPE_CHECKING:
    from IPython.core.interactiveshell import InteractiveShell

_log = logging.getLogger(__name__)


def load_ipython_extension(_shell: InteractiveShell) -> None:
    # 扩展在 ipykernel 的 initialize() 里加载：父进程轮询已经建好，要到 start() 才启动，所以这里关得掉它。
    from ipykernel.kernelapp import IPKernelApp

    app = IPKernelApp.instance()
    # jupyter_client 交的 JPY_PARENT_PID：守护者。
    parent = int(app.parent_handle)
    if not parent:
        logs.event(_log, "lifeline.absent", why="no_daemon")
        return
    # 连接文件所在的目录就是这一生的目录：套接字、连接文件与历史库都在里面（keeper/process.py 的 KernelProcess）。
    home = str(Path(app.connection_file).parent)
    if (why := guards[os.environ[BOUNDARY_VARIABLE]].guard_life(parent, home)) is not None:
        logs.event(_log, "lifeline.absent", why=why)
        return
    # 守夜人起来了才关：ipykernel 的父进程轮询有启动竞态（https://github.com/ipython/ipykernel/issues/1605），察觉了也只让
    # kernel 自己退出。同一件事只有一个管的人；上面任何一步没成，它照旧。
    app.poller = None
