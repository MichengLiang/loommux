"""守护者不在了，这一生自己收掉：守夜人等守护者退出，删掉这一生的目录，写 ``cgroup.kill``。

设计见 :ref:`守护者不在了，这一生自己收掉`。

起真实的守护进程与 kernel。守护进程被 SIGKILL 的那一条，现场照最难收的样子摆：一个 kernel 派生三个逃出进程组的进程
以后正执行一格，一个派生以后自己退出（dead），一个还在启动（开机文件睡 2 秒，守护进程死在这段时间里）。

证明的规格：:ref:`kernel 进程 <loommux 规格::kernel 进程>`、:ref:`收束与所有权`。
"""

import os
import signal
import subprocess
import sys
from collections.abc import Sequence
from contextlib import suppress
from pathlib import Path

import anyio
import httpx
import procfs
import pytest
from anyio.streams.buffered import BufferedByteReceiveStream
from becoming import becomes, ended
from cells import ran
from configs import config_dir
from hypermorph import PythonClient
from keepers import KernelFactory

import loommux
from loommux.contract.names import BOUNDARY_VARIABLE
from loommux.platforms.systemd_scope.keeper import SCOPE

# 秒数就是记号：每个进程睡一个不会与别人撞上的时长，测试按命令行认出它们（与 ``tests/keeper/life/test_process.py`` 的三种派生相同）。
_ESCAPE = """
import subprocess
subprocess.Popen(['sleep', '{0}'], start_new_session=True)
subprocess.Popen(['sh', '-c', 'sleep {1} & wait'], start_new_session=True)
subprocess.Popen(['sh', '-c', 'setsid sh -c "sleep {2} &" &'])
"""


def _wardens(life: Path) -> list[int]:
    """守着这一生的守夜人：命令行是 ``… warden.py <pidfd> <这一生的 cgroup> <目录>`` 的进程。"""

    return [pid for pid, argv in procfs.commands() if len(argv) >= 4 and argv[-4].endswith("warden.py") and argv[-2] == str(life)]


def _leave_nothing(marks: Sequence[int], names: Sequence[str]) -> None:
    """测试失败时不把进程与 scope 留在机器上。"""

    for pid in procfs.marked(marks).values():
        with suppress(ProcessLookupError):
            os.kill(pid, signal.SIGKILL)
    for scope in procfs.scopes(names):
        subprocess.run(["systemctl", "--user", "stop", scope], check=False)


