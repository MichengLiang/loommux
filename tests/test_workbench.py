"""在 IPython 里托管守护者：Hypermorph 的 Workbench 进入 ``kernel_wait.daemon``（docs/how-to/host.rst）。

README 主打的就是这条路；原先只有旅程走到它（docs/explanation/testing.rst 的“门禁”）。Workbench 在自己的线程里跑事件循环，
守护者在那里领 kernel（经 systemd-run 起子进程），所以这是集成测试。
"""

from functools import partial
from pathlib import Path

import procfs
import pytest
from hypermorph import Workbench

import kernel_wait


@pytest.mark.integration
async def test_a_workbench_hosts_the_daemon_and_closing_it_takes_its_kernels(tmp_path: Path) -> None:
    bench = await Workbench.start()
    try:
        await bench.enter(partial(kernel_wait.daemon))
        daemon = await bench.client.get("daemon")
        await daemon.create("build", cwd=str(tmp_path))
        build = await bench.client.get("build")
        assert (await kernel_wait.wait(build, kernel_wait.is_idle, timeout=30)).reason == "reached"
        woke = await kernel_wait.cell(build, "print(6 * 7)", timeout=20)
        assert woke.reason == "reached" and woke.output == "42\n", woke
        pid = (await build.snapshot()).to_dict()["pid"]
    finally:
        await bench.aclose()
    # 关掉工作台就是关掉守护者：它领的 kernel 随之收掉（进程不在，或只剩等父进程收的僵尸）。
    await procfs.until(lambda: not Path(f"/proc/{pid}").exists() or _zombie(pid))


def _zombie(pid: int) -> bool:
    try:
        return Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0] == "Z"
    except OSError:
        return True
