"""Windows 上 kernel 进程向操作系统要的几样：留好的口。

接口与每一项的意思在 ``platforms/in_kernel.py``，原文在 ``platforms/linux/in_kernel.py``。每一项的说明写 Windows 上要怎样（loommux#029 的
实测），函数体说还没有译本：没有译本时 kernel 起不来（守护者那一侧在拉起时就说了），这里一项都走不到。只用标准库。

见 :ref:`Windows：留好的口`。
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import TYPE_CHECKING

from loommux.platforms.windows import UNTRANSLATED

if TYPE_CHECKING:
    from asyncio import AbstractEventLoop


def launched_environment() -> dict[str, str]:
    """``nt.environ``：exec 时的快照，ipykernel 后来改写 ``os.environ`` 改不到它（实测：它后设的 ``TERM`` 不在里面）。"""

    raise NotImplementedError(UNTRANSLATED)


def before_fork(callback: Callable[[], object]) -> None:
    """Windows 上没有 fork：什么都不做。"""

    raise NotImplementedError(UNTRANSLATED)


def log_descriptor(value: str) -> int:
    """环境里是守护者交来的句柄（``platforms/windows/keeper.py`` 的 ``hand_over``）：``msvcrt.open_osfhandle`` 变回描述符，设成不可继承、不阻塞。"""

    raise NotImplementedError(UNTRANSLATED)


def wait_writable(descriptor: int, seconds: float) -> bool:
    """Windows 的 ``select`` 只收 socket：等管道写得进要另一条路，由译本定。"""

    raise NotImplementedError(UNTRANSLATED)


def wake_on_signal(loop: AbstractEventLoop) -> Sequence[object]:
    """什么都不用装，交回空的：事件循环是 Proactor，asyncio 已经登记了唤醒套接字，``add_reader`` 抛 NotImplementedError（实测）。"""

    raise NotImplementedError(UNTRANSLATED)


def guard_life(parent: int, home: str) -> str | None:
    """守夜人用不着：守护者持有作业的唯一句柄，它一消失，系统收掉整组。

    交回原因，ipykernel 的轮询照旧：``ParentPollerWindows`` 同时管中断，不能关。``parent`` 在 Windows 上是父进程的句柄，不是进程号。
    这一生的目录由谁删，译本再定。
    """

    raise NotImplementedError(UNTRANSLATED)
