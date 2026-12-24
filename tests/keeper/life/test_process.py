"""一生一个 cgroup：kernel 派生的进程，逃出进程组的也在这一生结束时收掉。

设计见 :ref:`一生一个 cgroup`。

起真实的守护者与 kernel。每条测试让 kernel 用三种方式派生进程：新会话里的进程、开发服务器式（新会话里的进程再派生）、
setsid 双重 fork 以后过继给 init。它们都逃出了 kernel 的进程组，从前回收以后都还活着。

收掉以前先道别（:ref:`收掉以前先道别`）：kernel 里铺开几样各有收场的东西，看它们的收场有没有跑到。

证明的规格：:ref:`进程状态 <kernel 对象::进程状态>`、:ref:`kernel 进程 <loommux 规格::kernel 进程>`、:ref:`收束与所有权`。
"""

import logging
import os
import shutil
import signal
import subprocess
import tempfile
import threading
import time
import uuid
from collections.abc import Sequence
from contextlib import suppress
from functools import partial
from pathlib import Path
from typing import Any

import anyio
import procfs
import pytest
from becoming import becomes, ended
from cells import ran
from hypermorph import ObjectHandle, PythonClient, Runtime
from jupyter_client.channels import HBChannel
from keepers import DaemonFactory, KernelFactory, nobody_stops
from logbook import written

import loommux
from loommux.keeper.life import process as lives
from loommux.keeper.life.code import PACKAGE, Code
from loommux.keeper.life.process import KernelProcess, Provisions
from loommux.platforms.systemd_scope import keeper as systemd_scope

# 不经守护者、直接拉起一生的两条用它：代码就用源码树，不另留一份。
PROVISIONS = Provisions(startup=(), url=None, boundary="systemd_scope", code=Code(PACKAGE, ""))

# 秒数就是记号：三个进程各睡一个不会与别人撞上的时长，测试按命令行认出它们。
_ESCAPE = """
import subprocess
subprocess.Popen(['sleep', '{0}'], start_new_session=True)
subprocess.Popen(['sh', '-c', 'sleep {1} & wait'], start_new_session=True)
subprocess.Popen(['sh', '-c', 'setsid sh -c "sleep {2} &" &'])
"""


def _sleepers(marks: Sequence[int]) -> set[int]:
    return set(procfs.marked(marks))


async def _escape(build: ObjectHandle[Any], marks: Sequence[int]) -> None:
    await ran(build, _ESCAPE.format(*marks))
    await procfs.until(lambda: _sleepers(marks) == set(marks))


# 自己开会话的子进程，没有主人替它收：接到 SIGTERM 会留下一句再走。
_POLITE = """
import pathlib, signal, sys
def leave(*_):
    pathlib.Path(sys.argv[1]).write_text('bye')
    sys.exit()
signal.signal(signal.SIGTERM, leave)
print('ready', flush=True)
while True:
    signal.pause()
"""

# 三样收场，各在自己的那一份文件里留下话：atexit，写了没落盘的一行，上面那个子进程。另有两个 kernel 进程组里的 Popen，没有人收尸：一个已经退出，一个
# 收到 SIGTERM 才死；ipykernel 自己收后代时会一直等它们（in_kernel/lifeline.py）。
_LAY = f"""
import atexit, pathlib, subprocess, sys
home = pathlib.Path({{0!r}})
home.mkdir()
atexit.register((home / 'atexit').write_text, 'bye')
unsaved = open(home / 'unsaved', 'w')
unsaved.write('bye')
child = subprocess.Popen([sys.executable, '-c', {_POLITE!r}, str(home / 'child')], start_new_session=True, stdout=subprocess.PIPE)
child.stdout.readline()
unwaited = subprocess.Popen(['true']), subprocess.Popen(['sleep', '60'])
"""

_ALL_LEFT_A_WORD = {"atexit": "bye", "unsaved": "bye", "child": "bye"}

# 不理中断的死循环：打断不了，也就理不到请它退出的那一句。先装聋、留下记号，再转：记号在，中断就落不进它还听得见的那一刻。
_DEAF = """
import pathlib, signal
signal.signal(signal.SIGINT, signal.SIG_IGN)
pathlib.Path({0!r}).touch()
while True:
    pass
"""


# 不听 SIGTERM 的一个（``trap '' TERM`` 过得了 exec），自己开会话。
_STUBBORN = "import subprocess; subprocess.Popen(['sh', '-c', 'trap \"\" TERM; exec sleep {0}'], start_new_session=True)"


