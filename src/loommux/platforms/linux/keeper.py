"""Linux 上守护者向操作系统要的几样：原文。

kernel 的每一生放进 systemd 用户实例的一个新 scope：派生的进程换得掉进程组与会话，换不掉 cgroup，这一生结束时对它写
``cgroup.kill`` 就一个不剩。接口与每一项的意思在 ``platforms/keeper.py``。

见 :ref:`一生一个 cgroup`、:ref:`接口照 Linux 写，平台只认操作系统`。
"""

from __future__ import annotations

import contextlib
import errno
import faulthandler
import os
import signal
import subprocess
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

import psutil

# --scope 让 systemd-run 把自己放进 scope 再 exec 成 kernel，进程号不变；--collect 让 scope 空了就被收走，不论里面的进程怎样退出。
SCOPE = ("systemd-run", "--user", "--scope", "--quiet", "--collect")


@dataclass(frozen=True)
class Scope:
    """这一生的 systemd scope：一个 cgroup 目录，这一生派生的进程都在里面，没有特权出不去。"""

    directory: Path

    def reap(self) -> None:
        """里面的进程全部收到 SIGKILL。scope 空了已经被 systemd 收走（目录不在）时什么都不做。"""

        try:
            (self.directory / "cgroup.kill").write_text("1")
        except OSError as error:
            if not _collected(error):
                raise

    def usage(self) -> tuple[int, int] | None:
        """此刻的（工作集字节数, CPU 累计微秒）；scope 已经被 systemd 收走时为 None。

        工作集是 ``memory.current`` 减去 ``memory.stat`` 的 ``inactive_file``：不活跃的文件页随时可以回收，写过一个大文件不该
        显得占了那么多（docker stats 与 Kubernetes 的同一个口径）。
        """

        try:
            current = int((self.directory / "memory.current").read_text())
            memory = _fields((self.directory / "memory.stat").read_text())
            cpu = _fields((self.directory / "cpu.stat").read_text())
        except OSError as error:
            if not _collected(error):
                raise
            return None
        return max(current - memory["inactive_file"], 0), cpu["usage_usec"]


def _collected(error: OSError) -> bool:
    """读写 cgroup 的文件时出的这个错，说的是 scope 已经被 systemd 收走：打开时目录不在是 ENOENT；打开以后才被收走，读写是 ENODEV。"""

    return error.errno in (errno.ENOENT, errno.ENODEV)


def enclose(argv: Sequence[str], label: str) -> list[str]:
    """kernel 的命令行前面加上 systemd-run：它把自己放进一个新 scope，再 exec 成 kernel。

    描述让 ``systemctl --user`` 列出的 scope 认得出是哪个 kernel（``label`` 是号与守护者的进程号）；scope 的名字由 systemd 起，
    每一生一个，不会撞上。
    """

    return [*SCOPE, f"--description=loommux {label}", *argv]


def boundary_of(pid: int) -> Scope:
    """kernel 这一生的 scope。在 kernel 就绪以后读：那时 systemd-run 已经把自己搬进 scope、exec 成了 kernel。

    刚 exec 起 systemd-run 的那一刻它还在守护者的 cgroup 里；那时读到的路径若被当成这一生，回收时的 cgroup.kill 收掉的
    就是守护者和它周围的一切。所以读到的必须是一个 scope，且不是守护者自己的 cgroup。

    :raises RuntimeError: kernel 不在它自己的 scope 里。
    """

    life = _cgroup_of(pid)
    if not life.name.endswith(".scope") or life == _cgroup_of(os.getpid()):
        raise RuntimeError(f"kernel 没有进它自己的 scope：它在 {life}")
    return Scope(life)


def settled(pid: int) -> Scope | None:
    """拉起到一半的 kernel 已经进了自己的 scope 时交回它，还没进时为 None。

    拉起到一半就收时要等这一步：不能在 systemd-run 与 systemd 握手时杀它。被杀、还没被回收的 systemd-run 是僵尸，systemd 照样
    把它的进程号搬进新 scope，这个 cgroup 从没有过进程，“变空”永远不来，``--collect`` 落空，scope 一直挂着（:ref:`一生一个 cgroup`，
    loommux#004）。等它进了 scope 再写 ``cgroup.kill``，cgroup 是从有进程变空的，systemd 照常收走。
    """

    with contextlib.suppress(RuntimeError):
        return boundary_of(pid)
    return None


def gone(pid: int) -> bool:
    """这个子进程已经退出（或已经被收走）。看它退没退出而不收它（``WNOWAIT``）：这里收了，jupyter_client 之后就收不到这个进程。"""

    try:
        return os.waitid(os.P_PID, pid, os.WEXITED | os.WNOHANG | os.WNOWAIT) is not None
    except ChildProcessError:
        return True


def exit_descriptor(pid: int) -> int:
    """进程的 pidfd：进程退出时变得可读。"""

    return os.pidfd_open(pid)


def interrupt(pid: int) -> None:
    """给这一个进程发 SIGINT，不发给它的进程组（:ref:`中断只打前台`）。"""

    os.kill(pid, signal.SIGINT)


def kill(pid: int) -> None:
    """给这一个进程发 SIGKILL。"""

    os.kill(pid, signal.SIGKILL)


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
    """环境里写 fd 号，拉起时经 ``pass_fds`` 交过去：systemd-run --scope exec 成 kernel，fd 原样带过去。"""

    return str(descriptor), {"pass_fds": (descriptor,)}


def unstarted_reason() -> str | None:
    """用同样的参数再开一次 scope，接住 systemd-run 的话；开得了就是 None。

    systemd-run 的错误写在守护者的标准错误里，kernel 对象上只看得到“kernel 没回答就退出了”；用同样的参数再开一次 scope
    就能接住那句话。
    """

    result = subprocess.run([*SCOPE, "true"], capture_output=True, check=False)
    if result.returncode == 0:
        return None
    return f"systemd-run 开不了 scope：{result.stderr.decode().strip()}"


def dump_stacks_on_request() -> None:
    """``kill -USR1 <进程号>``：faulthandler 把所有线程的栈打到标准错误，进程照常跑。

    faulthandler 在 C 层的信号处理里写 fd 2：事件循环卡住、logging 的锁被占着也打得出，不要 py-spy、gdb 要的 ptrace 权限
    （loommux 0.4 的入口也这样）。
    """

    faulthandler.register(signal.SIGUSR1, all_threads=True)


def _cgroup_of(pid: int) -> Path:
    """进程所在的 cgroup 目录（cgroup v2 只有一行 ``0::<路径>``）。"""

    return Path("/sys/fs/cgroup" + Path(f"/proc/{pid}/cgroup").read_text().split("::", 1)[1].strip())


def _fields(text: str) -> dict[str, int]:
    """``memory.stat`` 与 ``cpu.stat`` 的一行一项：``名字 数``。"""

    return {key: int(value) for key, value in (line.split() for line in text.splitlines())}
