"""一生一个 cgroup：kernel 派生的进程，逃出进程组的也在这一生结束时收掉。

设计见 docs/explanation/design.rst 的“一生一个 cgroup”。

起真实的守护者与 kernel。每条测试让 kernel 用三种方式派生进程：新会话里的进程、开发服务器式（新会话里的进程再派生）、
setsid 双重 fork 以后过继给 init。它们都逃出了 kernel 的进程组，从前回收以后都还活着。
"""

import os
import shutil
import signal
import subprocess
import tempfile
import uuid
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from typing import Any

import anyio
import pytest
from hypermorph import ObjectHandle, PythonClient, Runtime

import kernel_wait
from kernel_wait.application import Daemon
from kernel_wait.process import KernelProcess

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


def nobody_stops() -> None:
    pass


# 秒数就是记号：三个进程各睡一个不会与别人撞上的时长，测试按命令行认出它们。
_ESCAPE = """
import subprocess
subprocess.Popen(['sleep', '{0}'], start_new_session=True)
subprocess.Popen(['sh', '-c', 'sleep {1} & wait'], start_new_session=True)
subprocess.Popen(['sh', '-c', 'setsid sh -c "sleep {2} &" &'])
"""


def _marked(marks: Sequence[int]) -> dict[int, int]:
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


def _sleepers(marks: Sequence[int]) -> set[int]:
    return set(_marked(marks))


async def _until(check: Any, *, within: float = 10) -> None:
    with anyio.fail_after(within):
        # 等的是 /proc 与 /sys/fs/cgroup 上的外部状态（进程出现、scope 被 systemd 删掉），没有可以等的事件，只能隔一会儿看一眼。
        while not check():  # noqa: ASYNC110
            await anyio.sleep(0.05)


def _cgroup(pid: int) -> Path:
    return Path("/sys/fs/cgroup" + Path(f"/proc/{pid}/cgroup").read_text().split("::", 1)[1].strip())


