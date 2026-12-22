"""macOS 的测试按记号认进程、有界地等：测试起的“kernel”派生以秒数为记号的进程，收没收掉看它们还在不在。"""

import subprocess
import sys
import time
from collections.abc import Callable, Sequence
from contextlib import suppress
from pathlib import Path

import psutil

# 逃出进程组的那一个：在新会话里再派生一个 sleep。命令行最后一个参数是记号，测试收尾时认得出它。
ESCAPE = "import subprocess, sys, time; subprocess.Popen(['sleep', sys.argv[1]], start_new_session=True); time.sleep(120)"

# 测试起的“kernel”派生的几个带记号的进程（argv 里从 ``first`` 起的三个记号）：一个留在进程组里，一个用新会话逃出进程组，一个是逃出去
# 的进程再派生的。一共四个进程带记号：逃出去的那个 Python 自己也带着。
SPAWN = f"""
quiet = dict(stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
subprocess.Popen(['sleep', sys.argv[first]], **quiet)
subprocess.Popen(['sleep', sys.argv[first + 1]], start_new_session=True, **quiet)
subprocess.Popen([sys.executable, '-c', {ESCAPE!r}, sys.argv[first + 2]], start_new_session=True, **quiet)
"""
SPAWNED = 4


def marked(marks: Sequence[str]) -> list[psutil.Process]:
    """此刻还活着的带记号的进程：``sleep <记号>`` 与逃出去的那个 Python。僵尸不算：它已经死了，只等父进程收尸。"""

    found: list[psutil.Process] = []
    for process in psutil.process_iter(["cmdline", "status"]):
        cmdline = process.info["cmdline"] or []
        if process.info["status"] == psutil.STATUS_ZOMBIE or not cmdline or cmdline[-1] not in marks:
            continue
        if cmdline[0] == "sleep" or cmdline[-2:-1] == [ESCAPE]:
            found.append(process)
    return found


def until(condition: Callable[[], bool], seconds: float = 15) -> None:
    """有界地等 ``condition`` 成立。"""

    deadline = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < deadline, "到时限也没有成立"
        time.sleep(0.05)


def leave_nothing(
    marks: Sequence[str], *processes: subprocess.Popen[str] | subprocess.Popen[bytes], extra: Sequence[psutil.Process] = ()
) -> None:
    """测试失败时不把进程留在机器上。"""

    for process in [*marked(marks), *extra]:
        with suppress(psutil.NoSuchProcess):
            process.kill()
    for process in processes:
        process.kill()
        process.wait()


def exited_pid() -> int:
    """一个已经退出、被收过尸的进程的进程号。"""

    script = "import os; print(os.getpid())"
    return int(subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, check=True).stdout)


def home_in(tmp_path: Path) -> Path:
    """这一生的目录，放在一个替身的守护者临时目录里；旁边是守护者给 kernel 留的代码，守护者不在以后要连它一起没有。"""

    home = tmp_path / "daemon" / "life"
    home.mkdir(parents=True)
    kept = tmp_path / "daemon" / "code" / "1"
    kept.mkdir(parents=True)
    (kept / "kept.py").touch()
    return home
