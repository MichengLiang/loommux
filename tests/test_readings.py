"""看板的读数：这一生的 cgroup 的工作集；一台读不出，只淹这一台。

设计见 :ref:`看板：守护者去问，大家来看`与 :ref:`一台出错，只淹这一台`。

前三条起真实的守护者与 kernel。前两条只有 cgroup 这条边界数得到：过继给 init 的进程不在 kernel 的进程树里；kernel 自己退出以后，
那一生留下的进程还在它的 cgroup 里。第三条钉住口径：写文件留下的页缓存随时可以回收，不算这一份占的。
后几条是读不出的时候（loommux#031）。
"""

import logging
import signal
import subprocess
import sys
import time
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import aclosing, asynccontextmanager, contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import anyio
import httpx
import pytest
from anyio.streams.buffered import BufferedByteReceiveStream
from configs import config_dir
from hypermorph import ObjectHandle, PythonClient

import loommux
from loommux.keeper.readings import Life, rounds
from loommux.platforms.linux import keeper as linux

# 看板读一轮的间隔。
_ROUND_SECONDS = 0.1
# 等一行变成想要的样子：几轮就够，时限只防挂住。
_WAIT_SECONDS = 30


# 一份占内存的进程：分配 200 MB 并逐页写过（只分配不写，页不会真的落到内存里），然后睡着。
_HOG = """
import time
block = bytearray(200 << 20)
block[::4096] = bytes(len(block[::4096]))
time.sleep(600)
"""


@asynccontextmanager
async def _kernel(daemon: Any, tmp_path: Path) -> AsyncIterator[tuple[ObjectHandle[Any], ObjectHandle[Any]]]:
    """一个空闲的 kernel 与看板。守护者退出时收掉这一生，测试里起的进程随之不在（:ref:`一生一个 cgroup`）。

    见 :ref:`判据只取决于被测的树`。
    """

    (tmp_path / "hog.py").write_text(_HOG)
    # 看板一轮的间隔给短的：默认的 2 秒是给看的人的节奏，测试等的是“读到了”这个事实，不跟着它走。
    async with daemon(board_seconds=_ROUND_SECONDS) as hosted:
        yield await hosted.kernel(), await hosted.client.get("board")


async def _row(board: ObjectHandle[Any], until: Callable[[dict[str, Any]], bool]) -> dict[str, Any]:
    woke = await loommux.wait(board, lambda state: until(state["kernels"].get("1") or {}), timeout=_WAIT_SECONDS, silence=_WAIT_SECONDS)
    assert woke.reason == "reached", woke.state
    return woke.state["kernels"]["1"]


def _read(row: dict[str, Any]) -> bool:
    return row.get("memory_mib") is not None


async def _ran(build: ObjectHandle[Any], source: str) -> None:
    woke = await loommux.cell(build, source, timeout=30)
    assert woke.state["cell"]["status"] == "ok", woke


async def test_a_process_that_left_the_process_tree_still_counts(tmp_path: Path, daemon) -> None:
    """双重 fork：中间那个 shell 退出，占内存的进程过继给 init，kernel 的进程树里没有它，cgroup 里有。"""

    async with _kernel(daemon, tmp_path) as (build, board):
        before = (await _row(board, _read))["memory_mib"]
        await _ran(build, f"import subprocess\nsubprocess.Popen(['sh', '-c', 'setsid {sys.executable} hog.py &'])")
        await _row(board, lambda row: _read(row) and row["memory_mib"] >= before + 180)


async def test_a_dead_kernel_still_shows_what_its_life_left_behind(tmp_path: Path, daemon) -> None:
    """kernel 起一个逃出进程组的进程以后自己退出：dead 的那一生还在 cgroup 里，看板照样数着它，直到重启或回收。"""

    async with _kernel(daemon, tmp_path) as (build, board):
        before = (await _row(board, _read))["memory_mib"]
        await _ran(build, f"import subprocess\nsubprocess.Popen([{sys.executable!r}, 'hog.py'], start_new_session=True)")
        await _row(board, lambda row: _read(row) and row["memory_mib"] >= before + 180)
        await build.submit("import os\nos._exit(3)")
        dead = await _row(board, lambda row: row.get("status") == "dead")
        # 死后的那一轮读数：读到的时刻晚于看板看到它死。
        after = await _row(board, lambda row: _read(row) and (dead["at"] is None or row["at"] > dead["at"]))
        # kernel 自己的那份随它退出没了，剩下的是它留下的那个进程。
        assert after["memory_mib"] >= 180, after


async def test_page_cache_from_writing_a_file_does_not_count(tmp_path: Path, daemon) -> None:
    """写一个 200 MB 的文件：memory.current 涨 200 MB，工作集不涨（不活跃的文件页随时可以回收）。"""

    async with _kernel(daemon, tmp_path) as (build, board):
        before = await _row(board, _read)
        await _ran(build, "with open('cache', 'wb') as file:\n    for _ in range(200):\n        file.write(bytes(1 << 20))")
        settled = await _row(board, lambda row: _read(row) and row["at"] > before["at"])
        settled = await _row(board, lambda row: _read(row) and row["at"] > settled["at"])
        assert settled["memory_mib"] < before["memory_mib"] + 100, (before, settled)


