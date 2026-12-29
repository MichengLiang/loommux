"""进程树（``platforms/process_tree``）在 Linux 上：守护者一侧的边界，kernel 一侧与守夜人。

见 :ref:`进程树在 Linux 上`。照 ``tests/platforms/macos`` 的写法：测试起的“kernel”在新会话里拉起（jupyter_client 在 POSIX 上就这样拉起），
派生以秒数为记号的 ``sleep``（:func:`procfs.marked` 认它们）：一个留在进程组里，一个用新会话逃出进程组，一个逃出去的进程又用新会话派生一个，
它自己再 exec 成第四个。守护者由一个替身进程扮演：它在新会话里拉起 kernel，kernel 调 ``guard_life``、报出自己的进程号与结果，再派生。
"""

import json
import os
import signal
import subprocess
import sys
from collections.abc import Sequence
from contextlib import suppress
from pathlib import Path

import procfs
import psutil
import pytest

from loommux.platforms.process_tree import keeper as process_tree
from loommux.platforms.process_tree.linux import warden

# 这里的代码按进程号与进程组收进程：失守时信号出不了自己的进程世界（:ref:`会收进程的代码怎样测`）。
pytestmark = pytest.mark.own_world

# argv 里从 first 起的四个记号。逃出去的那一个先用新会话派生一个 sleep，再 exec 成 sleep：两个都在 kernel 的树里，都不在它的进程组里。
_SPAWN = """
quiet = dict(stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
subprocess.Popen(['sleep', sys.argv[first]], **quiet)
subprocess.Popen(['sleep', sys.argv[first + 1]], start_new_session=True, **quiet)
escape = "import os, subprocess, sys; subprocess.Popen(['sleep', sys.argv[1]], start_new_session=True); os.execvp('sleep', ['sleep', sys.argv[2]])"
subprocess.Popen([sys.executable, '-c', escape, sys.argv[first + 2], sys.argv[first + 3]], start_new_session=True, **quiet)
"""

# 只派生、不起守夜人的“kernel”。
_KERNEL = f"""
import subprocess, sys, time
first = 1
{_SPAWN}
time.sleep(120)
"""

# 起守夜人的“kernel”：argv 是守护者的进程号、这一生的目录与四个记号。
_GUARDED = f"""
import json, os, subprocess, sys, time
from loommux.platforms.process_tree.linux.in_kernel import guard_life
print(json.dumps([os.getpid(), guard_life(int(sys.argv[1]), sys.argv[2])]), flush=True)
first = 3
{_SPAWN}
time.sleep(120)
"""

# 替身守护者：在新会话里拉起 kernel，然后一直活着。kernel 的标准输出就是它的，测试从这里读 kernel 的报告。
_KEEPER = """
import os, subprocess, sys, time
subprocess.Popen([sys.executable, '-c', sys.argv[1], str(os.getpid()), *sys.argv[2:]], start_new_session=True)
time.sleep(120)
"""

# 烧 0.5 秒 CPU，然后等标准输入关上才退出：测试读得到它活着时的用量，再让它退出。
_BURN = """
import sys, time
end = time.process_time() + 0.5
while time.process_time() < end:
    pass
sys.stdin.read()
"""

# “kernel”拉起烧 CPU 的那一个，读到一行就让它退出，报一声，然后一直活着。
_HOLD = """
import subprocess, sys
burner = subprocess.Popen([sys.executable, '-c', sys.argv[1]], stdin=subprocess.PIPE)
sys.stdin.readline()
burner.stdin.close()
burner.wait()
print('exited', flush=True)
sys.stdin.read()
"""


