"""进程树在 macOS 上的守夜人：守护者不在了，这一生自己收掉。

kernel 开机时，``platforms/process_tree/macos/in_kernel.py`` 的 ``guard_life`` 在新会话里以 ``python -I -S`` 按路径运行这个文件，参数是守护者的
进程号、kernel 的进程号与这一生的目录。site-packages 不在路径上，所以这里只用标准库、不导入 loommux。

kqueue 不随 fork 传下来，守夜人自己登记守护者与 kernel 的退出（``KQ_NOTE_EXIT``），登记以后再核对：自己的父进程仍是 kernel、kernel 的
父进程仍是守护者。孤儿过继是永久的，两条都成立，登记的就是活着的那两个进程，不会撞上被复用的进程号（与 Linux 先开 pidfd、再核对父进程
同一个道理）。

守护者先退出：删掉这一生的目录，收掉 kernel 的进程树与进程组。kernel 先退出：守夜人跟着退出，剩下的归守护者收。守夜人是 kernel 的
子进程、又在自己的会话里，kernel 一死它就过继给了 launchd，守护者的边界（进程组加以 kernel 为根的树）认不出它，留下来只会一直等到守护者
退出，再按一个可能已被复用的进程号去收（:ref:`macOS 的译本`）。
"""

from __future__ import annotations

import contextlib
import os
import select
import signal
import subprocess
import sys
from typing import NoReturn


def reap(kernel: int, home: str) -> NoReturn:
    """收掉这一生：删掉它的目录，守护者的临时目录里没有别的一生了也删掉，再对 kernel 的进程树逐个、对它的进程组发 SIGKILL。

    调用它的进程可以是 kernel 自己（开机时发现守护者已经不在），对进程组的那一下最后收掉它。

    :raises ValueError: ``kernel`` 小于等于 1；进门就拒收，什么都不删、不发。
    """

    if kernel <= 1:
        # killpg(0) 是调用者自己的进程组，killpg(1) 是 kill(-1)：发给能发到的每一个进程（:ref:`号是身份：被指着时不再发`）。
        raise ValueError(f"kernel 的号不能是 {kernel}：对它的进程组发信号，0 是自己整组，1 是所有人")
    import shutil

    # 先删目录：kernel 自己调用时，对进程组发的 SIGKILL 也收掉调用者。
    shutil.rmtree(home, ignore_errors=True)
    # 外层是守护者的临时目录：别的一生都走了，只剩守护者给 kernel 留的代码（keeper/life/code.py 的 PLACE）时，连它一起删。守护者已经不在，不会再有
    # 新的一生；每个守夜人都在删完自己的以后看一次，最后看的那一个删得掉。
    keeper = os.path.dirname(home)
    with contextlib.suppress(OSError):
        if set(os.listdir(keeper)) <= {"code"}:
            shutil.rmtree(keeper, ignore_errors=True)
    me = os.getpid()
    for pid in _tree(kernel) - {me}:
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.kill(pid, signal.SIGKILL)
    # kernel 已经不在、组里还有进程时，组号不会发给别的进程；组里已经没人，这个号就可能是别人的了。macOS 没有 pidfd，这一处不承诺
    # （:ref:`号是身份：被指着时不再发`）。
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(kernel, signal.SIGKILL)
    os._exit(1)


def _tree(kernel: int) -> set[int]:
    """以 kernel 为根、此刻的进程树（含 kernel）；kernel 已经不在时为空。

    只在 kernel 是调用者自己、或是调用者的父进程时认：那时它还活着，进程号没有换主人。先拍下全部进程再算，杀了 kernel，它的子进程就
    过继走了。
    """

    if kernel not in (os.getpid(), os.getppid()):
        return set()
    listed = subprocess.run(["ps", "-A", "-o", "pid=,ppid="], capture_output=True, text=True, check=False).stdout
    children: dict[int, list[int]] = {}
    for line in listed.splitlines():
        pid, ppid = (int(field) for field in line.split())
        children.setdefault(ppid, []).append(pid)
    found = {kernel}
    waiting = [kernel]
    while waiting:
        for child in children.get(waiting.pop(), ()):
            if child not in found:
                found.add(child)
                waiting.append(child)
    return found


def _watching(queue: select.kqueue, pid: int) -> bool:
    """登记这个进程的退出；登记时它已经不在为 False。"""

    change = select.kevent(pid, filter=select.KQ_FILTER_PROC, flags=select.KQ_EV_ADD, fflags=select.KQ_NOTE_EXIT)
    try:
        queue.control([change], 0)
    except ProcessLookupError:
        return False
    return True


def _parent_of(pid: int) -> int | None:
    """``ps`` 问一个进程的父进程号；它已经不在为 None。"""

    listed = subprocess.run(["ps", "-o", "ppid=", "-p", str(pid)], capture_output=True, text=True, check=False).stdout.strip()
    return int(listed) if listed else None


def _watch(keeper: int, kernel: int, home: str) -> NoReturn:
    """登记、核对，等守护者或 kernel 先退出。"""

    queue = select.kqueue()
    if not (_watching(queue, kernel) and os.getppid() == kernel):
        # kernel 已经不在：这一生归守护者收。
        os._exit(0)
    if not (_watching(queue, keeper) and _parent_of(kernel) == keeper):
        reap(kernel, home)
    while True:
        exited = {event.ident for event in queue.control(None, 2)}
        # 两个一起退出时也收：守护者已经不在，没有别人来收了；kernel 不在时只剩进程组可认。
        if keeper in exited:
            reap(kernel, home)
        if kernel in exited:
            os._exit(0)


if __name__ == "__main__":
    _watch(int(sys.argv[1]), int(sys.argv[2]), sys.argv[3])
