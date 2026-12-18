"""装好的 loommux 托管一生：拉起、交格子、工作目录、看板、中断只打前台、重启、回收，守护者停下或被杀时这一生随之收掉。

loommux#029 的“修复要守住的”里 macOS 那一条，逐项在这里真跑。用的是装好的 wheel：命令行 ``loommux`` 与这个解释器在同一个环境里
（CI：``.github/workflows/ci.yml``）。配置在旁边的 ``pytest.ini``（只在 macOS 上点名跑）。见 :ref:`macOS 的译本`。

kernel 里的格子派生带记号的 ``sleep``：一个留在 kernel 的进程组里，一个用新会话逃出进程组。收没收掉看它们还在不在。
"""

import json
import os
import signal
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import psutil
import pytest
from processes import leave_nothing, marked, until

LOOMMUX = str(Path(sys.executable).with_name("loommux"))


class Daemon:
    """一台 ``loommux serve``：配置目录在 ``root`` 下，端口 0，日志不落盘；命令行经 ``--url`` 连它。"""

    def __init__(self, root: Path) -> None:
        home = root / ".loommux"
        (home / "startup").mkdir(parents=True)
        (home / "config.py").write_text("port = 0\nlog_dir = None\n", encoding="utf-8")
        self.root = root
        # 装好的程序只认这个环境：在 loommux 的 kernel 里起测试时，那一台的地址与名字不带过去。
        self.environment = {name: value for name, value in os.environ.items() if not name.startswith("LOOMMUX_") and name != "VIRTUAL_ENV"}
        self.errors = root / "serve.stderr"
        with self.errors.open("w") as stderr:
            self.process = subprocess.Popen(
                [LOOMMUX, "serve", "--config", str(home), "--announce"],
                stdout=subprocess.PIPE,
                stderr=stderr,
                text=True,
                cwd=root,
                env=self.environment,
            )
        assert self.process.stdout is not None
        self.url = self.process.stdout.readline().strip()
        assert self.url, self.errors.read_text()

    def run(self, *arguments: str, stdin: str | None = None) -> str:
        done = subprocess.run(
            [LOOMMUX, "--url", self.url, *arguments],
            input=stdin,
            capture_output=True,
            text=True,
            timeout=50,
            cwd=self.root,
            env=self.environment,
        )
        assert done.returncode == 0, (arguments, done.stdout, done.stderr, self.errors.read_text())
        return done.stdout

    def kernel(self, description: str) -> str:
        """申请一个 kernel、等它空闲，交回守护者发的号。"""

        name = json.loads(self.run("daemon", "create", "--description", description))["value"]
        assert self.run("wait", name, "--done-within", "45", "--longest-quiet", "45") == "kernel 空闲，这一生还没交过格子\n"
        return name

    def state(self, name: str) -> dict:
        return json.loads(self.run("kernel", name, "snapshot"))["state"]

    def cell(self, name: str, source: str) -> list[str]:
        """交一格、等它结束，交回输出的行（醒来那一页的第一行是元信息）。"""

        return self.run("cell", name, "--done-within", "45", "--longest-quiet", "45", stdin=source).splitlines()[1:]

    def spawn(self, name: str, marks: tuple[str, str]) -> None:
        """在 kernel 里派生两个带记号的 sleep：一个在进程组里，一个用新会话逃出进程组。"""

        source = (
            "import subprocess\n"
            f"kept = [subprocess.Popen(['sleep', {marks[0]!r}]), subprocess.Popen(['sleep', {marks[1]!r}], start_new_session=True)]\n"
        )
        assert self.cell(name, source) == []
        until(lambda: len(marked(marks)) == 2)

    def stop(self) -> int:
        self.process.send_signal(signal.SIGINT)
        return self.process.wait(timeout=50)


@pytest.fixture(scope="module")
def daemon(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Daemon]:
    serving = Daemon(tmp_path_factory.mktemp("serve"))
    try:
        yield serving
    finally:
        if serving.process.poll() is None:
            assert serving.stop() == 0


