"""Linux 上守护者向操作系统要的设施：原文。

等进程退出用 pidfd，读 ``/proc``，通信走 ipc。每一生的边界不在这里，是另一个方向（``platforms/systemd_scope``、``platforms/process_tree``）。
接口与每一项的意思在 ``platforms/keeper.py`` 的 ``Keeper``。

见 :ref:`两个方向`、:ref:`接口照 Linux 写，平台只认操作系统`。
"""

from __future__ import annotations

import faulthandler
import os
import signal
import sys
from pathlib import Path

import psutil


def gone(pid: int) -> bool:
    """这个子进程已经退出（或已经被收走）。看它退没退出而不收它（``WNOWAIT``）：这里收了，jupyter_client 之后就收不到这个进程。"""

    try:
        return os.waitid(os.P_PID, pid, os.WEXITED | os.WNOHANG | os.WNOWAIT) is not None
    except ChildProcessError:
        return True


def exit_descriptor(pid: int) -> int:
    """进程的 pidfd：进程退出时变得可读。"""

    return os.pidfd_open(pid)


def exit_code(pid: int) -> int | None:
    """``waitid`` 带 ``WNOWAIT`` 读退出的原因：只看不收，jupyter_client 停进程时照常收尸。"""

    try:
        exited = os.waitid(os.P_PID, pid, os.WEXITED | os.WNOHANG | os.WNOWAIT)
    except ChildProcessError:
        return None
    if exited is None:
        return None
    return exited.si_status if exited.si_code == os.CLD_EXITED else -exited.si_status


def interrupt(pid: int) -> None:
    """给这一个进程发 SIGINT，不发给它的进程组（:ref:`中断只打前台`）。

    :raises ValueError: ``pid`` 小于等于 1，什么都不发。
    """

    os.kill(_one_process(pid), signal.SIGINT)


def kill(pid: int) -> None:
    """给这一个进程发 SIGKILL。

    :raises ValueError: ``pid`` 小于等于 1，什么都不发。
    """

    os.kill(_one_process(pid), signal.SIGKILL)


def _one_process(pid: int) -> int:
    if pid <= 1:
        # os.kill 的号不只指一个进程：0 是守护者自己整组，-1 是能发到的所有进程，别的负数是一整组；1 是 init，守护者以 root 跑在容器里时
        # 就是容器的 1 号进程（:ref:`号是身份：被指着时不再发`）。kernel 的号不会是它们，在这里报错，一次失守收不掉别人。
        raise ValueError(f"kernel 的进程号不能是 {pid}：os.kill 对它发，0 是守护者自己整组，负数是一整组或所有人，1 是 init")
    return pid


def cwd(pid: int) -> str | None:
    """读 ``/proc/<pid>/cwd``：前台正忙、kernel 卡住也读得到。进程已经不在时为 None。"""

    try:
        return os.readlink(f"/proc/{pid}/cwd")
    except OSError:
        return None


def client_at(client: tuple[str, int], server_port: int) -> int | None:
    """扫一遍全机的 TCP 连接，找两头都对得上的那一条（一百来条连接时 4–6 毫秒，``spikes/01-sessionless-door``）；别的用户的读不到进程号。

    只认本地那一头会认错：连往不同去处的连接可以用同一个本地端口，刚关掉、还在 TIME_WAIT 的那一条没有主人，先撞上它就成了认不出。宿主起步时
    频频连代理，正是这样（2026-12-14 五个会话里有两个；压测 300 次里 73 次）。
    """

    return next(
        (found.pid for found in psutil.net_connections("tcp") if found.laddr == client and found.raddr and found.raddr.port == server_port),
        None,
    )


def transport(directory: Path) -> dict[str, str]:
    """ZMQ 的 ipc：套接字以 ip 为前缀建在文件系统上（kernel-1 … kernel-5）。Unix 套接字的路径不能超过 108 字节，所以目录要短。"""

    return {"transport": "ipc", "ip": str(directory / "kernel")}


def hand_over(descriptor: int) -> tuple[str, dict[str, object]]:
    """环境里写 fd 号，拉起时经 ``pass_fds`` 交过去：包着 kernel 的边界工具（systemd-run --scope）exec 成 kernel，fd 原样带过去。"""

    return str(descriptor), {"pass_fds": (descriptor,)}


def dump_stacks_on_request() -> None:
    """``kill -USR1 <进程号>``：faulthandler 把所有线程的栈打到标准错误，进程照常跑。

    faulthandler 在 C 层的信号处理里写 fd 2：事件循环卡住、logging 的锁被占着也打得出，不要 py-spy、gdb 要的 ptrace 权限
    （loommux 0.4 的入口也这样）。
    """

    faulthandler.register(signal.SIGUSR1, all_threads=True)


def unmet() -> str | None:
    """这台机器上 pidfd 调不调得通：等 kernel 与守护者退出靠 ``os.pidfd_open``，进程树的守夜人收这一生靠 ``signal.pidfd_send_signal``。

    缺它有两处：解释器的构建没带上（uv 装的 CPython 3.13.6，python-build-standalone 那一版编译时没带上，3.13.18 有），或者带上了、系统调用
    却不通（内核早于 5.3，或沙箱的 seccomp 拦了它，推断）。所以真开一次自己的 pidfd，再经它对自己发一次信号 0（什么都不送达）：只看名字在不在，
    后一种要到 kernel 开机、或守夜人收这一生时才撞上，拦下 ``pidfd_send_signal`` 的沙箱会让成员悄悄活下来。kernel 用守护者的解释器启动，
    这里查一次就是两边都查了。
    """

    try:
        own = os.pidfd_open(os.getpid())
    except AttributeError:
        return (
            f"解释器 {sys.executable} 没有 os.pidfd_open（它的构建没带上）；换一个带它的解释器，例如 uv python install 3.13 装最新的补丁版"
        )
    except OSError as error:
        return f"这台机器上调不通 os.pidfd_open：{error.strerror}；内核要 5.3 以上，沙箱的 seccomp 要放行 pidfd_open"
    try:
        signal.pidfd_send_signal(own, 0)
    except OSError as error:
        return f"这台机器上调不通 signal.pidfd_send_signal：{error.strerror}；沙箱的 seccomp 要放行 pidfd_send_signal"
    finally:
        os.close(own)
    return None
