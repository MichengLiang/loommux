"""以进程树为界托管一生：没有 systemd 用户实例的 Linux 上照样拉起、交格子、收得掉逃出进程组的后代。

配置里写的是 ``boundary = "process_tree"``。
见 :ref:`进程树在 Linux 上`、:ref:`用哪一种边界：部署的人说，serve 核对`。kernel 派生以秒数为记号的 ``sleep``（:func:`procfs.marked` 认它们）：
一个用新会话逃出进程组，一个在新会话里的 ``sh`` 下面。双重 fork 出去、当场过继走的那一种不在这里：它是进程树“不承诺的”。

证明的规格：:ref:`对象 daemon <loommux 规格::对象 daemon>`。
"""

import os
import signal
import subprocess
import sys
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
from keepers import DaemonFactory
from machines import without_systemd_user_instance

import loommux

# 两个记号：sleep 用新会话逃出进程组；sh 也在新会话里，sleep 是它的子进程。
_ESCAPE = """
import subprocess
subprocess.Popen(['sleep', '{0}'], start_new_session=True)
subprocess.Popen(['sh', '-c', 'sleep {1} & wait'], start_new_session=True)
"""


async def test_a_life_bounded_by_the_process_tree_runs_and_recycling_takes_what_escaped_its_group(daemon: DaemonFactory) -> None:
    marks = (7661, 7662)
    try:
        async with daemon(boundary="process_tree") as hosted:
            assert hosted.keeper.boundary == "process_tree"
            build = await hosted.kernel()
            told = await ran(build, "import os; print(os.environ['LOOMMUX_BOUNDARY'], os.getpid())")
            named, pid = told.output.split()
            assert named == "process_tree"
            # 守夜人是进程树在 Linux 上的那一份，argv 的倒数第二个是 kernel 的进程号。
            await procfs.until(lambda: _wardens(int(pid)) == 1)
            await ran(build, _ESCAPE.format(*marks))
            await procfs.until(lambda: len(procfs.marked(marks)) == len(marks))
            await build.recycle()
            await ended(build)
            await procfs.until(lambda: not procfs.marked(marks) and not _wardens(int(pid)))
            # 拉起不经 systemd-run：这一生没有 scope。
            assert not procfs.scopes([procfs.label("1", os.getpid())])
    finally:
        for left in procfs.marked(marks).values():
            with suppress(ProcessLookupError):
                os.kill(left, signal.SIGKILL)


@pytest.mark.integration
async def test_without_a_systemd_user_instance_serve_hosts_lives_by_the_process_tree_and_wardens_reap_them_when_it_is_killed(
    tmp_path: Path,
) -> None:
    """豆包那台机器上的情形：没有 systemd 用户实例，部署的人在配置里写 ``boundary = "process_tree"``；守护进程被 SIGKILL 时，每一生的守夜人收掉自己。"""

    marks = (7671, 7672)
    home = config_dir(tmp_path, boundary="process_tree")
    command = [sys.executable, "-m", "loommux", "serve", "--config", str(home), "--announce"]
    try:
        with without_systemd_user_instance() as environment:
            async with await anyio.open_process(command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=environment) as server:
                assert server.stdout is not None
                with anyio.fail_after(30):
                    address = (await BufferedByteReceiveStream(server.stdout).receive_until(b"\n", 200)).decode()
                # 回环地址直连：不读环境里的代理设置。
                async with httpx.AsyncClient(trust_env=False) as http, PythonClient.remote(address, client=http) as client:
                    daemon = await client.get("daemon")
                    assert (await daemon.snapshot())["boundary"] == "process_tree"
                    build = await client.get(await daemon.create("build", str(tmp_path)))
                    await becomes(build, loommux.is_idle)
                    pid = int((await ran(build, "import os; print(os.getpid())")).output)
                    life = Path((await ran(build, "print(get_ipython().history_manager.hist_file)")).output.strip()).parent
                    await ran(build, _ESCAPE.format(*marks))
                    await procfs.until(lambda: len(procfs.marked(marks)) == len(marks) and _wardens(pid) == 1)
                server.kill()
                await server.wait()
            await procfs.until(lambda: not procfs.marked(marks) and not Path(f"/proc/{pid}").exists() and not _wardens(pid))
            # 守护者的临时目录：最后一个守夜人删掉它。
            await procfs.until(lambda: not life.parent.exists())
    finally:
        for left in procfs.marked(marks).values():
            with suppress(ProcessLookupError):
                os.kill(left, signal.SIGKILL)


def _wardens(kernel: int) -> int:
    """守着这个 kernel 的、进程树在 Linux 上的守夜人有几个：命令行是 ``… process_tree/linux/warden.py <pidfd> <kernel> <目录>``。"""

    found = 0
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit():
            continue
        try:
            argv = [part.decode() for part in (entry / "cmdline").read_bytes().split(b"\0")[:-1]]
        except OSError:
            continue
        if len(argv) >= 4 and argv[-4].endswith("process_tree/linux/warden.py") and argv[-2] == str(kernel):
            found += 1
    return found
