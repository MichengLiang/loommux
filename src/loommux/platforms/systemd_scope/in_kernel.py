"""systemd 的 scope：kernel 那一侧，起这一生的守夜人。接口与意思在 ``platforms/in_kernel.py`` 的 ``Guard``。

只用标准库：kernel 有开机预算。守夜人的脚本在旁边的 ``warden.py``；核对守护者与拉起守夜人是 Linux 的设施（``platforms/linux/in_kernel.py``）。

见 :ref:`守夜人与唤醒：职责留在 kernel 里，做法交给平台`、:ref:`守护者不在了，这一生自己收掉`。
"""

from __future__ import annotations

from loommux.platforms.linux.in_kernel import start_warden, watch_keeper
from loommux.platforms.systemd_scope import warden


def guard_life(parent: int, home: str) -> str | None:
    """核对这一生在它自己的 scope 里、守护者还在，在 scope 里拉起守夜人（``warden.py``），把守护者的 pidfd 交给它。

    systemd-run --scope exec 成 kernel，守护者就是 kernel 的父进程，``parent`` 就是它的进程号。
    """

    life = _cgroup("self")
    # 与守护者读这一生时同一条规则（:func:`loommux.platforms.systemd_scope.keeper.boundary_of`）。kernel 读 /proc/self 时 systemd-run 早已
    # exec 成它，读到的就是这一生的 scope；仍再守一层：写错一个 cgroup，收掉的可能是终端、编辑器与它们周围的一切。守护者已经不在时读不到
    # 它的 cgroup，只剩“是一个 scope”这一条。
    try:
        keeper: str | None = _cgroup(str(parent))
    except OSError:
        keeper = None
    if not life.endswith(".scope") or life == keeper:
        return "not_own_scope"
    if (watched := watch_keeper(parent)) is None:
        warden.reap(life, home)
    start_warden(warden.__file__, watched, life, home)
    return None


def _cgroup(pid: str) -> str:
    """进程所在的 cgroup 目录（cgroup v2 只有一行 ``0::<路径>``）。"""

    with open(f"/proc/{pid}/cgroup") as entry:
        return "/sys/fs/cgroup" + entry.read().split("::", 1)[1].strip()