def _scopes(name: str) -> list[str]:
    """systemd 用户实例里描述是 ``kernel-wait <名字>`` 的 scope。"""

    listed = subprocess.run(
        ["systemctl", "--user", "list-units", "--type=scope", "--all", "--no-legend", "--plain"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    return [line.split()[0] for line in listed.splitlines() if " ".join(line.split()[4:]) == f"kernel-wait {name}"]


@asynccontextmanager
async def _keeper(tmp_path: Path) -> AsyncIterator[tuple[Runtime, Daemon, ObjectHandle[Any]]]:
    async with Runtime() as runtime, kernel_wait.daemon(runtime, nobody_stops) as keeper, PythonClient.local(runtime) as client:
        await runtime.submit(keeper.create, "build", str(tmp_path))
        build = await client.get("build")
        assert (await kernel_wait.wait(build, kernel_wait.is_idle, timeout=30)).reason == "reached"
        yield runtime, keeper, build


async def _escape(build: ObjectHandle[Any], marks: Sequence[int]) -> None:
    woke = await kernel_wait.cell(build, _ESCAPE.format(*marks), timeout=30)
    assert woke.state["cell"]["status"] == "ok", woke
    await _until(lambda: _sleepers(marks) == set(marks))


async def test_recycling_a_kernel_reaps_every_process_it_spawned(tmp_path: Path) -> None:
    marks = (7301, 7302, 7303)
    try:
        async with _keeper(tmp_path) as (_, _, build):
            await _escape(build, marks)
            life = _cgroup((await build.snapshot()).to_dict()["pid"])
            await build.recycle()
            assert (await kernel_wait.wait(build, lambda state: False, timeout=30)).reason == "ended"
            await _until(lambda: not _sleepers(marks))
            await _until(lambda: not life.exists())
    finally:
        _kill_leftovers(marks)


async def test_a_restart_reaps_what_the_old_life_spawned(tmp_path: Path) -> None:
    marks = (7311, 7312, 7313)
    try:
        async with _keeper(tmp_path) as (_, _, build):
            await _escape(build, marks)
            old = (await build.snapshot()).to_dict()
            old_life = _cgroup(old["pid"])
            await build.restart()
            restarted = await kernel_wait.wait(
                build, lambda state: state["launch"] == old["launch"] + 1 and state["status"] == "idle", timeout=30
            )
            assert restarted.reason == "reached", restarted
            await _until(lambda: not _sleepers(marks))
            assert _cgroup(restarted.state["pid"]) != old_life
            await _until(lambda: not old_life.exists())
    finally:
        _kill_leftovers(marks)


async def test_the_daemon_leaving_reaps_every_kernel_life(tmp_path: Path) -> None:
    marks = (7321, 7322, 7323)
    try:
        async with _keeper(tmp_path) as (_, _, build):
            await _escape(build, marks)
            life = _cgroup((await build.snapshot()).to_dict()["pid"])
        await _until(lambda: not _sleepers(marks))
        await _until(lambda: not life.exists())
    finally:
        _kill_leftovers(marks)


async def test_without_the_user_manager_the_kernel_says_what_systemd_run_said(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """kernel 继承守护者的环境：总线指到不存在的地方，systemd-run 开不了 scope，原因是它自己的话。"""

    monkeypatch.setenv("DBUS_SESSION_BUS_ADDRESS", "unix:path=/nonexistent/bus")
    monkeypatch.setenv("XDG_RUNTIME_DIR", "/nonexistent")
    async with Runtime() as runtime, kernel_wait.daemon(runtime, nobody_stops) as keeper, PythonClient.local(runtime) as client:
        await runtime.submit(keeper.create, "build", str(tmp_path))
        build = await client.get("build")
        woke = await kernel_wait.wait(build, lambda state: state["status"] != "starting", timeout=30)
        assert woke.state["status"] == "failed", woke.state
        assert woke.state["error"].startswith("RuntimeError: systemd-run 开不了 scope："), woke.state["error"]
        assert "bus" in woke.state["error"], woke.state["error"]


# systemd-run 与 systemd 握手的窗口在 start() 开始后的几毫秒到几十毫秒之间，随机器快慢移动；按 4 毫秒一档扫过去
# （kernel-wait#004 的复现：窗口里被杀、没有立刻回收的 systemd-run，留下一个永远不收的空 scope）。
@pytest.mark.parametrize("after", [step * 0.004 for step in range(16)], ids=lambda after: f"{after * 1000:.0f}ms")
async def test_a_life_stopped_while_starting_leaves_no_scope(after: float) -> None:
    name = f"early-{uuid.uuid4().hex[:12]}"
    # 套接字路径不能超过 108 字节：放在 /tmp 下，不放进 pytest 的长 tmp_path。
    sockets = Path(tempfile.mkdtemp(prefix="kw-early-"))
    process = KernelProcess(name=name, cwd=str(sockets), startup=(), url=None, sockets=sockets)
    try:
        # 监督在拉起被取消以后，在屏蔽取消的作用域里停下进程（application.py 的 _supervise）。
        with anyio.move_on_after(after):
            await process.start()
        with anyio.CancelScope(shield=True):
            await process.stop()
        await _until(lambda: not _scopes(name), within=5)
    finally:
        _leave_no_scope(name, sockets)


def _leave_no_scope(name: str, sockets: Path) -> None:
    """测试失败时不把空 scope 与套接字目录留在机器上。"""

    for scope in _scopes(name):
        subprocess.run(["systemctl", "--user", "stop", scope], check=False)
    shutil.rmtree(sockets, ignore_errors=True)


def _kill_leftovers(marks: Sequence[int]) -> None:
    """测试失败时不把睡着的进程留在机器上。"""

    for pid in _marked(marks).values():
        with suppress(ProcessLookupError):
            os.kill(pid, signal.SIGKILL)