@pytest.mark.parametrize("shift", [0, 5400, -5400])
@pytest.mark.parametrize("registered", [False, True])
def test_clock_changes_keep_all_members_and_count_their_cpu_once(monkeypatch: pytest.MonkeyPatch, shift: int, registered: bool) -> None:
    marks = (7611, 7612, 7613, 7614)
    # 让 CPU 读数至少有几个滴答；两次采样时整棵树都在睡，不该多算一个滴答。
    busy = "import time\nwhile time.process_time() < 0.05: pass\n"
    kernel = subprocess.Popen([sys.executable, "-c", busy + _KERNEL, *map(str, marks)], start_new_session=True)
    try:
        procfs.block_until(lambda: len(procfs.marked(marks)) == len(marks))
        members = [psutil.Process(pid) for pid in (kernel.pid, *procfs.marked(marks).values())]
        procfs.block_until(lambda: all(member.status() == psutil.STATUS_SLEEPING for member in members))
        boundary = process_tree.settled(kernel.pid)
        assert boundary is not None
        if registered:
            boundary.muster()
        before = boundary.usage()
        assert before is not None and before[1] > 0
        # 只改 psutil 把启动滴答换成墙上时刻时用的基准，不改机器的钟。
        boot = psutil.boot_time()
        monkeypatch.setattr(psutil._pslinux, "boot_time", lambda: boot + shift)
        assert boundary.remaining(set()) == len(members)
        after = boundary.usage()
        assert after is not None and after[1] == before[1]
        if registered:
            kernel.kill()
            os.waitid(os.P_PID, kernel.pid, os.WEXITED | os.WNOWAIT)
            assert boundary.remaining(set()) == len(marks)
        boundary.reap()
        assert kernel.wait(timeout=10) == -signal.SIGKILL
        procfs.block_until(lambda: not procfs.marked(marks))
        # 收尸要一会儿：组里的僵尸还没被收走时，它仍是成员。
        procfs.block_until(lambda: boundary.usage() is None)
    finally:
        _leave_nothing(marks, kernel)


def test_a_new_owner_of_the_root_number_never_receives_individual_or_group_signals(monkeypatch: pytest.MonkeyPatch) -> None:
    marks = (7691,)
    other = subprocess.Popen(["sh", "-c", "sleep 7691 & wait"], start_new_session=True)
    try:
        procfs.block_until(lambda: procfs.marked(marks))
        # 在建立边界时拿到的是同号的上一代。之后不管识别是否正确，都只记录发信号的目标。
        with monkeypatch.context() as earlier:
            earlier.setattr(psutil.Process, "_get_ident", lambda process: (process.pid, -1.0))
            boundary = process_tree.boundary_of(other.pid)
        sent: list[tuple[str, int]] = []
        with monkeypatch.context() as signals:
            signals.setattr(os, "kill", lambda pid, sig: sent.append(("process", pid)))
            signals.setattr(os, "killpg", lambda group, sig: sent.append(("group", group)))
            boundary.ask(set())
            boundary.reap()
        assert sent == []
        assert boundary.usage() is None
    finally:
        _leave_nothing(marks, other)


def test_the_roll_called_before_the_kernel_leaves_still_finds_what_it_left_behind() -> None:
    marks = (7615, 7616, 7617, 7618)
    kernel = subprocess.Popen([sys.executable, "-c", _KERNEL, *map(str, marks)], start_new_session=True)
    try:
        procfs.block_until(lambda: len(procfs.marked(marks)) == len(marks))
        boundary = process_tree.boundary_of(kernel.pid)
        boundary.muster()
        # 只等它退出、不收尸，与守护者一样：后代过继走了，从它往下再也找不到它们。
        kernel.kill()
        os.waitid(os.P_PID, kernel.pid, os.WEXITED | os.WNOWAIT)
        assert boundary.remaining(set()) == len(marks)
        spared = procfs.marked(marks)[marks[0]]
        boundary.ask({spared})
        procfs.block_until(lambda: boundary.remaining(set()) == 1)
        assert set(procfs.marked(marks)) == {marks[0]} and boundary.remaining({spared}) == 0
        boundary.ask(set())
        procfs.block_until(lambda: boundary.remaining(set()) == 0)
        assert not procfs.marked(marks)
    finally:
        _leave_nothing(marks, kernel)


