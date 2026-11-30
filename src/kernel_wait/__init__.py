"""kernel-wait：格子只启动，等待在别处。

一个守护者按名字拉起与收掉 IPython kernel。事情分在三个地方：

守护者（``kernel_wait.daemon``）
   托管在 Hypermorph 的 Workbench 里，或作为守护进程（``kernel-wait`` 命令）。每个 kernel 是一个活对象，名字就是它的身份；
   它的命令（交一格、看一眼、翻历史、中断、重启、回收）都立即返回。
   使用者在在场簿（对象 ``presence``）上声明“我还在，别收”，给管理员按组回收时看。
观察者（``kernel_wait.cell``、``look``、``wait``）
   交一格或看一眼，再等到结束、静默或到点。醒来那一页上是这一格的输出（看得见的字 8,192 token 以内整段，超了换成提示语）、
   等的监视，以及 ``<notice>`` 信封里环境的话。
门（``kernel_wait.create_app``）
   一个地址上的对象协议、``/inspector`` 的检查器、页面，与三条替隔着网络的读者等、交回醒来那一页的路由；
   ``/mcp`` 上是 MCP 门（``kernel_wait.McpDoor``），宿主只会说 MCP 的 Agent 经它管自己的 kernel，会话记得默认。
kernel 里
   ``watches`` 登记在后台跑的监视，格子登记完就结束；``Outputs[n]`` 读这一生每一格的输出；环境说话用 ``notify`` 与
   ``speaker``；``Kernels`` 连回守护者，领别的 kernel、取它们的句柄。
"""

from __future__ import annotations

import importlib
from typing import TYPE_CHECKING

_HOMES = {
    "daemon": "kernel_wait.application",
    "Daemon": "kernel_wait.application",
    "NameTakenError": "kernel_wait.application",
    "NoParentError": "kernel_wait.application",
    "SlashInNameError": "kernel_wait.application",
    "TimelessPolicyError": "kernel_wait.application",
    "AwayUndeclaredError": "kernel_wait.selection",
    "Presence": "kernel_wait.presence",
    "NotAKernelError": "kernel_wait.presence",
    "Kernel": "kernel_wait.kernel",
    "OperatedSinceError": "kernel_wait.kernel",
    "wait": "kernel_wait.waiting",
    "cell": "kernel_wait.waiting",
    "Wakeup": "kernel_wait.waiting",
    "is_idle": "kernel_wait.waiting",
    "cell_finished": "kernel_wait.waiting",
    "cell_settled": "kernel_wait.waiting",
    "watch_finished": "kernel_wait.waiting",
    "cell_part": "kernel_wait.waiting",
    "watch_part": "kernel_wait.waiting",
    "look": "kernel_wait.waiting",
    "glance_finished": "kernel_wait.waiting",
    "glance_part": "kernel_wait.waiting",
    "notify": "kernel_wait.sideband",
    "speaker": "kernel_wait.sideband",
    "create_app": "kernel_wait.http",
    "McpDoor": "kernel_wait.mcp",
}

__all__ = [
    "AwayUndeclaredError",
    "Daemon",
    "Kernel",
    "McpDoor",
    "NameTakenError",
    "NoParentError",
    "NotAKernelError",
    "OperatedSinceError",
    "Presence",
    "SlashInNameError",
    "TimelessPolicyError",
    "Wakeup",
    "cell",
    "cell_finished",
    "cell_part",
    "cell_settled",
    "create_app",
    "daemon",
    "glance_finished",
    "glance_part",
    "is_idle",
    "look",
    "notify",
    "speaker",
    "wait",
    "watch_finished",
    "watch_part",
]

if TYPE_CHECKING:
    from kernel_wait.application import Daemon, NameTakenError, NoParentError, SlashInNameError, TimelessPolicyError, daemon
    from kernel_wait.http import create_app
    from kernel_wait.kernel import Kernel, OperatedSinceError
    from kernel_wait.mcp import McpDoor
    from kernel_wait.presence import NotAKernelError, Presence
    from kernel_wait.selection import AwayUndeclaredError
    from kernel_wait.sideband import notify, speaker
    from kernel_wait.waiting import (
        Wakeup,
        cell,
        cell_finished,
        cell_part,
        cell_settled,
        glance_finished,
        glance_part,
        is_idle,
        look,
        wait,
        watch_finished,
        watch_part,
    )


def __getattr__(name: str) -> object:
    # 公开的名字按需导入（PEP 562）：kernel 开机时以 --ext kernel_wait.watches 等加载 kernel 一侧的模块，导入子模块会先执行
    # 本文件，守护者一侧的依赖（Hypermorph、jupyter_client）因此不进每个 kernel 的开机。
    home = _HOMES.get(name)
    if home is None:
        raise AttributeError(f"module 'kernel_wait' has no attribute {name!r}")
    return getattr(importlib.import_module(home), name)


def __dir__() -> list[str]:
    return __all__
