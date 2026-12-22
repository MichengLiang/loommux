"""macOS 上 kernel 一侧的译本与守夜人：在 macOS 上真跑。

``platforms/macos/in_kernel.py``、``platforms/process_tree/macos/in_kernel.py`` 与 ``platforms/process_tree/macos/warden.py``。配置在旁边的 ``pytest.ini``（只在 macOS 上点名跑）。见 :ref:`macOS 的译本`。

守护者由一个替身进程扮演：它在新会话里拉起“kernel”（jupyter_client 在 POSIX 上就这样拉起），kernel 调 ``guard_life``、报出自己的进程号
与结果，再派生带记号的进程（``processes.SPAWN``）。
"""

import json
import os
import signal
import subprocess
import sys
from pathlib import Path

import psutil
import pytest
from processes import SPAWN, SPAWNED, exited_pid, home_in, leave_nothing, marked, until

# argv：守护者的进程号、这一生的目录、三个记号。
_KERNEL = f"""
import json, os, subprocess, sys, time
from loommux.platforms.process_tree.macos.in_kernel import guard_life
print(json.dumps([os.getpid(), guard_life(int(sys.argv[1]), sys.argv[2])]), flush=True)
first = 3
{SPAWN}
time.sleep(120)
"""

# 替身守护者：在新会话里拉起 kernel，然后一直活着。kernel 的标准输出就是它的，测试从这里读 kernel 的报告。
_KEEPER = """
import os, subprocess, sys, time
subprocess.Popen([sys.executable, '-c', sys.argv[1], str(os.getpid()), *sys.argv[2:]], start_new_session=True)
time.sleep(120)
"""


def test_the_launched_environment_is_the_one_given_at_exec_not_the_one_rewritten_later() -> None:
    code = (
        "import json, os\n"
        "from loommux.platforms.macos.in_kernel import launched_environment\n"
        "os.environ['LOOMMUX_LATER'] = '1'\n"
        "del os.environ['LOOMMUX_GIVEN']\n"
        "print(json.dumps(launched_environment()))\n"
    )
    given = {"LOOMMUX_GIVEN": "π=x", "LOOMMUX_EMPTY": ""}
    # 参数里有空串：环境要按 argc 数过参数才找得到；环境之后的 apple 串（executable_path=…）不算环境。
    done = subprocess.run([sys.executable, "-c", code, "", "tail"], env=given, capture_output=True, text=True, check=True, timeout=30)
    launched = json.loads(done.stdout)
    assert {name: launched.get(name) for name in given} == given
    # 多出来的只能是 venv 的启动器加的：macOS 上 venv 的 bin/python 是启动器，带着这两个变量 exec 真解释器，它们本来就在真解释器
    # exec 时的环境里（CPython 开机时再从 os.environ 去掉 __PYVENV_LAUNCHER__）。CI 的 macOS 26 上、uv 装的 CPython 3.13.17 实测。
    assert launched.keys() - given.keys() <= {"__PYVENV_LAUNCHER__", "__CF_USER_TEXT_ENCODING"}


def test_when_the_keeper_goes_first_the_warden_reaps_the_life(tmp_path: Path) -> None:
    marks = ("7521", "7522", "7523")
    home = home_in(tmp_path)
    keeper = _keep(home, marks)
    assert keeper.stdout is not None
    try:
        kernel, why = json.loads(keeper.stdout.readline())
        assert why is None
        until(lambda: len(marked(marks)) == SPAWNED and len(_wardens(home)) == 1)
        keeper.kill()
        keeper.wait()
        until(lambda: not marked(marks) and not psutil.pid_exists(kernel) and not _wardens(home))
        # 守护者的临时目录里只剩它留的代码了，守夜人连它一起删掉。
        assert not home.parent.exists()
    finally:
        leave_nothing(marks, keeper, extra=_wardens(home))