@dataclass(eq=False)
class _Answers:
    """一生的边界的替身：每一轮照单子答一句，是异常就抛；单子说完以后一直答最后一句。"""

    said: list[tuple[int, int] | Exception | None]

    def reap(self) -> None: ...

    def usage(self) -> tuple[int, int] | None:
        answer = self.said.pop(0) if len(self.said) > 1 else self.said[0]
        if isinstance(answer, Exception):
            raise answer
        return answer


async def test_a_kernel_that_cannot_be_read_misses_the_round_and_the_others_go_on(caplog: pytest.LogCaptureFixture) -> None:
    """一台的读法抛异常，这一轮只少它一台；一直读不出只写一条，读出来过再坏才再写。异常是哪一种不问。"""

    fine = (50 << 20, 1000)
    broken = RuntimeError("读数坏了")
    lives = {
        "1": Life(1, _Answers([broken, broken, fine, OSError("又坏了"), None, broken, broken])),
        "2": Life(3, _Answers([fine])),
    }
    seen: list[set[str]] = []
    async with aclosing(rounds(lives, 0)) as source:
        async for taken in source:
            seen.append(set(taken.answers))
            assert taken.answers["2"]["memory_mib"] == 50
            if len(seen) == 7:
                break
    assert seen == [{"2"}, {"2"}, {"1", "2"}, {"2"}, {"2"}, {"2"}, {"2"}]
    told = [record for record in caplog.records if getattr(record, "event", None) == "kernel.unread"]
    assert [(record.levelno, record.fields) for record in told] == [(logging.WARNING, {"kernel": "1", "launch": 1})] * 3  # pyright: ignore[reportAttributeAccessIssue]
    assert [str(record.exc_info and record.exc_info[1]) for record in told] == ["读数坏了", "又坏了", "读数坏了"]


@contextmanager
def _scope() -> Iterator[tuple[linux.Scope, Callable[[], None]]]:
    """一个真的 scope，里面只有一个睡着的进程；交回它与“收走它”：进程死了，systemd 随后收走目录。"""

    with subprocess.Popen([*linux.SCOPE, "sleep", "60"]) as sleeper:

        def collect() -> None:
            sleeper.kill()
            sleeper.wait()
            # 在同步的读写中间等 systemd 收走目录，没有可以等的事件。
            _until(lambda: not scope.directory.exists())

        try:
            _until(lambda: linux.settled(sleeper.pid) is not None)
            scope = linux.boundary_of(sleeper.pid)
            yield scope, collect
        finally:
            sleeper.kill()


def _until(check: Callable[[], bool]) -> None:
    deadline = time.monotonic() + 20
    while not check():
        assert time.monotonic() < deadline
        time.sleep(0.01)


@pytest.mark.integration
def test_a_scope_collected_between_opening_and_reading_counts_as_gone(monkeypatch: pytest.MonkeyPatch) -> None:
    """打开以后 scope 才被收走，读与写报的是 ENODEV，不是 FileNotFoundError：都是“已经收走了”。"""

    with _scope() as (scope, collect):

        def read_late(path: Path) -> str:
            with path.open() as file:
                collect()
                return file.read()

        monkeypatch.setattr(Path, "read_text", read_late)
        assert scope.usage() is None
    with _scope() as (scope, collect):

        def write_late(path: Path, text: str) -> None:
            with path.open("w") as file:
                collect()
                file.write(text)

        monkeypatch.undo()
        monkeypatch.setattr(Path, "write_text", write_late)
        scope.reap()


def test_other_failures_of_the_cgroup_files_are_not_taken_for_gone(tmp_path: Path) -> None:
    for file in ("memory.current", "cgroup.kill"):
        (tmp_path / file).mkdir()
    with pytest.raises(IsADirectoryError):
        linux.Scope(tmp_path).usage()
    with pytest.raises(IsADirectoryError):
        linux.Scope(tmp_path).reap()


# loommux serve，只是每一台的用量都读不出。
_UNREADABLE = """
import sys
from loommux.cli import main
from loommux.platforms.linux import keeper
def usage(self): raise RuntimeError("读数坏了")
keeper.Scope.usage = usage
sys.exit(main(sys.argv[1:]))
"""


@pytest.mark.integration
async def test_a_daemon_that_cannot_read_its_kernels_still_works_and_stops_on_request(tmp_path: Path) -> None:
    """看板的来源不因一台坏掉：kernel 照常干活，守护者照请求停下、以 0 退出（原来以 1 退出，写成 crash）。"""

    command = [sys.executable, "-c", _UNREADABLE, "serve", "--config", str(config_dir(tmp_path)), "--announce"]
    async with await anyio.open_process(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as server:
        assert server.stdout is not None and server.stderr is not None
        errors = BufferedByteReceiveStream(server.stderr)
        try:
            with anyio.fail_after(50):
                address = (await BufferedByteReceiveStream(server.stdout).receive_until(b"\n", 200)).decode()
                async with httpx.AsyncClient(trust_env=False) as http, PythonClient.remote(address, client=http) as client:
                    build = await client.get(await (await client.get("daemon")).create("build"))
                    assert (await loommux.wait(build, loommux.is_idle, timeout=40)).reason == "reached"
                    said = (await errors.receive_until(b"kernel.unread", 1 << 20)).decode()
                    assert (await loommux.cell(build, "print(6 * 7)", timeout=20)).output == "42\n"
        finally:
            if server.returncode is None:
                server.send_signal(signal.SIGINT)
            with anyio.fail_after(30):
                code = await server.wait()
        said += "".join([chunk.decode(errors="replace") async for chunk in errors])
    assert code == 0 and " crash " not in said, said
