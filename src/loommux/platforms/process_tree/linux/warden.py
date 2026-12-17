"""进程树在 Linux 上的守夜人：守护者不在了，这一生自己收掉。

kernel 开机时，``platforms/process_tree/linux/in_kernel.py`` 的 ``guard_life`` 在新会话里以 ``python -I -S`` 按路径运行这个文件，参数是守护者的
pidfd、kernel 的进程号与这一生的目录。site-packages 不在路径上，所以这里只用标准库、不导入 loommux。

守夜人自己再开 kernel 的 pidfd、读下 kernel 的启动时刻，然后核对自己的父进程仍是 kernel：孤儿过继是永久的，核对成立，这个 pidfd 就指向活着的
kernel，读下的也是它的启动时刻，不会撞上被复用的进程号（与原文先开 pidfd、再核对同一个道理）。之后等两个 pidfd 里先变得可读的那一个。

守护者先退出：删掉这一生的目录，收掉 kernel 的进程树与进程组。kernel 先退出：守夜人跟着退出，剩下的归守护者收。守夜人是 kernel 的子进程、
又在自己的会话里，kernel 一死它就过继走了，守护者的边界（进程组加以 kernel 为根的树）认不出它，留下来只会一直等到守护者退出，再去收一个
早已不在的进程组。

收的时候不拿裸进程号发信号：一个进程被收尸以后，它的号就可能发给别人。成员按快照里的进程号连同启动时刻认，开了 pidfd 再核对一次启动时刻，
经 pidfd 发；对进程组只在 kernel 还没退出、组号被它占着时发（:ref:`号是身份：被指着时不再发`）。列进程读 ``/proc``，不调 ``ps``：精简的容器
镜像里没有 procps（:ref:`进程树在 Linux 上`）。
"""

from __future__ import annotations

import contextlib
import os
import select
import signal
import sys
from typing import NamedTuple, NoReturn


class _Entry(NamedTuple):
    """快照里的一个进程：``/proc/<pid>/stat`` 的三个字段。"""

    parent: int
    group: int
    started: int


def started(pid: int) -> int:
    """进程的启动时刻：开机以来的时钟滴答，``/proc/<pid>/stat`` 的第 22 个字段。进程号会复用，进程号连同它不会。

    :raises OSError: 进程已经不在。
    """

    return _entry(pid).started


def reap(kernel: int, born: int, home: str) -> NoReturn:
    """收掉这一生：删掉它的目录，守护者的临时目录空了也删掉，再对 kernel 的进程组与进程树逐个、对进程组发 SIGKILL。

    ``born`` 是 kernel 的启动时刻（:func:`started`）。调用它的进程可以是 kernel 自己（开机时发现守护者已经不在），对进程组的那一下最后收掉它。
    """

    import shutil

    # 先删目录：kernel 自己调用时，对进程组发的 SIGKILL 也收掉调用者。
    shutil.rmtree(home, ignore_errors=True)
    # 外层是守护者的临时目录。别的一生的子目录还在时删不掉；每个守夜人都在删完自己的以后试一次，最后试的那一个删得掉。
    with contextlib.suppress(OSError):
        os.rmdir(os.path.dirname(home))
    for member in _members(kernel, born):
        with contextlib.suppress(ProcessLookupError, PermissionError):
            signal.pidfd_send_signal(member, signal.SIGKILL)
    # kernel 是调用者自己，或是调用者的父进程（进程退出时子进程当场过继走）：它还没退出，组号被它占着，对整组发打不到别人，派生到一半的也逃不掉。
    # 不然 kernel 已经退出，组里没人以后组号随时可能发给别的进程；组里剩下的，上面已经逐个收了。
    if kernel in (os.getpid(), os.getppid()):
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(kernel, signal.SIGKILL)
    os._exit(1)


def _entry(pid: int) -> _Entry:
    with open(f"/proc/{pid}/stat", "rb") as stat:
        # 第二个字段是带括号的程序名，里面可以有空格与括号：从最后一个“)”之后数，状态是第 0 个，启动时刻是第 19 个。
        fields = stat.read().rpartition(b")")[2].split()
    return _Entry(parent=int(fields[1]), group=int(fields[2]), started=int(fields[19]))


def _members(kernel: int, born: int) -> list[int]:
    """此刻这一生除 kernel 与调用者以外的成员，各一个核对过的 pidfd：kernel 的进程组，加上以 kernel 为根的进程树。

    先拍下全部进程再算：杀了一个进程，它的子进程就过继走了。kernel 不在里面：它还没退出时由对进程组的那一下收，已经退出就不用收。
    """

    processes = _snapshot()
    root = processes.get(kernel)
    if root is not None and root.started != born:
        # kernel 的进程号已经发给了别的进程。组里还有人时 Linux 不重发组号，所以这一生的进程组已经空了，树也无从认起。
        return []
    found = {pid for pid, entry in processes.items() if entry.group == kernel}
    if root is not None:
        found |= _tree(kernel, processes)
    found -= {kernel, os.getpid()}
    return [member for pid in found if (member := _opened(pid, processes[pid].started)) is not None]


def _snapshot() -> dict[int, _Entry]:
    processes: dict[int, _Entry] = {}
    for name in os.listdir("/proc"):
        if name.isdigit():
            # 进程在列目录与读文件之间退出：它已经不在，不用收。
            with contextlib.suppress(OSError):
                processes[int(name)] = _entry(int(name))
    return processes


def _tree(kernel: int, processes: dict[int, _Entry]) -> set[int]:
    """快照里以 kernel 为根的进程树，含 kernel。"""

    children: dict[int, list[int]] = {}
    for pid, entry in processes.items():
        children.setdefault(entry.parent, []).append(pid)
    tree = {kernel}
    waiting = [kernel]
    while waiting:
        for child in children.get(waiting.pop(), ()):
            if child not in tree:
                tree.add(child)
                waiting.append(child)
    return tree


def _opened(pid: int, expected: int) -> int | None:
    """这个进程的 pidfd；它已经退出，或进程号已经换了主人，为 None。

    快照与开 pidfd 之间，进程可能退出、被收尸、进程号发给了别人：开了以后再对一次启动时刻，对得上，这个 pidfd 指的就是快照里的那一个，
    之后它再退出，经它发的信号也只是落空。
    """

    try:
        member = os.pidfd_open(pid)
    except ProcessLookupError:
        return None
    with contextlib.suppress(OSError):
        if started(pid) == expected:
            return member
    os.close(member)
    return None


def _watch(keeper: int, kernel: int, home: str) -> NoReturn:
    """开 kernel 的 pidfd、读下它的启动时刻、核对，等守护者或 kernel 先退出。"""

    try:
        watched = os.pidfd_open(kernel)
        born = started(kernel)
    except OSError:
        # kernel 已经不在：这一生归守护者收。
        os._exit(0)
    if os.getppid() != kernel:
        os._exit(0)
    exited, _, _ = select.select([keeper, watched], [], [])
    # 两个一起退出时也收：守护者已经不在，没有别人来收了；kernel 不在时只剩进程组里的成员可认。
    if keeper in exited:
        reap(kernel, born, home)
    os._exit(0)


if __name__ == "__main__":
    _watch(int(sys.argv[1]), int(sys.argv[2]), sys.argv[3])
