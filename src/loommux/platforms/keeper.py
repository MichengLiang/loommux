"""守护者进程向操作系统要的几样：接口，与选出本机的那一份。

接口每一项的说明写 Linux 上的意思，原文在 ``platforms/linux/keeper.py``；别的平台的那一份照这个意思译。全项目问平台的只有这里与
kernel 那一侧的选择处，一个进程一处：守护者这一份可以用 psutil，kernel 那一份只牵出标准库。

见 :ref:`一个子包，一个进程问一次平台`、:ref:`接口照 Linux 写，平台只认操作系统`、:ref:`译本跟上原文：类型检查按平台各跑一遍`。
"""

from __future__ import annotations

import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Protocol


class Boundary(Protocol):
    """这一生的边界：这一生派生的全部进程都在里面。Linux 上是 systemd 的 scope，一个 cgroup。

    见 :ref:`这一生的边界`。
    """

    def reap(self) -> None:
        """里面的进程全部收到 SIGKILL。边界已经没了（scope 空了被 systemd 收走）时什么都不做。"""
        ...

    def usage(self) -> tuple[int, int] | None:
        """此刻的（工作集字节数, CPU 累计微秒），里面全部进程的合计；边界已经没了时为 None。"""
        ...


class Keeper(Protocol):
    """守护者进程向操作系统要的几样，每一项的说明写 Linux 上的意思。"""

    def enclose(self, argv: Sequence[str], label: str) -> list[str]:
        """kernel 的命令行，包成从第一条指令起就在一个新边界里运行：Linux 上前面加 ``systemd-run --user --scope``。"""
        ...

    def boundary_of(self, pid: int) -> Boundary:
        """kernel 就绪以后认出这一生的边界：Linux 上读 ``/proc/<pid>/cgroup``，必须是它自己的 scope、不是守护者的。

        :raises RuntimeError: kernel 不在它自己的边界里。
        """
        ...

    def settled(self, pid: int) -> Boundary | None:
        """拉起到一半的 kernel 的边界已经立起来时交回它，还没有时为 None；只问一次，不等。"""
        ...

    def gone(self, pid: int) -> bool:
        """这个子进程已经退出；只看不收：jupyter_client 还要收它、拿它的退出码。"""
        ...

    def exit_descriptor(self, pid: int) -> int:
        """进程退出时变得可读的描述符：Linux 上是 pidfd。调用方等它可读、用完关掉；不收进程。"""
        ...

    def interrupt(self, pid: int) -> None:
        """中断这一个进程（Linux 上发 SIGINT），不打它的进程组。"""
        ...

    def kill(self, pid: int) -> None:
        """杀掉这一个进程（Linux 上发 SIGKILL）。"""
        ...

    def cwd(self, pid: int) -> str | None:
        """进程此刻的工作目录，不要进程配合；进程已经不在时为 None。"""
        ...

    def client_at(self, client: tuple[str, int], server_port: int) -> int | None:
        """从本机的 ``client`` 这个 TCP 地址连着 ``server_port`` 的进程：有人连进来，问他是谁。要在连接开着时问；不在本机、或是别的用户的，为 None。"""
        ...

    def transport(self, directory: Path) -> dict[str, str]:
        """kernel 的通信方式，交给 jupyter_client 的 ``AsyncKernelManager``：Linux 上是 ipc，套接字建在 ``directory`` 下。"""
        ...

    def hand_over(self, descriptor: int) -> tuple[str, dict[str, object]]:
        """把一个描述符交给 kernel：（写进环境的值，交给 ``start_kernel`` 的参数）。Linux 上是 fd 号与 ``pass_fds``。"""
        ...

    def unstarted_reason(self) -> str | None:
        """kernel 没答就退出时，开边界的那个工具自己的话（Linux 上是 systemd-run 的）；它开得了边界时为 None。"""
        ...

    def dump_stacks_on_request(self) -> None:
        """装上“卡住时从外面要一份所有线程的栈”：Linux 上是 ``kill -USR1 <进程号>``，打到标准错误。"""
        ...


if sys.platform == "linux":
    from loommux.platforms.linux import keeper as native
elif sys.platform == "darwin":
    from loommux.platforms.macos import keeper as native
elif sys.platform == "win32":
    from loommux.platforms.windows import keeper as native
else:
    raise ImportError(f"loommux 还没有 {sys.platform} 的译本（loommux#029）")

# 本机的那一份是接口的实现：漏了一项，按这个平台跑的类型检查当场报出来。
here: Keeper = native
