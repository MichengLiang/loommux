"""守护者进程向操作系统要的几样：两个方向的接口，与选出本机的那几份。

差异沿两个方向变（:ref:`两个方向`）：操作系统的设施（``Keeper``）随操作系统，选一份 ``native``；每一生的边界（``Enclosure`` 与它交出的
``Boundary``）在同一个操作系统里也会换，这里列出本机容得下的几种（``enclosures``），用哪一种由部署的人说，守护者按名字取（``enclosure``）。
接口每一项的说明写原文的意思，原文在 ``platforms/linux/keeper.py`` 与 ``platforms/systemd_scope/keeper.py``；别处那一份照这个意思译。
全项目问平台的只有这里与 kernel 那一侧的选择处，一个进程一处：守护者这一份可以用 psutil，kernel 那一份只牵出标准库。

见 :ref:`一个子包，一个进程问一次平台`、:ref:`接口照 Linux 写，平台只认操作系统`、:ref:`译本跟上原文：类型检查按平台各跑一遍`。
"""

from __future__ import annotations

import sys
from collections.abc import Collection, Sequence
from pathlib import Path
from typing import Protocol


class Boundary(Protocol):
    """这一生的边界：这一生派生的进程都在里面，自己请 systemd 搬走的除外。原文是 systemd 的 scope，一个 cgroup。

    收掉以前先道别（:ref:`收掉以前先道别`）：``muster``、``ask``、``remaining`` 是道别用的，道别成不成都 ``reap``。每一样都可能要扫遍全机的
    进程，调用方放进线程。

    见 :ref:`这一生的边界`。
    """

    def muster(self) -> None:
        """点一次名，可以隔一会儿再点，认出的累加：靠父子关系认成员的，kernel 走了就认不出它的后代。scope 不靠它，什么都不做。"""
        ...

    def ask(self, spared: Collection[int]) -> None:
        """里面还在的每个进程都收到 SIGTERM，``spared`` 里的进程号除外；不等它们走。

        有一个发不动（以 root 跑着的），不碍着别的。边界已经没了时什么都不做。
        """
        ...

    def remaining(self, spared: Collection[int]) -> int:
        """除 ``spared`` 以外，里面还有几个活着的进程，退出了、等着收尸的不算；边界已经没了时为 0。"""
        ...

    def reap(self) -> None:
        """里面的进程全部收到 SIGKILL。边界已经没了（scope 空了被 systemd 收走）时什么都不做。"""
        ...

    def usage(self) -> tuple[int, int] | None:
        """此刻的（工作集字节数, CPU 累计微秒），里面全部进程的合计；边界已经没了时为 None。"""
        ...


class Keeper(Protocol):
    """守护者进程向操作系统要的设施，每一项的说明写 Linux 上的意思。"""

    def gone(self, pid: int) -> bool:
        """这个子进程已经退出；只看不收：jupyter_client 还要收它、拿它的退出码。"""
        ...

    def exit_descriptor(self, pid: int) -> int:
        """进程退出时变得可读的描述符：Linux 上是 pidfd。调用方等它可读、用完关掉；不收进程。"""
        ...

    def exit_code(self, pid: int) -> int | None:
        """已经退出的子进程的退出码，照 ``Popen.returncode`` 写（被信号杀死是负的信号号）；还没退出时为 None。

        只看不收：它的僵尸占着这个进程号，直到这一生结束时 jupyter_client 停进程收尸（:ref:`这一生的边界`）。Linux 上是 ``waitid`` 带 ``WNOWAIT``。
        """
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

    def dump_stacks_on_request(self) -> None:
        """装上“卡住时从外面要一份所有线程的栈”：Linux 上是 ``kill -USR1 <进程号>``，打到标准错误。"""
        ...

    def unmet(self) -> str | None:
        """原文要而这台机器上没有的：说出缺什么、换哪个；都有时为 None。Linux 上是调得通的 ``os.pidfd_open``。

        它是下限，不是差异：缺了的东西升级或放开就有，不开译本、不写替身（:ref:`用哪一种边界：部署的人说，serve 核对`）。
        """
        ...


class Enclosure(Protocol):
    """一种边界在守护者那一侧要做的：把 kernel 围进去、认出、开不起来时说出原话。每一项的说明写 systemd 的 scope 的意思。

    见 :ref:`两个方向`、:ref:`用哪一种边界：部署的人说，serve 核对`。
    """

    def enclose(self, argv: Sequence[str], label: str) -> list[str]:
        """kernel 的命令行，包成从第一条指令起就在一个新边界里运行：scope 是前面加 ``systemd-run --user --scope``。"""
        ...

    def boundary_of(self, pid: int) -> Boundary:
        """kernel 就绪以后认出这一生的边界：scope 是读 ``/proc/<pid>/cgroup``，必须是它自己的 scope、不是守护者的。

        :raises RuntimeError: kernel 不在它自己的边界里。
        """
        ...

    def settled(self, pid: int) -> Boundary | None:
        """拉起到一半的 kernel 的边界已经立起来时交回它，还没有时为 None；只问一次，不等。"""
        ...

    def unstarted_reason(self) -> str | None:
        """这种边界在这台机器上开不起来时，开它的那个工具自己的话（scope 是 systemd-run 的）；开得起来，或不经别的工具开时为 None。"""
        ...


if sys.platform == "linux":
    from loommux.platforms.linux import keeper as native
    from loommux.platforms.process_tree import keeper as process_tree
    from loommux.platforms.systemd_scope import keeper as systemd_scope

    enclosures: dict[str, Enclosure] = {"systemd_scope": systemd_scope, "process_tree": process_tree}
elif sys.platform == "darwin":
    from loommux.platforms.macos import keeper as native
    from loommux.platforms.process_tree import keeper as process_tree

    enclosures: dict[str, Enclosure] = {"process_tree": process_tree}
elif sys.platform == "win32":
    from loommux.platforms.job_object import keeper as job_object
    from loommux.platforms.windows import keeper as native

    enclosures: dict[str, Enclosure] = {"job_object": job_object}
else:
    raise ImportError(f"loommux 还没有 {sys.platform} 的译本（loommux#029）")

# 本机的那一份是接口的实现：漏了一项，按这个平台跑的类型检查当场报出来。enclosures 的标注对每一种边界做同样的检查。
here: Keeper = native


def enclosure(name: str | None) -> tuple[str, Enclosure]:
    """部署的人选的那一种边界，连同它的名字；None 取这个操作系统的第一种（原文）。

    :raises ValueError: 这个操作系统上没有这一种；消息列出有的几种。
    """

    if name is None:
        return next(iter(enclosures.items()))
    if name not in enclosures:
        raise ValueError(f"这台机器上没有 {name!r} 这一种边界；有的是 {'、'.join(enclosures)}")
    return name, enclosures[name]
