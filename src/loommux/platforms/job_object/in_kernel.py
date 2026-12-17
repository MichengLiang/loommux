"""Windows 的作业对象：kernel 那一侧，留好的口。接口与意思在 ``platforms/in_kernel.py`` 的 ``Guard``。只用标准库。

见 :ref:`Windows：留好的口`。
"""

from __future__ import annotations

from loommux.platforms.windows import UNTRANSLATED


def guard_life(parent: int, home: str) -> str | None:
    """守夜人用不着：守护者持有作业的唯一句柄，它一消失，系统收掉整组。

    交回原因，ipykernel 的轮询照旧：``ParentPollerWindows`` 同时管中断，不能关。``parent`` 在 Windows 上是父进程的句柄，不是进程号。
    这一生的目录由谁删，译本再定。
    """

    raise NotImplementedError(UNTRANSLATED)
