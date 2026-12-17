"""进程树在 Linux 上的守夜人：守护者不在了，这一生自己收掉。

kernel 开机时，``platforms/process_tree/linux/in_kernel.py`` 的 ``guard_life`` 在新会话里以 ``python -I -S`` 按路径运行这个文件，参数是守护者的
pidfd、kernel 的进程号与这一生的目录。site-packages 不在路径上，所以这里只用标准库、不导入 loommux。

守夜人自己再开 kernel 的 pidfd，然后核对自己的父进程仍是 kernel：孤儿过继是永久的，核对成立，这个 pidfd 就指向活着的 kernel，不会撞上被复用的
进程号（与原文先开 pidfd、再核对同一个道理）。之后等两个 pidfd 里先变得可读的那一个。

守护者先退出：删掉这一生的目录，收掉 kernel 的进程树与进程组。kernel 先退出：守夜人跟着退出，剩下的归守护者收。守夜人是 kernel 的子进程、
又在自己的会话里，kernel 一死它就过继走了，守护者的边界（进程组加以 kernel 为根的树）认不出它，留下来只会一直等到守护者退出，再按一个
可能已被复用的进程号去收。列进程读 ``/proc``，不调 ``ps``：精简的容器镜像里没有 procps（:ref:`进程树在 Linux 上`）。
"""

from __future__ import annotations

import contextlib
import os
import select
import signal
import sys
from typing import NoReturn


def reap(kernel: int, home: str) -> NoReturn:
    """收掉这一生：删掉它的目录，守护者的临时目录空了也删掉，再对 kernel 的进程树逐个、对它的进程组发 SIGKILL。

    调用它的进程可以是 kernel 自己（开机时发现守护者已经不在），对进程组的那一下最后收掉它。
    """

    import shutil

    # 先删目录：kernel 自己调用时，对进程组发的 SIGKILL 也收掉调用者。
    shutil.rmtree(home, ignore_errors=True)
    # 外层是守护者的临时目录。别的一生的子目录还在时删不掉；每个守夜人都在删完自己的以后试一次，最后试的那一个删得掉。
    with contextlib.suppress(OSError):
        os.rmdir(os.path.dirname(home))
    me = os.getpid()
    for pid in _tree(kernel) - {me}:
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.kill(pid, signal.SIGKILL)
    # kernel 已经不在时，组里还有进程，组号就不会被别的进程用上。
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(kernel, signal.SIGKILL)
    os._exit(1)


def _tree(kernel: int) -> set[int]:
    """以 kernel 为根、此刻的进程树（含 kernel）；kernel 已经不在时为空。

    只在 kernel 是调用者自己、或是调用者的父进程时认：那时它还活着，进程号没有换主人。先读下全部进程的父进程号再算，杀了 kernel，它的子进程就
    过继走了。
    """

    if kernel not in (os.getpid(), os.getppid()):
        return set()
    children: dict[int, list[int]] = {}
    for entry in os.listdir("/proc"):
        if not entry.isdigit():
            continue
        # 进程在列目录与读文件之间退出：它已经不在，不用收。
        with contextlib.suppress(OSError):
            with open(f"/proc/{entry}/stat", "rb") as stat:
                # 第二个字段是带括号的程序名，里面可以有空格与括号：父进程号是最后一个“)”之后的第二个字段（状态之后）。
                parent = int(stat.read().rpartition(b")")[2].split()[1])
            children.setdefault(parent, []).append(int(entry))
    found = {kernel}
    waiting = [kernel]
    while waiting:
        for child in children.get(waiting.pop(), ()):
            if child not in found:
                found.add(child)
                waiting.append(child)
    return found


def _watch(keeper: int, kernel: int, home: str) -> NoReturn:
    """开 kernel 的 pidfd、核对，等守护者或 kernel 先退出。"""

    try:
        watched = os.pidfd_open(kernel)
    except ProcessLookupError:
        # kernel 已经不在：这一生归守护者收。
        os._exit(0)
    if os.getppid() != kernel:
        os._exit(0)
    exited, _, _ = select.select([keeper, watched], [], [])
    # 两个一起退出时也收：守护者已经不在，没有别人来收了；kernel 不在时只剩进程组可认。
    if keeper in exited:
        reap(kernel, home)
    os._exit(0)


if __name__ == "__main__":
    _watch(int(sys.argv[1]), int(sys.argv[2]), sys.argv[3])
