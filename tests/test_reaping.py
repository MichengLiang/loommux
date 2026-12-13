"""一生一个 cgroup：kernel 派生的进程，逃出进程组的也在这一生结束时收掉。

设计见 :ref:`一生一个 cgroup`。

起真实的守护者与 kernel。每条测试让 kernel 用三种方式派生进程：新会话里的进程、开发服务器式（新会话里的进程再派生）、
setsid 双重 fork 以后过继给 init。它们都逃出了 kernel 的进程组，从前回收以后都还活着。

证明的规格：:ref:`进程状态 <kernel 对象::进程状态>`、:ref:`kernel 进程 <loommux 规格::kernel 进程>`、:ref:`收束与所有权`。
"""

import os
import shutil
import signal
import subprocess
import tempfile
import threading
import time
import uuid
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from typing import Any

import anyio
import procfs
import pytest
from hypermorph import ObjectHandle, PythonClient, Runtime
from jupyter_client.channels import HBChannel
from keepers import nobody_stops

import loommux
from loommux.keeper.daemon_object import Daemon
from loommux.keeper.process import KernelProcess
from loommux.platforms.linux import keeper as linux

# 秒数就是记号：三个进程各睡一个不会与别人撞上的时长，测试按命令行认出它们。
_ESCAPE = """
import subprocess
subprocess.Popen(['sleep', '{0}'], start_new_session=True)
subprocess.Popen(['sh', '-c', 'sleep {1} & wait'], start_new_session=True)
subprocess.Popen(['sh', '-c', 'setsid sh -c "sleep {2} &" &'])
"""


def _sleepers(marks: Sequence[int]) -> set[int]:
    return set(procfs.marked(marks))


@asynccontextmanager
async def _keeper(daemon: Any) -> AsyncIterator[tuple[Runtime, Daemon, ObjectHandle[Any]]]:
    async with daemon() as hosted:
        yield hosted.runtime, hosted.keeper, await hosted.kernel()


async def _escape(build: ObjectHandle[Any], marks: Sequence[int]) -> None:
    woke = await loommux.cell(build, _ESCAPE.format(*marks), timeout=30)
    assert woke.state["cell"]["status"] == "ok", woke
    await procfs.until(lambda: _sleepers(marks) == set(marks))


async def test_recycling_a_kernel_reaps_every_process_it_spawned(daemon) -> None:
    marks = (7301, 7302, 7303)
    try:
        async with _keeper(daemon) as (_, _, build):
            await _escape(build, marks)
            life = procfs.cgroup((await build.snapshot()).to_dict()["pid"])
            await build.recycle()
            assert (await loommux.wait(build, lambda state: False, timeout=30)).reason == "ended"
            await procfs.until(lambda: not _sleepers(marks))
            await procfs.until(lambda: not life.exists())
    finally:
        _kill_leftovers(marks)


async def test_a_restart_reaps_what_the_old_life_spawned(daemon) -> None:
    marks = (7311, 7312, 7313)
    try:
        async with _keeper(daemon) as (_, _, build):
            await _escape(build, marks)
            old = (await build.snapshot()).to_dict()
            old_life = procfs.cgroup(old["pid"])
            await build.restart()
            restarted = await loommux.wait(
                build, lambda state: state["launch"] == old["launch"] + 1 and state["status"] == "idle", timeout=30
            )
            assert restarted.reason == "reached", restarted
            await procfs.until(lambda: not _sleepers(marks))
            assert procfs.cgroup(restarted.state["pid"]) != old_life
            await procfs.until(lambda: not old_life.exists())
    finally:
        _kill_leftovers(marks)


async def test_the_daemon_leaving_reaps_every_kernel_life(daemon) -> None:
    marks = (7321, 7322, 7323)
    try:
        async with _keeper(daemon) as (_, _, build):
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
                assert (await loommux.wait(build, loommux.is_idle, timeout=30)).reason == "reached"
                said = await loommux.cell(build, "print(get_ipython().history_manager.hist_file)", timeout=30)
                history = anyio.Path(said.output.strip())
                directory = history.parent.parent
                assert await history.exists() and directory.name.startswith("loommux")

                async def watch() -> None:
                    woke.append(await loommux.wait(build, lambda state: False, timeout=60, silence=60))

                tasks.start_soon(watch)
                await anyio.wait_all_tasks_blocked()
        assert [wakeup.reason for wakeup in woke] == ["ended"]
    assert not await history.exists()
    assert not await directory.exists()


