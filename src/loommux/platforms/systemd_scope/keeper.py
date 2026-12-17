"""systemd 的 scope：守护者那一侧，边界的原文。

kernel 的每一生放进 systemd 用户实例的一个新 scope：派生的进程换得掉进程组与会话，换不掉 cgroup，这一生结束时对它写
``cgroup.kill`` 就一个不剩。接口与每一项的意思在 ``platforms/keeper.py`` 的 ``Enclosure`` 与 ``Boundary``。

见 :ref:`一生一个 cgroup`、:ref:`接口照 Linux 写，平台只认操作系统`。
"""

from __future__ import annotations

import contextlib
import errno
import os
import subprocess
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

# --scope 让 systemd-run 把自己放进 scope 再 exec 成 kernel，进程号不变；--collect 让 scope 空了就被收走，不论里面的进程怎样退出。
SCOPE = ("systemd-run", "--user", "--scope", "--quiet", "--collect")

# 问一次 scope 开不开得起来最多等几秒。D-Bus 自己的调用超时是 25 秒：卡住的总线等满它才回话，再留一点给 systemd-run 起停。
_ASKING_SECONDS = 30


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


def unstarted_reason() -> str | None:
    """用同样的参数开一次 scope，接住 systemd-run 的话；开得了就是 None。

    systemd-run 的错误写在守护者的标准错误里，kernel 对象上只看得到“kernel 没回答就退出了”；用同样的参数再开一次 scope
    就能接住那句话。``serve`` 在绑端口之前也问它一次（:ref:`用哪一种边界：部署的人说，serve 核对`）。
    """

    try:
        # 上界防总线卡住时一直挂着：serve 在绑端口之前问它，托管的一方还在等那一行地址。正常时几十毫秒。
        result = subprocess.run([*SCOPE, "true"], capture_output=True, check=False, timeout=_ASKING_SECONDS)
    except FileNotFoundError:
        # 精简的容器镜像里多半连 systemd 都没装。
        return "这台机器上没有 systemd-run"
    except subprocess.TimeoutExpired:
        return f"systemd-run 等了 {_ASKING_SECONDS} 秒还没开出 scope"
    if result.returncode == 0:
        return None
    return f"systemd-run 开不了 scope：{result.stderr.decode().strip()}"


def _cgroup_of(pid: int) -> Path:
    """进程所在的 cgroup 目录（cgroup v2 只有一行 ``0::<路径>``）。"""

    return Path("/sys/fs/cgroup" + Path(f"/proc/{pid}/cgroup").read_text().split("::", 1)[1].strip())


def _fields(text: str) -> dict[str, int]:
    """``memory.stat`` 与 ``cpu.stat`` 的一行一项：``名字 数``。"""

    return {key: int(value) for key, value in (line.split() for line in text.splitlines())}
