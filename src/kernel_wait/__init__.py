"""kernel-wait：格子只启动，等待在别处。

守护者按名字拉起与收掉 IPython kernel，把每个 kernel 的消息归成此刻；格子在 kernel 里登记监视，观察者在 kernel 之外等。
设计见 ``docs/explanation/design.rst``，规格见 ``docs/reference/spec.rst``。

公开的名字按需导入（PEP 562 的模块 ``__getattr__``）：kernel 开机时以 ``--ext kernel_wait.watches`` 加载监视登记处，
导入子模块会先执行本文件，守护者一侧的依赖（Hypermorph、jupyter_client）因此不进每个 kernel 的开机。
"""

from __future__ import annotations

import importlib
from typing import TYPE_CHECKING

_HOMES = {
    "daemon": "kernel_wait.application",
    "Daemon": "kernel_wait.application",
    "NameTakenError": "kernel_wait.application",
    "Kernel": "kernel_wait.kernel",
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
}

__all__ = [
    "Daemon",
    "Kernel",
    "NameTakenError",
    "Wakeup",
    "cell",
    "cell_finished",
    "cell_part",
    "cell_settled",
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
    from kernel_wait.application import Daemon, NameTakenError, daemon
    from kernel_wait.kernel import Kernel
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
    home = _HOMES.get(name)
    if home is None:
        raise AttributeError(f"module 'kernel_wait' has no attribute {name!r}")
    return getattr(importlib.import_module(home), name)


def __dir__() -> list[str]:
    return __all__