async def test_without_the_user_manager_the_kernel_says_what_systemd_run_said(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, daemon
) -> None:
    """kernel 继承守护者的环境：总线指到不存在的地方，systemd-run 开不了 scope，原因是它自己的话。"""

    monkeypatch.setenv("DBUS_SESSION_BUS_ADDRESS", "unix:path=/nonexistent/bus")
    monkeypatch.setenv("XDG_RUNTIME_DIR", "/nonexistent")
    async with daemon() as hosted:
        build = await hosted.client.get((await hosted.runtime.submit(hosted.keeper.create, "build", str(tmp_path))).value)
        woke = await loommux.wait(build, lambda state: state["status"] != "starting", timeout=30)
        assert woke.state["status"] == "failed", woke.state
        assert woke.state["error"].startswith("RuntimeError: systemd-run 开不了 scope："), woke.state["error"]
        assert "bus" in woke.state["error"], woke.state["error"]


def _misread_once(monkeypatch: pytest.MonkeyPatch, read_as: Path) -> None:
    """kernel 那一侧的第一次读交回 ``read_as``，之后照真的读；守护者自己的总是真的（:ref:`会收进程的代码怎样测`）。"""

    real = linux._cgroup_of
    once = [read_as]
    monkeypatch.setattr(linux, "_cgroup_of", lambda pid: once.pop() if once and pid != os.getpid() else real(pid))


async def test_a_life_read_outside_its_own_scope_fails_and_is_never_killed_by_cgroup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, daemon
) -> None:
    """就绪以后读到的 cgroup 不是一个 scope：这一生以 failed 结束，不记下它。

    记下了，回收时的 cgroup.kill 收掉的就是守护者与它周围的一切。读数换成 tmp_path 下的假目录：守卫失守时 cgroup.kill 写进
    那里，不碰真的 cgroup。只换就绪时那一次，停下时照真的读，进程照常收掉。
    """

    read_as = tmp_path / "app.slice"
    read_as.mkdir()
    _misread_once(monkeypatch, read_as)
    async with daemon() as hosted:
        identity = (await hosted.runtime.submit(hosted.keeper.create, "misread", str(tmp_path))).value
        handle = await hosted.client.get(identity)
        woke = await loommux.wait(handle, lambda state: state["status"] != "starting", timeout=30)
        assert woke.state["status"] == "failed", woke.state
        assert woke.state["error"] == f"RuntimeError: kernel 没有进它自己的 scope：它在 {read_as}", woke.state["error"]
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
    monkeypatch.setattr(linux, "_cgroup_of", {kernel: life, os.getpid(): own}.__getitem__)
    if its_own:
        assert linux.boundary_of(kernel) == linux.Scope(life)
    else:
        with pytest.raises(RuntimeError, match="没有进它自己的 scope"):
            linux.boundary_of(kernel)


@pytest.mark.integration
def test_misreading_the_kernel_never_lets_the_guard_hand_over_the_tests_own_scope(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """loommux#032：守护者在 kernel 启动途中收尾时，读到的是测试进程自己的 scope；换过读数以后守卫照样拒绝它。

    子进程与测试进程在同一个 cgroup 里，正对应还没搬进新 scope 的 kernel。只读：守卫失守时这里失败，不写 cgroup.kill。
    """

    _misread_once(monkeypatch, tmp_path / "app.slice")
    with subprocess.Popen(["sleep", "60"]) as unmoved:
        try:
            assert linux.settled(unmoved.pid) is None  # 换掉的那一次
            assert linux.settled(unmoved.pid) is None  # 真的读数，与真的“自己”比
        finally:
            unmoved.kill()


# systemd-run 与 systemd 握手的窗口在 start() 开始后的几毫秒到几十毫秒之间，随机器快慢移动；按 4 毫秒一档扫过去
# （loommux#004 的复现：窗口里被杀、没有立刻回收的 systemd-run，留下一个永远不收的空 scope）。
@pytest.mark.integration
@pytest.mark.parametrize("after", [step * 0.004 for step in range(16)], ids=lambda after: f"{after * 1000:.0f}ms")
async def test_a_life_stopped_while_starting_leaves_no_scope(after: float) -> None:
    identity = f"early-{uuid.uuid4().hex[:12]}"
    # 套接字路径不能超过 108 字节：放在 /tmp 下，不放进 pytest 的长 tmp_path。
    sockets = Path(tempfile.mkdtemp(prefix="kw-early-"))
    process = KernelProcess(identity=identity, cwd=str(sockets), startup=(), url=None, sockets=sockets)
    try:
        # 监督在拉起被取消以后，在屏蔽取消的作用域里停下进程（keeper/supervision.py 的 _tend）。
        with anyio.move_on_after(after):
            await process.start()
        with anyio.CancelScope(shield=True):
            await process.stop()
        await procfs.until(lambda: not procfs.scopes([procfs.label(identity, os.getpid())]), within=5)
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
    process = KernelProcess(identity=identity, cwd=str(sockets), startup=(), url=None, sockets=sockets)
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
