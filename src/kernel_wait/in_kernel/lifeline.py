"""kernel 里：守护者不在了，这一生自己收掉。

作为 IPython 扩展加载（``--ext kernel_wait.in_kernel.lifeline``）；当脚本运行时就是守夜人。

守护者在重启、回收与自己退出时收掉每一生；它被 SIGKILL，或托管它的宿主不经收束就退出时，来不及做。这时由这一生
自己收：扩展在 kernel 开机时核对守护者还在，在这一生的 scope 里拉起一个守夜人进程，把守护者的 pidfd 交给它；守护者
一退出，守夜人删掉这一生的目录，对这一生的 cgroup 写 ``cgroup.kill``（:ref:`守护者不在了，这一生自己收掉`）。

守夜人以 ``python -I -S`` 运行这个文件：site-packages 不在路径上，所以模块顶层只用标准库，ipykernel 在扩展里才导入；
也只导入它等待时要用的几样，守夜人每一生一个，算在看板那一行的内存里。
"""

from __future__ import annotations

import contextlib
import os
import select
import sys
from typing import TYPE_CHECKING, NoReturn

if TYPE_CHECKING:
    from IPython.core.interactiveshell import InteractiveShell


# 一个 kernel 进程只有一个 shell：要随进程活着的东西放在这里，不挂到 shell 上它没有的属性里。
_KEPT: list[object] = []


def load_ipython_extension(shell: InteractiveShell) -> None:
    # 扩展在 ipykernel 的 initialize() 里加载：父进程轮询已经建好，要到 start() 才启动，所以这里关得掉它。
    import subprocess
    from pathlib import Path

    from ipykernel.kernelapp import IPKernelApp

    app = IPKernelApp.instance()
    # jupyter_client 交的 JPY_PARENT_PID：守护者。systemd-run --scope exec 成 kernel，守护者就是 kernel 的父进程。
    daemon = int(app.parent_handle)
    # 守夜人跑这个文件时 site-packages 不在路径上，所以 kernel-wait 的模块在扩展里才导入。
    import logging

    from kernel_wait.contract import logs

    log = logging.getLogger(__name__)
    if not daemon:
        logs.event(log, "lifeline.absent", why="no_daemon")
        return
    life = _cgroup("self")
    # 与守护者读这一生时同一条规则（keeper/process.py 的 _own_scope）。kernel 读 /proc/self 时 systemd-run 早已 exec 成它，读到的
    # 就是这一生的 scope；仍再守一层：写错一个 cgroup，收掉的可能是终端、编辑器与它们周围的一切。守护者已经不在时读不到
    # 它的 cgroup，只剩“是一个 scope”这一条。
    try:
        keeper: str | None = _cgroup(str(daemon))
    except OSError:
        keeper = None
    if not life.endswith(".scope") or life == keeper:
        logs.event(log, "lifeline.absent", why="not_own_scope")
        return
    # 连接文件所在的目录就是这一生的目录：套接字、连接文件与历史库都在里面（keeper/process.py 的 KernelProcess）。
    home = str(Path(app.connection_file).parent)
    try:
        watched = os.pidfd_open(daemon)
    except ProcessLookupError:
        _reap(life, home)
    # 孤儿过继是永久的：此刻父进程还是守护者，先打开的 pidfd 就指向活着的它，不会撞上被复用的进程号。不是，守护者在
    # kernel 启动期间已经不在。
    if os.getppid() != daemon:
        _reap(life, home)
    try:
        # 守夜人不能是 kernel 里的线程：kernel 自己先死时，线程随它没了，它派生的进程还在这一生里没人收。新会话：中断与
        # 对进程组发的信号都打不到它；pidfd 经 pass_fds 交过去，subprocess 默认关掉其余的描述符。
        warden = subprocess.Popen(
            [sys.executable, "-I", "-S", __file__, str(watched), life, home],
            pass_fds=(watched,),
            start_new_session=True,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    finally:
        os.close(watched)
    # Popen 随这个进程活着：它被回收时，Python 会把还在跑的子进程当作忘了等的报 ResourceWarning。
    _KEPT.append(warden)
    # 守夜人起来了才关：ipykernel 的父进程轮询有启动竞态（https://github.com/ipython/ipykernel/issues/1605），察觉了也只让
    # kernel 自己退出。同一件事只有一个管的人；上面任何一步没成，它照旧。
    app.poller = None


def _cgroup(pid: str) -> str:
    """进程所在的 cgroup 目录（cgroup v2 只有一行 ``0::<路径>``）。"""

    with open(f"/proc/{pid}/cgroup") as entry:
        return "/sys/fs/cgroup" + entry.read().split("::", 1)[1].strip()


def _reap(life: str, home: str) -> NoReturn:
    """收掉这一生：删掉它的目录，守护者的临时目录空了也删掉，再写 ``cgroup.kill``。调用它的进程也在这一生里。"""

    import shutil

    # 先删目录：写下 cgroup.kill，自己也随之收到 SIGKILL。
    shutil.rmtree(home, ignore_errors=True)
    # 外层是守护者的临时目录。别的一生的子目录还在时删不掉；每个守夜人都在删完自己的以后试一次，最后试的那一个删得掉。
    with contextlib.suppress(OSError):
        os.rmdir(os.path.dirname(home))
    with open(os.path.join(life, "cgroup.kill"), "w") as kill:
        kill.write("1")
    os._exit(1)


def _watch(watched: int, life: str, home: str) -> NoReturn:
    """守夜人：等守护者退出（pidfd 变得可读），然后收掉这一生。"""

    select.select([watched], [], [])
    _reap(life, home)


if __name__ == "__main__":
    _watch(int(sys.argv[1]), sys.argv[2], sys.argv[3])
