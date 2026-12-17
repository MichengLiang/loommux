"""进程组加进程树：守护者那一侧，Linux 与 macOS 共用。

接口与每一项的意思在 ``platforms/keeper.py`` 的 ``Enclosure`` 与 ``Boundary``，原文在 ``platforms/systemd_scope/keeper.py``。
没有 cgroup 可用时，能用的最强的边界是进程组：jupyter_client 在 POSIX 上拉起 kernel 时已经开新会话，kernel 是它自己进程组的组长。
用新会话起任务的工具（例如 shellwork 的作业）逃得出进程组，却还挂在 kernel 名下，所以边界再加上此刻以 kernel 为根的进程树。
只用 psutil 与 ``os`` 里 POSIX 都有的几样，两个操作系统上是同一份。

见 :ref:`进程树在 Linux 上`、:ref:`macOS 的译本`、:ref:`这一生的边界`。
"""

from __future__ import annotations

import contextlib
import os
import signal
from collections.abc import Sequence

import psutil

# 成员读不到时的几种情形：已经退出、成了僵尸、或不是这个用户的。
_UNREADABLE = (psutil.NoSuchProcess, psutil.AccessDenied)


class ProcessTree:
    """这一生的边界：kernel 的进程组，加上此刻以 kernel 为根、还在的进程树。

    只认不早于 kernel 拉起的进程：进程组号就是 kernel 的进程号，守护者收了 kernel 的尸以后这个号可能被别的进程用上（这一生里它的僵尸占着），
    早于这一生的不会是它的后代。
    """

    def __init__(self, root: int, started: float) -> None:
        if root <= 1:
            # 收这一生最后对进程组发一次：killpg(0) 是守护者自己的进程组，killpg(1) 在 C 库里成了 kill(-1)，发给能发到的每一个进程
            # （:ref:`号是身份：被指着时不再发`）。kernel 的号不会是它们；在这里报错，失守的测试或以后的改动就收不掉整个会话。
            raise ValueError(f"进程树的根不能是 {root}：对它的进程组发信号，0 是自己整组，1 是所有人")
        self._root = root
        self._started = started
        # 每个成员（进程号与创建时刻）上次读到的 CPU 秒数，与已经退出的成员留下的合计：cgroup 的 usage_usec 连退出的进程也算，
        # 这里照样记住它们，累计才是单调的，看板两轮之差不会是负数。
        self._seen: dict[tuple[int, float], float] = {}
        self._left = 0.0

    def _members(self) -> list[psutil.Process]:
        found: dict[int, psutil.Process] = {}
        with contextlib.suppress(*_UNREADABLE):
            root = psutil.Process(self._root)
            # 进程号已经换了主人：kernel 不在了，它的树也就认不出了。
            if root.create_time() == self._started:
                found[root.pid] = root
                for child in root.children(recursive=True):
                    found[child.pid] = child
        for process in psutil.process_iter():
            if process.pid in found:
                continue
            # 问不了进程组号的进程（macOS 上别的会话里的，EPERM）本来就不在这个组里。
            with contextlib.suppress(OSError, *_UNREADABLE):
                if os.getpgid(process.pid) == self._root and process.create_time() >= self._started:
                    found[process.pid] = process
        found.pop(os.getpid(), None)
        return list(found.values())

    def reap(self) -> None:
        """先认出全部成员，逐个 SIGKILL，再对进程组发一次；已经不在的不管。"""

        for process in self._members():
            # psutil 发信号之前核对进程号没有换主人。
            with contextlib.suppress(*_UNREADABLE):
                process.kill()
        # kernel 自己退出时守护者不收尸，僵尸占着组号到这一生结束（:ref:`号是身份：被指着时不再发`）：这一下打不到别人的进程组。
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(self._root, signal.SIGKILL)

    def usage(self) -> tuple[int, int] | None:
        """此刻成员的常驻内存合计（rss）与 CPU 累计微秒；一个成员都不剩时为 None。

        macOS 上 rss 走 ``proc_pidinfo``，同用户的进程在开着 SIP 的 Mac 上也读得到。uss 更贴近原文的工作集，可它要 ``task_for_pid``：开着 SIP 时
        读不到的成员会被悄悄少算，成员 exec 或退出途中 psutil 还会抛 ``RuntimeError``（:ref:`平台：两个方向，各有原文与译本::考虑过、因何不取`）。Linux 上 rss 读
        ``/proc/<pid>/statm``，不读 ``smaps``：看板每两秒读一轮，逐个读它太贵。代价是每个成员都在用的共享库各算一遍，比原文偏多：macOS 的 CI 上
        一个进程约多 9 MB，Linux 上没有量过（:ref:`macOS 的译本`、:ref:`进程树在 Linux 上`）。
        """

        resident = 0
        current: dict[tuple[int, float], float] = {}
        for process in self._members():
            with contextlib.suppress(*_UNREADABLE), process.oneshot():
                key = (process.pid, process.create_time())
                times = process.cpu_times()
                resident += process.memory_info().rss
                current[key] = times.user + times.system
        self._left += sum(seconds for key, seconds in self._seen.items() if key not in current)
        self._seen = current
        if not current:
            return None
        return resident, round((self._left + sum(current.values())) * 1e6)


def enclose(argv: Sequence[str], label: str) -> list[str]:
    """argv 原样：jupyter_client 拉起时已经开新会话，kernel 从第一条指令起就是它自己进程组的组长。"""

    return list(argv)


def boundary_of(pid: int) -> ProcessTree:
    """kernel 这一生的进程组：kernel 必须是组长，且不是守护者自己的进程组。

    :raises RuntimeError: kernel 不是它自己进程组的组长。
    """

    group = os.getpgid(pid)
    if group != pid or group == os.getpgrp():
        raise RuntimeError(f"kernel 不是它自己进程组的组长：它在进程组 {group}")
    return ProcessTree(pid, psutil.Process(pid).create_time())


def settled(pid: int) -> ProcessTree | None:
    """进程组在拉起时就有了，没有要等的握手：认得出就交回，认不出（进程已经不在）为 None。"""

    with contextlib.suppress(RuntimeError, OSError, *_UNREADABLE):
        return boundary_of(pid)
    return None


def unstarted_reason() -> str | None:
    """拉起不经过别的工具，没有另一个工具的话。"""

    return None