def test_what_was_on_the_roll_keeps_its_own_descendants() -> None:
    """点名以后、kernel 走了以后，点到过的那一个又派生了一个：它也是这一生的。"""

    marks = (7681,)
    script = (
        "import subprocess, time; subprocess.Popen(['sh', '-c', 'read go; sleep 7681 & wait'], start_new_session=True); time.sleep(120)"
    )
    kernel = subprocess.Popen([sys.executable, "-c", script], start_new_session=True, stdin=subprocess.PIPE)
    assert kernel.stdin is not None
    try:
        boundary = process_tree.boundary_of(kernel.pid)
        procfs.block_until(lambda: boundary.remaining(set()) == 2)
        boundary.muster()
        kernel.kill()
        os.waitid(os.P_PID, kernel.pid, os.WEXITED | os.WNOWAIT)
        kernel.stdin.write(b"\n")
        kernel.stdin.flush()
        procfs.block_until(lambda: procfs.marked(marks))
        boundary.reap()
        procfs.block_until(lambda: not procfs.marked(marks))
    finally:
        _leave_nothing(marks, kernel)


def test_a_process_that_does_not_lead_its_own_group_is_not_a_boundary() -> None:
    child = subprocess.Popen(["sleep", "30"])
    try:
        with pytest.raises(RuntimeError):
            process_tree.boundary_of(child.pid)
        assert process_tree.settled(child.pid) is None
    finally:
        child.kill()
        child.wait()


def test_the_cpu_of_members_that_have_exited_stays_in_the_usage() -> None:
    kernel = subprocess.Popen(
        [sys.executable, "-c", _HOLD, _BURN], start_new_session=True, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True
    )
    assert kernel.stdin is not None and kernel.stdout is not None
    try:
        boundary = process_tree.boundary_of(kernel.pid)
        readings: list[tuple[int, int]] = []

        def burnt() -> bool:
            usage = boundary.usage()
            assert usage is not None
            readings.append(usage)
            return usage[1] >= 500_000

        procfs.block_until(burnt)
        kernel.stdin.write("\n")
        kernel.stdin.flush()
        assert kernel.stdout.readline() == "exited\n"
        after = boundary.usage()
        assert after is not None
        resident, cpu = after
        assert resident > 0
        # 退出的成员最后一次读到的用量留在累计里：不然少了它那 0.5 秒，看板两轮之差是负数。
        assert cpu >= readings[-1][1]
    finally:
        _leave_nothing((), kernel)


def test_when_the_keeper_goes_first_the_warden_reaps_the_life(tmp_path: Path) -> None:
    marks = (7621, 7622, 7623, 7624)
    home = _home_in(tmp_path)
    keeper = _keep(home, marks)
    assert keeper.stdout is not None
    try:
        kernel, why = json.loads(keeper.stdout.readline())
        assert why is None
        procfs.block_until(lambda: len(procfs.marked(marks)) == len(marks) and len(_wardens(home)) == 1)
        keeper.kill()
        keeper.wait()
        procfs.block_until(lambda: not procfs.marked(marks) and not Path(f"/proc/{kernel}").exists() and not _wardens(home))
        # 守护者的临时目录空了，守夜人连它一起删掉。
        assert not home.parent.exists()
    finally:
        _leave_nothing(marks, keeper)


def test_when_the_kernel_goes_first_the_warden_leaves_and_the_rest_is_the_keepers(tmp_path: Path) -> None:
    marks = (7631, 7632, 7633, 7634)
    home = _home_in(tmp_path)
    keeper = _keep(home, marks)
    assert keeper.stdout is not None
    try:
        kernel, why = json.loads(keeper.stdout.readline())
        assert why is None
        procfs.block_until(lambda: len(procfs.marked(marks)) == len(marks) and len(_wardens(home)) == 1)
        os.kill(kernel, signal.SIGKILL)
        procfs.block_until(lambda: not _wardens(home))
        assert home.exists()
    finally:
        _leave_nothing(marks, keeper)


