"""macOS 上守护者向操作系统要的几样：译本。

接口与每一项的意思在 ``platforms/keeper.py``，原文在 ``platforms/linux/keeper.py``。
macOS 没有 cgroup，能用的最强的边界是进程组：jupyter_client 在 POSIX 上拉起 kernel 时已经开新会话，kernel 是它自己进程组的组长。
用新会话起任务的工具（例如 shellwork 的作业）逃得出进程组，却还挂在 kernel 名下，所以边界再加上此刻以 kernel 为根的进程树。
中断、杀、只看不收、ipc、交日志管道与要栈，与 Linux 一样，直接引用原文。

见 :ref:`macOS 的译本`、:ref:`这一生的边界`。
"""

from __future__ import annotations

import contextlib
import os
import select
import signal
from collections.abc import Sequence

import psutil

from loommux.platforms.linux.keeper import dump_stacks_on_request as dump_stacks_on_request
from loommux.platforms.linux.keeper import gone as gone
from loommux.platforms.linux.keeper import hand_over as hand_over
from loommux.platforms.linux.keeper import interrupt as interrupt
from loommux.platforms.linux.keeper import kill as kill
from loommux.platforms.linux.keeper import transport as transport

# 成员读不到时的几种情形：已经退出、成了僵尸、或不是这个用户的。
_UNREADABLE = (psutil.NoSuchProcess, psutil.AccessDenied)


class ProcessGroup:
    """这一生的边界：kernel 的进程组，加上此刻以 kernel 为根、还在的进程树。

    只认不早于 kernel 拉起的进程：进程组号就是 kernel 的进程号，kernel 不在以后这个号可能被别的进程用上，早于这一生的不会是它的后代。
    """

    def __init__(self, root: int, started: float) -> None:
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
            # 别的会话里的进程问不了进程组号（EPERM），它们本来就不在这个组里。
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
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(self._root, signal.SIGKILL)

    def usage(self) -> tuple[int, int] | None:
        """此刻成员的常驻内存合计（rss）与 CPU 累计微秒；一个成员都不剩时为 None。

        rss 走 ``proc_pidinfo``，同用户的进程在开着 SIP 的 Mac 上也读得到。uss 更贴近原文的工作集，可它要 ``task_for_pid``：开着 SIP 时
        读不到的成员会被悄悄少算，成员 exec 或退出途中 psutil 还会抛 ``RuntimeError``（platforms 一篇的“考虑过、因何不取”）。代价是每个
        成员都在用的共享库各算一遍，比原文偏多，一个进程约 9 MB（:ref:`macOS 的译本`）。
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


def boundary_of(pid: int) -> ProcessGroup:
    """kernel 这一生的进程组：kernel 必须是组长，且不是守护者自己的进程组。

    :raises RuntimeError: kernel 不是它自己进程组的组长。
    """

    group = os.getpgid(pid)
    if group != pid or group == os.getpgrp():
        raise RuntimeError(f"kernel 不是它自己进程组的组长：它在进程组 {group}")
    return ProcessGroup(pid, psutil.Process(pid).create_time())


def settled(pid: int) -> ProcessGroup | None:
    """进程组在拉起时就有了，没有要等的握手：认得出就交回，认不出（进程已经不在）为 None。"""

    with contextlib.suppress(RuntimeError, OSError, *_UNREADABLE):
        return boundary_of(pid)
    return None


def exit_descriptor(pid: int) -> int:
    """kqueue 登记这个进程的退出（``KQ_NOTE_EXIT``），交出 kqueue 的一份描述符：进程退出时它变得可读；不收进程。

    交出的是 ``os.dup`` 的那一份：kqueue 对象被回收时会关掉它自己的描述符。登记时进程已经不在，交回一个已经可读的管道读端。
    """

    queue = select.kqueue()
    try:
        flags = select.KQ_EV_ADD | select.KQ_EV_ONESHOT
        queue.control([select.kevent(pid, filter=select.KQ_FILTER_PROC, flags=flags, fflags=select.KQ_NOTE_EXIT)], 0)
    except ProcessLookupError:
        reading, writing = os.pipe()
        os.write(writing, b"\0")
        os.close(writing)
        return reading
    else:
        return os.dup(queue.fileno())
    finally:
        queue.close()


def cwd(pid: int) -> str | None:
    """psutil 读进程的工作目录；进程已经不在、或读不到时为 None。"""

    with contextlib.suppress(*_UNREADABLE):
        return psutil.Process(pid).cwd()
    return None


def client_at(client: tuple[str, int], server_port: int) -> int | None:
    """逐个进程问它的 TCP 连接：全机一次读完的那个接口在 macOS 上要 root，自己用户的进程逐个读不用。"""

    for process in psutil.process_iter():
        with contextlib.suppress(*_UNREADABLE):
            connections = process.net_connections("tcp")
            if any(found.laddr == client and found.raddr and found.raddr.port == server_port for found in connections):
                return process.pid
    return None


def unstarted_reason() -> str | None:
    """拉起不经过别的工具，没有另一个工具的话。"""

    return None