def test_when_the_kernel_goes_first_the_warden_leaves_and_the_rest_is_the_keepers(tmp_path: Path) -> None:
    marks = ("7531", "7532", "7533")
    home = home_in(tmp_path)
    keeper = _keep(home, marks)
    assert keeper.stdout is not None
    try:
        kernel, why = json.loads(keeper.stdout.readline())
        assert why is None
        until(lambda: len(marked(marks)) == SPAWNED and len(_wardens(home)) == 1)
        os.kill(kernel, signal.SIGKILL)
        until(lambda: not _wardens(home))
        assert home.exists()
    finally:
        leave_nothing(marks, keeper, extra=_wardens(home))


@pytest.mark.parametrize("keeper", ["exited", "not the parent"])
def test_a_kernel_whose_keeper_is_already_gone_reaps_its_life_at_once(tmp_path: Path, keeper: str) -> None:
    """守护者死在 kernel 启动期间：父进程已经不是 ``JPY_PARENT_PID`` 说的那个进程。"""

    marks = ("7541", "7542", "7543")
    home = home_in(tmp_path)
    stand_in = None if keeper == "exited" else subprocess.Popen(["sleep", "30"])
    parent = exited_pid() if stand_in is None else stand_in.pid
    # 拉起它的是这个测试，不是 parent。
    kernel = subprocess.Popen([sys.executable, "-c", _KERNEL, str(parent), str(home), *marks], start_new_session=True)
    try:
        assert kernel.wait(timeout=30) == -signal.SIGKILL
        assert not home.parent.exists()
        assert not marked(marks)
    finally:
        leave_nothing(marks, kernel, *([stand_in] if stand_in else []))


def test_a_kernel_that_does_not_lead_its_own_group_starts_no_warden(tmp_path: Path) -> None:
    marks = ("7551", "7552", "7553")
    home = home_in(tmp_path)
    # 与这个测试同一个进程组：守夜人收的时候对进程组发 SIGKILL，会连测试一起收掉。
    kernel = subprocess.Popen([sys.executable, "-c", _KERNEL, str(os.getpid()), str(home), *marks], stdout=subprocess.PIPE, text=True)
    assert kernel.stdout is not None
    try:
        assert json.loads(kernel.stdout.readline()) == [kernel.pid, "not_own_group"]
        assert not _wardens(home)
    finally:
        leave_nothing(marks, kernel, extra=_wardens(home))


def test_the_warden_refuses_the_numbers_that_mean_its_own_group_or_everyone(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # 发信号的那一层换成只记录、os._exit 换成报错：拆掉拒收看它红时，信号也只进这张单子（docs/explanation/testing.rst 的“会收进程的代码怎样测”）。
    from loommux.platforms.process_tree.macos import warden

    sent: list[tuple[object, ...]] = []
    monkeypatch.setattr(os, "kill", lambda *argv: sent.append(("kill", *argv)))
    monkeypatch.setattr(os, "killpg", lambda *argv: sent.append(("killpg", *argv)))

    def exited(code: int) -> None:
        raise AssertionError(f"reap 走到了 os._exit({code})")

    monkeypatch.setattr(os, "_exit", exited)
    home = home_in(tmp_path)
    for number in (0, 1):
        with pytest.raises(ValueError, match="0 是自己整组，1 是所有人"):
            warden.reap(number, str(home))
    assert sent == []
    assert home.exists()


def _keep(home: Path, marks: tuple[str, ...]) -> subprocess.Popen[str]:
    return subprocess.Popen([sys.executable, "-c", _KEEPER, _KERNEL, str(home), *marks], stdout=subprocess.PIPE, text=True)


def _wardens(home: Path) -> list[psutil.Process]:
    """守着这一生的守夜人：命令行是 ``… warden.py <守护者> <kernel> <这一生的目录>`` 的进程。"""

    found: list[psutil.Process] = []
    for process in psutil.process_iter(["cmdline"]):
        cmdline = process.info["cmdline"] or []
        if len(cmdline) >= 4 and cmdline[-4].endswith("warden.py") and cmdline[-1] == str(home):
            found.append(process)
    return found