@pytest.mark.parametrize("keeper", ["exited", "not the parent"])
def test_a_kernel_whose_keeper_is_already_gone_reaps_its_life_at_once(tmp_path: Path, keeper: str) -> None:
    """守护者死在 kernel 启动期间：pidfd 打不开（进程不在），或父进程已经不是 ``JPY_PARENT_PID`` 说的那个进程。"""

    marks = (7641, 7642, 7643, 7644)
    home = _home_in(tmp_path)
    stand_in = None if keeper == "exited" else subprocess.Popen(["sleep", "30"])
    parent = procfs.exited_pid() if stand_in is None else stand_in.pid
    # 拉起它的是这个测试，不是 parent。
    kernel = subprocess.Popen([sys.executable, "-c", _GUARDED, str(parent), str(home), *map(str, marks)], start_new_session=True)
    try:
        assert kernel.wait(timeout=30) == -signal.SIGKILL
        assert not home.parent.exists()
    finally:
        _leave_nothing(marks, kernel, *([stand_in] if stand_in else []))


def test_a_kernel_that_does_not_lead_its_own_group_starts_no_warden(tmp_path: Path) -> None:
    marks = (7651, 7652, 7653, 7654)
    home = _home_in(tmp_path)
    # 与这个测试同一个进程组：守夜人收的时候对进程组发 SIGKILL，会连测试一起收掉。
    kernel = subprocess.Popen(
        [sys.executable, "-c", _GUARDED, str(os.getpid()), str(home), *map(str, marks)], stdout=subprocess.PIPE, text=True
    )
    assert kernel.stdout is not None
    try:
        assert json.loads(kernel.stdout.readline()) == [kernel.pid, "not_own_group"]
        # 它接着派生：等全派生出来再看、再收，不然收完它才派生，记号漏在机器上。
        procfs.block_until(lambda: len(procfs.marked(marks)) == len(marks))
        assert not _wardens(home)
    finally:
        _leave_nothing(marks, kernel)


def test_once_the_kernel_is_gone_the_warden_spares_the_group_its_number_now_leads(tmp_path: Path) -> None:
    """kernel 与守护者一起退出、kernel 的进程号已经发给了别的组长：守夜人不能按这个号收。"""

    marks = (7661,)
    home = _home_in(tmp_path)
    # 别人的进程组：组长与它的一个子进程，都在组里。
    stranger = subprocess.Popen(["sh", "-c", "sleep 7661 & wait"], start_new_session=True)
    try:
        procfs.block_until(lambda: procfs.marked(marks))
        # 这一生的 kernel 早于此刻占着这个号的进程出生。
        born = warden.started(stranger.pid) - 1
        assert _reap(stranger.pid, born, home) == 1
        assert stranger.poll() is None
        assert procfs.marked(marks)
        assert not home.parent.exists()
    finally:
        _leave_nothing(marks, stranger)


def test_once_the_kernel_is_gone_the_warden_still_reaps_what_is_left_of_its_group(tmp_path: Path) -> None:
    marks = (7671,)
    home = _home_in(tmp_path)
    kernel = subprocess.Popen(
        [sys.executable, "-c", "import subprocess, sys; subprocess.Popen(['sleep', '7671']); sys.stdin.read()"],
        start_new_session=True,
        stdin=subprocess.PIPE,
    )
    assert kernel.stdin is not None
    try:
        procfs.block_until(lambda: procfs.marked(marks))
        born = warden.started(kernel.pid)
        kernel.stdin.close()
        kernel.wait(timeout=10)
        # kernel 已经被收尸，组里剩下的 sleep 占着组号。
        assert _reap(kernel.pid, born, home) == 1
        procfs.block_until(lambda: not procfs.marked(marks))
    finally:
        _leave_nothing(marks, kernel)