def _words(home: Path) -> dict[str, str]:
    return {file.name: file.read_text() for file in home.iterdir()}


def _endings(caplog: pytest.LogCaptureFixture) -> list[dict[str, Any]]:
    return [fields for _, fields in written(caplog, "kernel.ended")]


async def _goes_deaf(build: ObjectHandle[Any], sign: Path) -> None:
    await build.submit(_DEAF.format(str(sign)))
    await procfs.until(sign.exists)


# 进程树按进程号与进程组收，在自己的进程世界里跑；scope 要真实的 systemd 用户实例，进不去。
@pytest.mark.parametrize("boundary", ["systemd_scope", pytest.param("process_tree", marks=pytest.mark.own_world)])
async def test_recycling_lets_everything_in_the_life_finish_first(
    tmp_path: Path, daemon: DaemonFactory, boundary: str, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    async with daemon(boundary=boundary) as hosted:
        build = await hosted.kernel()
        await ran(build, _LAY.format(str(home := tmp_path / "home")))
        await build.recycle()
        await ended(build)
    assert _words(home) == _ALL_LEFT_A_WORD
    assert [(told["left"], told["killed"]) for told in _endings(caplog)] == [(True, 0)]


async def test_a_restart_lets_the_old_life_finish_and_the_new_one_takes_cells(
    tmp_path: Path, idle_kernel: KernelFactory, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    async with idle_kernel() as build:
        await ran(build, _LAY.format(str(home := tmp_path / "home")))
        await build.restart()
        await becomes(build, lambda state: state["launch"] == 2 and state["status"] == "idle")
        assert _words(home) == _ALL_LEFT_A_WORD
        assert (await ran(build, "print('home' in globals())")).output == "False\n"
    # 每一条说的是收掉的那一生，不是正要拉起的那一生。
    assert [told["launch"] for told in _endings(caplog)] == [1, 2]


async def test_a_cell_in_the_way_is_interrupted_so_the_kernel_can_leave(
    tmp_path: Path, idle_kernel: KernelFactory, caplog: pytest.LogCaptureFixture, capfd: pytest.CaptureFixture[str]
) -> None:
    caplog.set_level(logging.INFO)
    async with idle_kernel() as build:
        await ran(build, _LAY.format(str(home := tmp_path / "home")))
        # 一小觉一小觉地睡：信号恰好落在进 sleep 的那一刻，长睡的一次叫不醒，短的下一圈就看见了。
        await build.submit("import time\nwhile True: time.sleep(0.05)")
        await becomes(build, lambda state: state["cell"]["status"] == "running")
        await build.recycle()
        await ended(build)
    assert _words(home) == _ALL_LEFT_A_WORD
    assert [told["left"] for told in _endings(caplog)] == [True]
    # kernel 的标准错误就是守护者的：它走以前等这一格发完回执，不往终端上打回溯。
    assert "Traceback" not in capfd.readouterr().err


# 线程里正等着一个子进程：Python 退出时先等线程，子进程不走，``atexit`` 就轮不到。
_WAITING_IN_A_THREAD = {
    "the-cell": "import asyncio\nawait asyncio.to_thread(subprocess.run, ['sleep', '7901'])",
    "a-thread-left-behind": "import threading\nthreading.Thread(target=subprocess.run, args=(['sleep', '7901'],)).start()",
}


@pytest.mark.parametrize("waiting", _WAITING_IN_A_THREAD.values(), ids=_WAITING_IN_A_THREAD)
async def test_a_thread_waiting_for_a_child_does_not_keep_the_kernel(
    tmp_path: Path, idle_kernel: KernelFactory, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, waiting: str
) -> None:
    caplog.set_level(logging.INFO)
    # 等满期限以后还有一道会替它收：期限放宽，走得比它早，才说明是 kernel 自己收的。
    monkeypatch.setattr(lives, "LEAVE_SECONDS", 20)
    async with idle_kernel() as build:
        await ran(build, _LAY.format(str(home := tmp_path / "home")))
        await build.submit(waiting)
        await procfs.until(lambda: _sleepers((7901,)))
        await build.recycle()
        await ended(build)
    assert _words(home) == _ALL_LEFT_A_WORD
    assert [(told["left"], told["seconds"] < 20) for told in _endings(caplog)] == [(True, True)]


async def test_a_kernel_held_by_a_child_out_of_its_reach_still_finishes_once_the_child_is_asked(
    tmp_path: Path, idle_kernel: KernelFactory, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """线程等的那一个自己开了会话，kernel 收后代时够不着；等满期限以后请余下的停下，不对 kernel 说：它一走，kernel 还来得及收尾。"""

    caplog.set_level(logging.INFO)
    monkeypatch.setattr(lives, "LEAVE_SECONDS", 0.5)
    monkeypatch.setattr(lives, "FOLLOW_SECONDS", 20)
    async with idle_kernel() as build:
        await ran(build, _LAY.format(str(home := tmp_path / "home")))
        waiting = "threading.Thread(target=subprocess.run, args=(['sleep', '7902'],), kwargs={'start_new_session': True}).start()"
        await ran(build, f"import threading\n{waiting}")
        await procfs.until(lambda: _sleepers((7902,)))
        await build.recycle()
        await ended(build)
    assert _words(home) == _ALL_LEFT_A_WORD
    assert [(told["left"], told["killed"]) for told in _endings(caplog)] == [(True, 0)]


async def test_an_interrupted_cell_that_needs_a_while_to_clean_up_gets_it(tmp_path: Path, idle_kernel: KernelFactory) -> None:
    source = """
import asyncio, pathlib
print('ready', flush=True)
try:
    await asyncio.sleep(600)
except asyncio.CancelledError:
    await asyncio.sleep(0.5)
    pathlib.Path({0!r}).write_text('bye')
"""
    async with idle_kernel() as build:
        await build.submit(source.format(str(word := tmp_path / "word")))
        await becomes(build, lambda state: state["output"] == ["ready\n"])
        await build.recycle()
        await ended(build)
    assert word.read_text() == "bye"


# 走以前先留下记号，再收一会儿尾，最后留下一句。
_SLOW_TO_LEAVE = """
import atexit, pathlib, time
def leave():
    pathlib.Path({0!r}).touch()
    time.sleep(1)
    pathlib.Path({1!r}).write_text('bye')
atexit.register(leave)
"""


@pytest.mark.parametrize("farewell", ["recycle", "restart"])
async def test_a_farewell_under_way_is_finished_when_the_daemon_leaves(
    tmp_path: Path, daemon: DaemonFactory, caplog: pytest.LogCaptureFixture, farewell: str
) -> None:
    caplog.set_level(logging.INFO)
    leaving, word = tmp_path / "leaving", tmp_path / "word"
    async with daemon() as hosted:
        build = await hosted.kernel()
        await ran(build, _SLOW_TO_LEAVE.format(str(leaving), str(word)))
        await getattr(build, farewell)()
        await procfs.until(leaving.exists)
    assert word.read_text() == "bye"
    # 重启的那一种，后面可能还有刚拉起就收掉的第 2 生。
    first = _endings(caplog)[0]
    assert (first["launch"], first["left"]) == (1, True)


async def test_a_stop_during_the_wind_down_ends_the_farewells_at_once(
    tmp_path: Path, daemon: DaemonFactory, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """第二次停下的请求，宿主照它取消守护者的收尾：还在等的都不等了，边界照收。"""

    caplog.set_level(logging.INFO)
    monkeypatch.setattr(lives, "LEAVE_SECONDS", 8)
    marks = (7903,)
    try:
        async with anyio.create_task_group() as tasks:
            with anyio.CancelScope() as wind_down:

                async def hurry() -> None:
                    await procfs.until(lambda: written(caplog, "daemon.stopping"))
                    # 道别已经开始：交出去的打断落在一个不听的 kernel 上。
                    await anyio.sleep(0.2)
                    wind_down.cancel()

                async with daemon() as hosted:
                    build = await hosted.kernel()
                    await ran(build, _STUBBORN.format(*marks))
                    await procfs.until(lambda: _sleepers(marks))
                    await _goes_deaf(build, tmp_path / "deaf")
                    tasks.start_soon(hurry)
        await procfs.until(lambda: not _sleepers(marks))
        assert [(told["left"], told["seconds"] < 8) for told in _endings(caplog)] == [(False, True)]
    finally:
        _kill_leftovers(marks)


async def test_a_kernel_still_starting_is_not_waited_for(tmp_path: Path, daemon: DaemonFactory) -> None:
    """拉起到一半的直接收：里面还没有谁有东西要收。开机文件睡得比等的久，等到它就绪就红。"""

    slow = tmp_path / "slow.py"
    slow.write_text(f"import pathlib, time\npathlib.Path({str(tmp_path / 'starting')!r}).touch()\ntime.sleep(25)\n")
    async with daemon(startup=[slow]) as hosted:
        build = await hosted.client.get(await hosted.create())
        await procfs.until((tmp_path / "starting").exists)
        await build.recycle()
        await ended(build, within=10)


@pytest.mark.integration
async def test_nothing_new_is_taken_while_the_daemon_leaves(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """收尾的几秒里门还开着：交进来的格子、申请的 kernel 都不会有人跑，所以当场拒绝，不交回一个没有下文的号。"""

    monkeypatch.setattr(lives, "LEAVE_SECONDS", 30)
    leaving, go = tmp_path / "leaving", tmp_path / "go"
    waits = f"""
import atexit, pathlib, time
def leave():
    pathlib.Path({str(leaving)!r}).touch()
    while not pathlib.Path({str(go)!r}).exists():
        time.sleep(0.01)
atexit.register(leave)
"""
    said: list[str] = []
    async with Runtime() as runtime, PythonClient.local(runtime) as client, anyio.create_task_group() as tasks:
        async with loommux.daemon(runtime, nobody_stops) as keeper:
            build = await client.get((await runtime.submit(keeper.create, "build", str(tmp_path))).value)
            await becomes(build, loommux.is_idle)
            await ran(build, waits)

            async def ask() -> None:
                await procfs.until(leaving.exists)
                for asked in (partial(build.submit, "1"), partial(runtime.submit, keeper.create, "late", str(tmp_path))):
                    try:
                        said.append(f"收下了：{await asked()}")
                    except Exception as refused:  # noqa: BLE001 - 每一样怎样拒绝，都在下面一起核对
                        said.append(f"{type(refused).__name__}: {refused}")
                go.touch()

            tasks.start_soon(ask)
    assert [refused.split(": ", 1)[0] for refused in said] == ["CommandUnavailableError", "KeeperLeavingError"], said
    assert "kernel 正在回收" in said[0] and "守护者正在退出" in said[1], said


async def test_who_will_not_leave_is_killed_when_the_time_is_up(
    tmp_path: Path, idle_kernel: KernelFactory, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """kernel 不听打断，起的进程不听 SIGTERM：期限一到照旧一个不剩。"""

    caplog.set_level(logging.INFO)
    monkeypatch.setattr(lives, "LEAVE_SECONDS", 0.2)
    monkeypatch.setattr(lives, "FOLLOW_SECONDS", 0.2)
    marks = (7331,)
    try:
        async with idle_kernel() as build:
            await ran(build, _STUBBORN.format(*marks))
            await procfs.until(lambda: _sleepers(marks))
            life = procfs.cgroup((await build.snapshot()).to_dict()["pid"])
            await _goes_deaf(build, tmp_path / "deaf")
            await build.recycle()
            await ended(build)
            await procfs.until(lambda: not _sleepers(marks) and not life.exists())
        # kernel 自己与它起的那一个；守夜人不算。
        assert [(told["left"], told["killed"]) for told in _endings(caplog)] == [(False, 2)]
    finally:
        _kill_leftovers(marks)


async def test_what_a_dead_kernel_left_behind_is_asked_to_leave(
    tmp_path: Path, idle_kernel: KernelFactory, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    async with idle_kernel() as build:
        await ran(build, _LAY.format(str(home := tmp_path / "home")))
        await build.submit("import os; os._exit(3)")
        await becomes(build, lambda state: state["status"] == "dead")
        await build.recycle()
        await ended(build)
    assert _words(home)["child"] == "bye"
    # 它早就不在了：没有人可问，也没有等它。
    assert [told["left"] for told in _endings(caplog)] == [None]


async def test_kernels_leave_side_by_side_when_the_daemon_leaves(
    tmp_path: Path, daemon: DaemonFactory, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    monkeypatch.setattr(lives, "LEAVE_SECONDS", 1)
    async with daemon() as hosted:
        for number in range(3):
            await _goes_deaf(await hosted.kernel(), tmp_path / f"deaf-{number}")
        leaving = time.monotonic()
    took = time.monotonic() - leaving
    each = [told["seconds"] for told in _endings(caplog)]
    assert len(each) == 3 and min(each) >= 1
    # 各等各的：合起来比排着队等短。
    assert took < sum(each)


async def test_a_farewell_that_fails_still_reaps_the_life(
    idle_kernel: KernelFactory, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def broken(_scope: systemd_scope.Scope) -> None:
        raise OSError("问不了")

    monkeypatch.setattr(systemd_scope.Scope, "ask", broken)
    marks = (7341,)
    try:
        async with idle_kernel() as build:
            await ran(build, "import subprocess; subprocess.Popen(['sleep', '7341'], start_new_session=True)")
            await build.recycle()
            await ended(build)
            await procfs.until(lambda: not _sleepers(marks))
        assert [fields["where"] for _, fields in written(caplog, "crash")] == ["跟这一生道别"]
    finally:
        _kill_leftovers(marks)


async def test_asking_the_boundary_stays_off_the_event_loop(idle_kernel: KernelFactory, monkeypatch: pytest.MonkeyPatch) -> None:
    """问一次可能要扫遍全机的进程；几台一起收时，在事件循环上问会占住它。"""

    asked: dict[str, bool] = {}

    def noting(name: str) -> Any:
        real = getattr(systemd_scope.Scope, name)

        def ask(scope: systemd_scope.Scope, *given: Any) -> Any:
            asked[name] = asked.get(name, True) and threading.current_thread() is not threading.main_thread()
            return real(scope, *given)

        return ask

    for name in ("muster", "ask", "remaining", "reap"):
        monkeypatch.setattr(systemd_scope.Scope, name, noting(name))
    async with idle_kernel() as build:
        await build.recycle()
        await ended(build)
    assert asked == dict.fromkeys(("muster", "ask", "remaining", "reap"), True)


@pytest.mark.integration
async def test_a_farewell_cut_short_still_reaps_the_life(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """只看一生自己：道别等到一半被取消，边界在取消交出去以前已经收了，不靠谁再停它一次，也不靠守夜人。"""

    monkeypatch.setattr(lives, "LEAVE_SECONDS", 30)
    marks = (7904,)
    # 套接字路径不能超过 108 字节：放在 /tmp 下，不放进 pytest 的长 tmp_path。
    sockets = Path(tempfile.mkdtemp(prefix="kw-cut-"))
    process = KernelProcess(identity=f"cut-{uuid.uuid4().hex[:12]}", cwd=str(sockets), provisions=PROVISIONS, sockets=sockets)
    try:
        await process.start()
        process.execute(f"{_STUBBORN.format(*marks)}\n{_DEAF.format(str(tmp_path / 'deaf'))}")
        await procfs.until(lambda: _sleepers(marks) and (tmp_path / "deaf").exists())
        with anyio.move_on_after(0.3) as patience:
            await process.stop()
        assert patience.cancelled_caught
        await procfs.until(lambda: not _sleepers(marks))
    finally:
        await process.stop()
        _kill_leftovers(marks)
        shutil.rmtree(sockets, ignore_errors=True)


def test_one_that_takes_no_signal_does_not_keep_the_others_from_being_asked(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """以 root 跑着的那一个收不到我们的信号；它自己开的子 cgroup 里的也算里面的。发信号的那一层换成只记录。"""

    nested = tmp_path / "nested"
    nested.mkdir()
    ours, parents = os.getpid(), os.getppid()
    (tmp_path / "cgroup.procs").write_text(f"{ours}\n")
    (nested / "cgroup.procs").write_text(f"{parents}\n")
    monkeypatch.setattr(systemd_scope, "_cgroup_of", {ours: tmp_path, parents: nested}.__getitem__)
    asked: list[int] = []

    def send(_descriptor: int, number: int) -> None:
        asked.append(number)
        if len(asked) == 1:
            raise PermissionError("以 root 跑着")

    monkeypatch.setattr(signal, "pidfd_send_signal", send)
    scope = systemd_scope.Scope(tmp_path)
    assert (scope.remaining(set()), scope.remaining({ours})) == (2, 1)
    scope.ask(set())
    assert asked == [signal.SIGTERM, signal.SIGTERM]
    asked.clear()
    scope.ask({ours, parents})
    assert asked == []


@pytest.mark.parametrize("still_inside", [True, False], ids=["a-member", "moved-away-or-someone-else"])
def test_a_scope_asks_only_those_still_inside(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, still_inside: bool) -> None:
    """名单读出来以后，那个号可能已经搬走，或发给了别人：都在别的 cgroup 里，不发。发信号的那一层换成只记录。"""

    asked: list[int] = []
    monkeypatch.setattr(signal, "pidfd_send_signal", lambda _descriptor, number: asked.append(number))
    monkeypatch.setattr(systemd_scope, "_cgroup_of", lambda _pid: tmp_path if still_inside else tmp_path.with_name("elsewhere"))
    # 名单上还有一个读完就退出了的：大过 pid_max 上限（2²²）的号，没有进程会占着它。
    (tmp_path / "cgroup.procs").write_text(f"{(1 << 22) + 1}\n{os.getpid()}\n")
    systemd_scope.Scope(tmp_path).ask(set())
    assert asked == ([signal.SIGTERM] if still_inside else [])


async def test_recycling_a_kernel_reaps_every_process_it_spawned(idle_kernel: KernelFactory) -> None:
    marks = (7301, 7302, 7303)
    try:
        async with idle_kernel() as build:
            await _escape(build, marks)
            life = procfs.cgroup((await build.snapshot()).to_dict()["pid"])
            await build.recycle()
            await ended(build)
            await procfs.until(lambda: not _sleepers(marks))
            await procfs.until(lambda: not life.exists())
    finally:
        _kill_leftovers(marks)


async def test_a_restart_reaps_what_the_old_life_spawned(idle_kernel: KernelFactory) -> None:
    marks = (7311, 7312, 7313)
    try:
        async with idle_kernel() as build:
            await _escape(build, marks)
            old = (await build.snapshot()).to_dict()
            old_life = procfs.cgroup(old["pid"])
            await build.restart()
            restarted = await becomes(build, lambda state: state["launch"] == old["launch"] + 1 and state["status"] == "idle")
            await procfs.until(lambda: not _sleepers(marks))
            assert procfs.cgroup(restarted["pid"]) != old_life
            await procfs.until(lambda: not old_life.exists())
    finally:
        _kill_leftovers(marks)


async def test_the_daemon_leaving_reaps_every_kernel_life(idle_kernel: KernelFactory) -> None:
    marks = (7321, 7322, 7323)
    try:
        async with idle_kernel() as build:
            await _escape(build, marks)
            life = procfs.cgroup((await build.snapshot()).to_dict()["pid"])
        await procfs.until(lambda: not _sleepers(marks))
        await procfs.until(lambda: not life.exists())
    finally:
        _kill_leftovers(marks)


@pytest.mark.integration
async def test_the_daemon_leaving_ends_whoever_waits_and_removes_its_directory(tmp_path: Path) -> None:
    """守护者正常退出：收掉进程、结束对象，删掉通信目录连同这一生的历史库；在等的人读到最终状态，以 ended 醒来。

    客户端与 Runtime 放在守护者外面：夹具 daemon() 先关客户端再关守护者，在等的人会先因为客户端关了而结束，看不到这一步。
    """

    woke: list[loommux.Wakeup] = []
    async with Runtime() as runtime, PythonClient.local(runtime) as client:
        async with anyio.create_task_group() as tasks:
            async with loommux.daemon(runtime, nobody_stops) as keeper:
                build = await client.get((await runtime.submit(keeper.create, "build", str(tmp_path))).value)
                await becomes(build, loommux.is_idle)
                said = await loommux.cell(build, "print(get_ipython().history_manager.hist_file)", done_within=30)
                history = anyio.Path(said.output.strip())
                directory = history.parent.parent
                assert await history.exists() and directory.name.startswith("loommux")

                async def watch() -> None:
                    woke.append(await loommux.wait(build, lambda state: False, done_within=60, longest_quiet=60))

                tasks.start_soon(watch)
                await anyio.wait_all_tasks_blocked()
        assert [wakeup.reason for wakeup in woke] == ["ended"]
    assert not await history.exists()
    assert not await directory.exists()


async def test_without_the_user_manager_the_kernel_says_what_systemd_run_said(
    monkeypatch: pytest.MonkeyPatch, daemon: DaemonFactory
) -> None:
    """kernel 继承守护者的环境：总线指到不存在的地方，systemd-run 开不了 scope，原因是它自己的话。"""

    monkeypatch.setenv("DBUS_SESSION_BUS_ADDRESS", "unix:path=/nonexistent/bus")
    monkeypatch.setenv("XDG_RUNTIME_DIR", "/nonexistent")
    async with daemon() as hosted:
        state = await becomes(await hosted.client.get(await hosted.create()), lambda state: state["status"] != "starting")
        assert state["status"] == "failed", state
        assert state["error"].startswith("RuntimeError: systemd-run 开不了 scope："), state["error"]
        assert "bus" in state["error"], state["error"]


def _misread_once(monkeypatch: pytest.MonkeyPatch, read_as: Path) -> None:
    """kernel 那一侧的第一次读交回 ``read_as``，之后照真的读；守护者自己的总是真的（:ref:`会收进程的代码怎样测`）。"""

    real = systemd_scope._cgroup_of
    once = [read_as]
    monkeypatch.setattr(systemd_scope, "_cgroup_of", lambda pid: once.pop() if once and pid != os.getpid() else real(pid))


async def test_a_life_read_outside_its_own_scope_fails_and_is_never_killed_by_cgroup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, daemon: DaemonFactory
) -> None:
    """就绪以后读到的 cgroup 不是一个 scope：这一生以 failed 结束，不记下它。

    记下了，回收时的 cgroup.kill 收掉的就是守护者与它周围的一切。读数换成 tmp_path 下的假目录：守卫失守时 cgroup.kill 写进
    那里，不碰真的 cgroup。只换就绪时那一次，停下时照真的读，进程照常收掉。
    """

    read_as = tmp_path / "app.slice"
    read_as.mkdir()
    _misread_once(monkeypatch, read_as)
    async with daemon() as hosted:
        identity = await hosted.create()
        state = await becomes(await hosted.client.get(identity), lambda state: state["status"] != "starting")
        assert state["status"] == "failed", state
        assert state["error"] == f"RuntimeError: kernel 没有进它自己的 scope：它在 {read_as}", state["error"]
    # scope 的描述是号与守护者的进程号：守护者就在这个测试进程里。
    await procfs.until(lambda: not procfs.scopes([procfs.label(identity, os.getpid())]), within=10)
    assert not (read_as / "cgroup.kill").exists()


@pytest.mark.parametrize(
    ("read_as", "its_own"),
    [("daemon.scope", False), ("app.slice", False), ("kernel.scope", True)],
    ids=["the-daemons-own-cgroup", "not-a-scope", "another-scope"],
)
def test_the_boundary_is_a_scope_other_than_the_daemons_own(read_as: str, its_own: bool, monkeypatch: pytest.MonkeyPatch) -> None:
    """两侧的读数都是假的：``boundary_of`` 只读、只交回一个值，这里没有进程，也没有人写 ``cgroup.kill``。"""

    life, own = Path("/fake") / read_as, Path("/fake/daemon.scope")
    kernel = os.getpid() + 1
    monkeypatch.setattr(systemd_scope, "_cgroup_of", {kernel: life, os.getpid(): own}.__getitem__)
    if its_own:
        assert systemd_scope.boundary_of(kernel) == systemd_scope.Scope(life)
    else:
        with pytest.raises(RuntimeError, match="没有进它自己的 scope"):
            systemd_scope.boundary_of(kernel)


@pytest.mark.integration
def test_misreading_the_kernel_never_lets_the_guard_hand_over_the_tests_own_scope(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """loommux#032：守护者在 kernel 启动途中收尾时，读到的是测试进程自己的 scope；换过读数以后守卫照样拒绝它。

    子进程与测试进程在同一个 cgroup 里，正对应还没搬进新 scope 的 kernel。只读：守卫失守时这里失败，不写 cgroup.kill。
    """

    _misread_once(monkeypatch, tmp_path / "app.slice")
    with subprocess.Popen(["sleep", "60"]) as unmoved:
        try:
            assert systemd_scope.settled(unmoved.pid) is None  # 换掉的那一次
            assert systemd_scope.settled(unmoved.pid) is None  # 真的读数，与真的“自己”比
        finally:
            unmoved.kill()


# systemd-run 与 systemd 握手的窗口在 start() 开始后的几毫秒到几十毫秒之间，随机器快慢移动；按 4 毫秒一档扫过去
# （loommux#004 的复现：窗口里被杀、没有立刻回收的 systemd-run，留下一个永远不收的空 scope）。
@pytest.mark.integration
@pytest.mark.parametrize("after", [step * 0.004 for step in range(16)], ids=lambda after: f"{after * 1000:.0f}ms")
async def test_a_life_stopped_while_starting_leaves_no_scope(after: float, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO)
    identity = f"early-{uuid.uuid4().hex[:12]}"
    # 套接字路径不能超过 108 字节：放在 /tmp 下，不放进 pytest 的长 tmp_path。
    sockets = Path(tempfile.mkdtemp(prefix="kw-early-"))
    process = KernelProcess(identity=identity, cwd=str(sockets), provisions=PROVISIONS, sockets=sockets)
    try:
        # 监督在拉起被取消以后，在屏蔽取消的作用域里停下进程（keeper/life/supervision.py 的 _tend）。
        with anyio.move_on_after(after):
            await process.start()
        with anyio.CancelScope(shield=True):
            await process.stop()
        await procfs.until(lambda: not procfs.scopes([procfs.label(identity, os.getpid())]), within=5)
        # 里面还没有谁有东西要收：不请它退出，也就不白等。停得太早、连进程都还没有的，没有这一条。
        assert [told["left"] for told in _endings(caplog)] in ([], [None])
    finally:
        _leave_no_scope(identity, sockets)


@pytest.mark.integration
async def test_stopping_a_life_whose_channels_just_started_leaves_no_spinning_thread(monkeypatch: pytest.MonkeyPatch) -> None:
    """loommux#007：jupyter_client 的心跳线程在 stop() 落在它第一次建 socket 途中时空转重建 socket，撞满 1023 个以线程异常退出。

    时序用确定的条件造：心跳线程第一次建 socket 慢 0.2 s，就绪一步停住、测试一看到它就取消，stop() 必然落在那 0.2 s 里。
    线程异常在 pytest 配置里升为错误，所以起了心跳通道就以它失败。
    """

    created = HBChannel._create_socket
    first = threading.Event()

    def slow_first(channel: HBChannel) -> None:
        created(channel)
        if not first.is_set():
            first.set()
            time.sleep(0.2)

    parked = anyio.Event()

    async def park(_process: KernelProcess) -> None:
        parked.set()
        await anyio.sleep_forever()

    monkeypatch.setattr(HBChannel, "_create_socket", slow_first)
    monkeypatch.setattr(KernelProcess, "_ready", park)
    identity = f"early-{uuid.uuid4().hex[:12]}"
    sockets = Path(tempfile.mkdtemp(prefix="kw-early-"))
    process = KernelProcess(identity=identity, cwd=str(sockets), provisions=PROVISIONS, sockets=sockets)
    try:
        async with anyio.create_task_group() as tasks:
            tasks.start_soon(process.start)
            with anyio.fail_after(30):
                await parked.wait()
            tasks.cancel_scope.cancel()
        with anyio.CancelScope(shield=True):
            await process.stop()
        assert not [thread for thread in threading.enumerate() if isinstance(thread, HBChannel)]
    finally:
        _leave_no_scope(identity, sockets)


def _leave_no_scope(identity: str, sockets: Path) -> None:
    """测试失败时不把空 scope 与套接字目录留在机器上。"""

    for scope in procfs.scopes([procfs.label(identity, os.getpid())]):
        subprocess.run(["systemctl", "--user", "stop", scope], check=False)
    shutil.rmtree(sockets, ignore_errors=True)


def _kill_leftovers(marks: Sequence[int]) -> None:
    """测试失败时不把睡着的进程留在机器上。"""

    for pid in procfs.marked(marks).values():
        with suppress(ProcessLookupError):
            os.kill(pid, signal.SIGKILL)


# 进程树按进程号与进程组收，在自己的进程世界里跑；scope 要真实的 systemd 用户实例，进不去。
@pytest.mark.parametrize("boundary", ["systemd_scope", pytest.param("process_tree", marks=pytest.mark.own_world)])
async def test_a_kernel_that_exits_by_itself_keeps_its_process_number_until_the_life_ends(daemon: DaemonFactory, boundary: str) -> None:
    # 只读退出码、不收尸：僵尸占着进程号，号就不会被别的进程用上；进程树按进程组号认成员，收早了会把别人的进程组当成这一生（:ref:`这一生的边界`）。
    async with daemon(boundary=boundary) as hosted:
        build = await hosted.kernel()
        pid = (await build.snapshot()).to_dict()["pid"]
        await build.submit("import os; os._exit(3)")
        await becomes(build, lambda state: state["status"] == "dead")
        assert _state(pid) == "Z"
        await build.recycle()
        await ended(build)
        await procfs.until(lambda: _state(pid) is None)


def _state(pid: int) -> str | None:
    """``/proc/<pid>/stat`` 里的进程状态（``Z`` 是僵尸）；进程号已经不在时为 None。"""

    try:
        return Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0]
    except OSError:
        return None
