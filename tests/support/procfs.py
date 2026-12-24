"""从 /proc、cgroup 与 systemd 用户实例看测试起的进程与 scope：回收、守夜人这些测试要看的外部状态。"""

import subprocess
import sys
import time
from collections.abc import Callable, Collection, Iterator, Sequence
from pathlib import Path

import anyio


def marked(marks: Sequence[int]) -> dict[int, int]:
    """此刻还活着的、命令行是 ``sleep <记号>`` 的进程：记号到进程号。僵尸不算：它已经死了，只等父进程收尸。"""

    alive: dict[int, int] = {}
    wanted = {str(mark): mark for mark in marks}
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit():
            continue
        try:
            argv = (entry / "cmdline").read_bytes().split(b"\0")[:-1]
            state = (entry / "stat").read_text().rsplit(")", 1)[1].split()[0]
        except OSError:
            continue
        if len(argv) == 2 and argv[0] == b"sleep" and state != "Z" and (mark := wanted.get(argv[1].decode())) is not None:
            alive[mark] = int(entry.name)
    return alive


def commands() -> Iterator[tuple[int, list[str]]]:
    """此刻每个进程的进程号与命令行；读的途中退出的不算。测试按命令行认出自己起的进程（守夜人、记号）。"""

    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit():
            continue
        try:
            argv = [part.decode() for part in (entry / "cmdline").read_bytes().split(b"\0")[:-1]]
        except OSError:
            continue
        yield int(entry.name), argv


def cgroup(pid: int) -> Path:
    """进程所在的 cgroup 目录。"""

    return Path("/sys/fs/cgroup" + Path(f"/proc/{pid}/cgroup").read_text().split("::", 1)[1].strip())


def label(identity: str, daemon: int) -> str:
    """守护者给一生的 scope 写的标签：号与守护者的进程号（``keeper/life/process.py``）。号只在一个守护者里唯一，并行的测试都有 1 号。"""

    return f"{identity} · 守护者 {daemon}"


def scopes(names: Collection[str]) -> list[str]:
    """systemd 用户实例里描述是 ``loommux <名字>`` 的 scope；守护者拉起的，名字是 :func:`label`。"""

    listed = subprocess.run(
        ["systemctl", "--user", "list-units", "--type=scope", "--all", "--no-legend", "--plain"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    wanted = {f"loommux {name}" for name in names}
    return [line.split()[0] for line in listed.splitlines() if " ".join(line.split()[4:]) in wanted]


def exited_pid() -> int:
    """一个已经退出、被收过尸的进程的进程号：替“开机时守护者已经不在”的那一种情形扮演守护者。"""

    script = "import os; print(os.getpid())"
    return int(subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, check=True).stdout)


def block_until(check: Callable[[], object], *, within: float = 10) -> None:
    """同 :func:`until`，给自己起子进程、不用事件循环的同步测试：阻塞地等。"""

    deadline = time.monotonic() + within
    while not check():
        assert time.monotonic() < deadline, f"{within} 秒内没有成立"
        time.sleep(0.05)


async def until(check: Callable[[], object], *, within: float = 10) -> None:
    """等 ``check`` 成立，最多 ``within`` 秒。"""

    with anyio.fail_after(within):
        # 等的是 /proc、/sys/fs/cgroup 与 systemd 上的外部状态（进程出现或退出、scope 被收走），没有可以等的事件，只能隔一会儿看一眼。
        while not check():  # noqa: ASYNC110
            await anyio.sleep(0.05)