def test_the_warden_kills_a_member_only_while_its_number_has_the_same_owner() -> None:
    kill = warden._kill  # pyright: ignore[reportPrivateUsage]
    member = subprocess.Popen(["sleep", "30"])
    try:
        born = warden.started(member.pid)
        # 快照里的那一个早于此刻占着这个号的进程出生：号已经换了主人，不收。
        kill(member.pid, born - 1)
        with pytest.raises(subprocess.TimeoutExpired):
            member.wait(timeout=0.3)
        kill(member.pid, born)
        assert member.wait(timeout=10) == -signal.SIGKILL
        # 收过尸以后不再拿这个号去调 _kill：号可能已经是别人的，挡在中间的只剩被测的核对。
    finally:
        _leave_nothing((), member)


def test_a_process_tree_refuses_the_numbers_that_mean_its_own_group_or_everyone() -> None:
    # 构造不发任何信号：拒收拆掉了，这条只是不红，伤不到别的进程。
    for number in (0, 1):
        with pytest.raises(ValueError, match="0 是自己整组，1 是所有人"):
            process_tree.ProcessTree(number)


def test_the_warden_refuses_the_numbers_that_mean_its_own_group_or_everyone(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # 发信号的那一层换成只记录、os._exit 换成报错：拆掉拒收看它红时，信号也只进这张单子（docs/explanation/testing.rst 的“会收进程的代码怎样测”）。
    sent: list[tuple[object, ...]] = []
    monkeypatch.setattr(os, "killpg", lambda *argv: sent.append(("killpg", *argv)))
    monkeypatch.setattr(signal, "pidfd_send_signal", lambda *argv: sent.append(("pidfd_send_signal", *argv)))

    def exited(code: int) -> None:
        raise AssertionError(f"reap 走到了 os._exit({code})")

    monkeypatch.setattr(os, "_exit", exited)
    home = _home_in(tmp_path)
    for number in (0, 1):
        with pytest.raises(ValueError, match="0 是自己整组，1 是所有人"):
            warden.reap(number, 0, str(home))
    assert sent == []
    assert home.exists()


def _reap(kernel: int, born: int, home: Path) -> int:
    """在一个不是 kernel 子进程的进程里调守夜人的 ``reap``，交回退出码：它最后 ``os._exit``。"""

    script = (
        "import sys; from loommux.platforms.process_tree.linux import warden; warden.reap(int(sys.argv[1]), int(sys.argv[2]), sys.argv[3])"
    )
    return subprocess.run([sys.executable, "-c", script, str(kernel), str(born), str(home)], timeout=30, check=False).returncode


def _keep(home: Path, marks: Sequence[int]) -> subprocess.Popen[str]:
    return subprocess.Popen([sys.executable, "-c", _KEEPER, _GUARDED, str(home), *map(str, marks)], stdout=subprocess.PIPE, text=True)


def _home_in(tmp_path: Path) -> Path:
    """这一生的目录，放在一个替身的守护者临时目录里。"""

    home = tmp_path / "daemon" / "life"
    home.mkdir(parents=True)
    return home


def _wardens(home: Path) -> list[int]:
    """守着这一生的守夜人：命令行是 ``… warden.py <守护者的 pidfd> <kernel> <这一生的目录>`` 的进程。"""

    return [pid for pid, argv in procfs.commands() if len(argv) >= 4 and argv[-4].endswith("warden.py") and argv[-1] == str(home)]


def _leave_nothing(marks: Sequence[int], *processes: subprocess.Popen[str] | subprocess.Popen[bytes]) -> None:
    """测试失败时不把进程留在机器上。"""

    for pid in procfs.marked(marks).values():
        with suppress(ProcessLookupError):
            os.kill(pid, signal.SIGKILL)
    for process in processes:
        process.kill()
        process.wait()
        if process.stdout is not None:
            process.stdout.close()
        if process.stdin is not None:
            process.stdin.close()