def _warden(kernel: int) -> tuple[psutil.Process, Path]:
    """kernel 开机时起的守夜人，与它守着的这一生的目录（命令行最后一个参数）。"""

    found = [child for child in psutil.Process(kernel).children() if any(part.endswith("warden.py") for part in child.cmdline())]
    assert len(found) == 1, found
    return found[0], Path(found[0].cmdline()[-1])


def test_a_cell_runs_where_the_kernel_works_and_the_board_reads_it(daemon: Daemon, tmp_path: Path) -> None:
    cells = daemon.kernel("cells")
    assert daemon.cell(cells, "print(6 * 7)\n") == ["42"]
    daemon.cell(cells, f"import os\nos.chdir({str(tmp_path)!r})\n")
    assert daemon.state(cells)["cwd"] == os.path.realpath(tmp_path)

    def read() -> bool:
        row = json.loads(daemon.run("board", "snapshot"))["state"]["kernels"][cells]
        return row["memory_mib"] is not None and row["memory_mib"] > 0 and row["cpu_percent"] is not None

    until(read, seconds=30)


def test_an_interrupt_stops_the_foreground_cell_and_nothing_else(daemon: Daemon) -> None:
    marks = ("7611", "7612")
    interrupted = daemon.kernel("interrupted")
    kernel = daemon.state(interrupted)["pid"]
    try:
        daemon.spawn(interrupted, marks)
        daemon.run("kernel", interrupted, "submit", "--source", "import time\ntime.sleep(40)\n")
        until(lambda: daemon.state(interrupted)["cell"]["status"] == "running")
        daemon.run("kernel", interrupted, "interrupt")
        page = daemon.run("wait", interrupted, "--done-within", "30", "--longest-quiet", "30")
        assert "KeyboardInterrupt" in page, page
        # 中断只发给 kernel 这一个进程：它派生的进程照常活着。
        assert len(marked(marks)) == 2
        assert daemon.state(interrupted)["pid"] == kernel
    finally:
        leave_nothing(marks)


def test_a_restart_takes_the_old_life_with_it(daemon: Daemon) -> None:
    marks = ("7621", "7622")
    restarted = daemon.kernel("restarted")
    old = daemon.state(restarted)["pid"]
    try:
        daemon.spawn(restarted, marks)
        daemon.run("kernel", restarted, "restart")
        assert daemon.run("wait", restarted, "--done-within", "45", "--longest-quiet", "45") == "kernel 空闲，这一生还没交过格子\n"
        assert daemon.state(restarted)["pid"] != old
        until(lambda: not marked(marks) and not psutil.pid_exists(old))
    finally:
        leave_nothing(marks)


def test_a_recycle_leaves_nothing_of_the_life(daemon: Daemon) -> None:
    marks = ("7631", "7632")
    recycled = daemon.kernel("recycled")
    kernel = daemon.state(recycled)["pid"]
    try:
        daemon.spawn(recycled, marks)
        warden, _ = _warden(kernel)
        daemon.run("kernel", recycled, "recycle")
        until(lambda: not marked(marks) and not psutil.pid_exists(kernel) and not warden.is_running())
    finally:
        leave_nothing(marks)


def test_stopping_the_keeper_takes_every_life(tmp_path: Path) -> None:
    marks = ("7641", "7642")
    serving = Daemon(tmp_path)
    try:
        stopped = serving.kernel("stopped")
        kernel = serving.state(stopped)["pid"]
        serving.spawn(stopped, marks)
        assert serving.stop() == 0
        until(lambda: not marked(marks) and not psutil.pid_exists(kernel))
    finally:
        leave_nothing(marks, serving.process)


def test_when_the_keeper_is_killed_the_warden_reaps_the_life(tmp_path: Path) -> None:
    marks = ("7651", "7652")
    serving = Daemon(tmp_path)
    try:
        orphaned = serving.kernel("orphaned")
        kernel = serving.state(orphaned)["pid"]
        serving.spawn(orphaned, marks)
        warden, home = _warden(kernel)
        assert home.is_dir()
        serving.process.kill()
        serving.process.wait(timeout=10)
        until(lambda: not marked(marks) and not psutil.pid_exists(kernel) and not warden.is_running() and not home.exists())
    finally:
        leave_nothing(marks, serving.process)