@pytest.mark.integration
async def test_killing_the_daemon_leaves_no_life_behind(tmp_path: Path) -> None:
    busy, dead = (7341, 7342, 7343), (7351, 7352, 7353)
    # 三台 kernel 的 scope 标签：申请到号以后按守护进程的进程号填（procfs.label）；finally 收尾时用它。
    names: list[str] = []
    slow = tmp_path / "slow.py"
    slow.write_text("import time\ntime.sleep(2)\n")
    command = [sys.executable, "-m", "loommux", "serve", "--config", str(config_dir(tmp_path, startup=[slow])), "--announce"]
    home: Path | None = None
    try:
        async with await anyio.open_process(command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as server:
            assert server.stdout is not None
            with anyio.fail_after(30):
                address = (await BufferedByteReceiveStream(server.stdout).receive_until(b"\n", 200)).decode()
            # 回环地址直连：不读环境里的代理设置。
            async with httpx.AsyncClient(trust_env=False) as http, PythonClient.remote(address, client=http) as client:
                daemon = await client.get("daemon")
                identities = [await daemon.create(part, str(tmp_path)) for part in ("busy", "dead")]
                names.extend(procfs.label(identity, server.pid) for identity in identities)
                first, second = [await client.get(identity) for identity in identities]
                for kernel in (first, second):
                    await becomes(kernel, loommux.is_idle)
                home = Path((await ran(first, "print(get_ipython().history_manager.hist_file)")).output.strip()).parent
                await ran(first, _ESCAPE.format(*busy))
                await second.submit(_ESCAPE.format(*dead) + "\nimport time\ntime.sleep(0.5)\nimport os\nos._exit(3)")
                await becomes(second, lambda state: state["status"] == "dead")
                await first.submit("import time\ntime.sleep(300)")
                await becomes(first, lambda state: state["cell"]["status"] == "running")
                names.append(procfs.label(await daemon.create("starting", str(tmp_path)), server.pid))
            await procfs.until(lambda: len(procfs.scopes(names)) == 3 and set(procfs.marked(busy + dead)) == set(busy + dead))
            server.kill()
            await server.wait()
        await procfs.until(lambda: not procfs.marked(busy + dead))
        await procfs.until(lambda: not procfs.scopes(names))
        # 守护者的临时目录：最后一个守夜人删掉它。
        assert home is not None
        temp = home.parent
        await procfs.until(lambda: not temp.exists())
    finally:
        _leave_nothing(busy + dead, names)


# 听见 SIGTERM 只留个记号、不走的一个：记号在，就是请余下的停下已经说过，正等着它们。
_ASKED = """
import pathlib, signal, sys, time
signal.signal(signal.SIGTERM, lambda *_: pathlib.Path(sys.argv[1]).touch())
print('ready', flush=True)
while True:
    time.sleep(0.05)
"""


@pytest.mark.integration
async def test_a_daemon_killed_while_it_waits_for_the_rest_leaves_no_life_behind(tmp_path: Path) -> None:
    """kernel 已经走了，余下的还在，守护者这时被杀：收这一生的只剩守夜人，道别不能先把它请走。"""

    names: list[str] = []
    asked = tmp_path / "asked"
    command = [sys.executable, "-m", "loommux", "serve", "--config", str(config_dir(tmp_path)), "--announce"]
    stays = f"import subprocess, sys\nchild = subprocess.Popen([sys.executable, '-c', {_ASKED!r}, {str(asked)!r}], start_new_session=True, stdout=subprocess.PIPE)\nchild.stdout.readline(); print(child.pid)"
    try:
        async with await anyio.open_process(command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as server:
            assert server.stdout is not None
            with anyio.fail_after(30):
                address = (await BufferedByteReceiveStream(server.stdout).receive_until(b"\n", 200)).decode()
            # 回环地址直连：不读环境里的代理设置。
            async with httpx.AsyncClient(trust_env=False) as http, PythonClient.remote(address, client=http) as client:
                identity = await (await client.get("daemon")).create("build", str(tmp_path))
                names.append(procfs.label(identity, server.pid))
                build = await client.get(identity)
                await becomes(build, loommux.is_idle)
                child = int((await ran(build, stays)).output)
                await build.recycle()
                with anyio.fail_after(10):
                    while not asked.exists():  # noqa: ASYNC110 - 等的是另一个进程写下的文件；要赶在期限的那 1 秒里，比 procfs.until 看得勤
                        await anyio.sleep(0.005)
                server.kill()
            await server.wait()
        await procfs.until(lambda: not Path(f"/proc/{child}").exists() and not procfs.scopes(names))
    finally:
        # 它不听 SIGTERM，留着它，下面停 scope 要干等一分半。
        for pid, argv in procfs.commands():
            if str(asked) in argv:
                os.kill(pid, signal.SIGKILL)
        _leave_nothing((), names)


@pytest.mark.integration
@pytest.mark.parametrize("daemon", ["exited", "not the parent"])
async def test_a_kernel_whose_daemon_is_already_gone_reaps_its_life_at_once(tmp_path: Path, daemon: str) -> None:
    """守护者死在 kernel 启动期间：kernel 开机时 pidfd 打不开（进程不在），或父进程已经不是它（孤儿过继给了别人）。"""

    stand_in = None if daemon == "exited" else _stand_in()
    parent = procfs.exited_pid() if stand_in is None else stand_in.pid
    name = f"lifeline-{os.getpid()}-orphan"
    home = tmp_path / "daemon" / "life"
    home.mkdir(parents=True)
    command = [
        *SCOPE,
        f"--description=loommux {name}",
        *(sys.executable, "-m", "ipykernel_launcher", "-f", str(home / "kernel.json"), "--ext", "loommux.in_kernel.lifeline"),
    ]
    try:
        # 守护者是 JPY_PARENT_PID 说的那个进程；kernel 真正的父进程是这个测试。边界的名字由守护者写进环境，这里替它写。
        environment = {**os.environ, "JPY_PARENT_PID": str(parent), BOUNDARY_VARIABLE: "systemd_scope"}
        async with await anyio.open_process(command, env=environment) as kernel:
            with anyio.fail_after(30):
                code = await kernel.wait()
        assert code == -signal.SIGKILL, code
        await procfs.until(lambda: not procfs.scopes([name]))
        assert not home.parent.exists()
    finally:
        if stand_in is not None:
            _stop(stand_in)
        _leave_nothing((), [name])


def _stand_in() -> subprocess.Popen[bytes]:
    """一个活着、但不是 kernel 父进程的进程，冒充守护者。"""

    return subprocess.Popen(["sleep", "30"])


def _stop(process: subprocess.Popen[bytes]) -> None:
    process.kill()
    process.wait()


async def test_each_life_has_one_warden_and_it_goes_with_the_life(idle_kernel: KernelFactory) -> None:
    async with idle_kernel() as build:
        old = (await build.snapshot()).to_dict()
        old_life = procfs.cgroup(old["pid"])
        await procfs.until(lambda: len(_wardens(old_life)) == 1)
        await build.restart()
        restarted = await loommux.wait(
            build, lambda state: state["launch"] == old["launch"] + 1 and state["status"] == "idle", done_within=30
        )
        assert restarted.reason == "reached", restarted
        new_life = procfs.cgroup(restarted.state["pid"])
        await procfs.until(lambda: not _wardens(old_life))
        await procfs.until(lambda: len(_wardens(new_life)) == 1)
        await build.recycle()
        await ended(build)
        await procfs.until(lambda: not _wardens(new_life))
