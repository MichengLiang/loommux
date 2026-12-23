"""kernel 进程向操作系统要的几样：两个方向的接口，与选出本机的那几份。

接口每一项的说明写原文的意思，原文在 ``platforms/linux/in_kernel.py`` 与 ``platforms/systemd_scope/in_kernel.py``；别处那一份照这个意思译。
设施（``InKernel``）选一份 ``native``；边界在 kernel 里的那一半（``Guard``）列出本机容得下的几种（``guards``），这一生用哪一种，守护者写在
它的环境里，守夜人扩展照它取。这一侧只牵出标准库：kernel 有开机预算，kernel 里的代码不带守护者的依赖。

见 :ref:`一个子包，一个进程问一次平台`、:ref:`守夜人与唤醒：职责留在 kernel 里，做法交给平台`。
"""

from __future__ import annotations

import sys
from collections.abc import Callable, Sequence
from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from asyncio import AbstractEventLoop


class InKernel(Protocol):
    """kernel 进程向操作系统要的设施，每一项的说明写 Linux 上的意思。"""

    def launched_environment(self) -> dict[str, str]:
        """这一生拉起时守护者交来的环境，不随后来对 ``os.environ`` 的改写变：Linux 上读 ``/proc/self/environ``。"""
        ...

    def before_fork(self, callback: Callable[[], object]) -> None:
        """每次 fork 之前调 ``callback``：Linux 上是 ``os.register_at_fork`` 的 before 钩子。"""
        ...

    def log_descriptor(self, value: str) -> int:
        """守护者交来的日志管道（环境里的值）变成一个可写的描述符：写不进时不阻塞，子进程不继承。"""
        ...

    def wait_writable(self, descriptor: int, seconds: float) -> bool:
        """等这个描述符写得进，最多 ``seconds`` 秒；写得进时为 True。"""
        ...

    def wake_on_signal(self, loop: AbstractEventLoop) -> Sequence[object]:
        """让信号叫醒这个事件循环（在主线程上调一次）；交回要随进程留住的东西。"""
        ...


class Guard(Protocol):
    """一种边界在 kernel 里要做的：起这一生的守夜人。说明写 systemd 的 scope 的意思。"""

    def guard_life(self, parent: int, home: str) -> str | None:
        """起这一生的守夜人：守护者一退出，它删掉这一生的目录 ``home``，收掉这一生。

        ``parent`` 是 jupyter_client 交的 ``JPY_PARENT_PID``（Linux 上是守护者的进程号）。守夜人起来了，它的进程号写进 ``home``
        （``platforms`` 的 ``WARDEN_FILE``），交回 None，调用方可以关掉 ipykernel 自己的父进程轮询；没起来交回原因，轮询照旧。
        守护者此刻已经不在时，当场收掉这一生，不返回。
        """
        ...


if sys.platform == "linux":
    from loommux.platforms.linux import in_kernel as native
    from loommux.platforms.process_tree.linux import in_kernel as process_tree
    from loommux.platforms.systemd_scope import in_kernel as systemd_scope

    guards: dict[str, Guard] = {"systemd_scope": systemd_scope, "process_tree": process_tree}
elif sys.platform == "darwin":
    from loommux.platforms.macos import in_kernel as native
    from loommux.platforms.process_tree.macos import in_kernel as process_tree

    guards: dict[str, Guard] = {"process_tree": process_tree}
elif sys.platform == "win32":
    from loommux.platforms.job_object import in_kernel as job_object
    from loommux.platforms.windows import in_kernel as native

    guards: dict[str, Guard] = {"job_object": job_object}
else:
    raise ImportError(f"loommux 还没有 {sys.platform} 的译本（loommux#029）")

# 本机的那一份是接口的实现：漏了一项，按这个平台跑的类型检查当场报出来。guards 的标注对每一种边界做同样的检查。
here: InKernel = native
