"""看板的读数：这一生的 cgroup 的工作集。起真实的守护者与 kernel。

设计见 docs/explanation/design.rst 的“看板：守护者去问，大家来看”。

前两条只有 cgroup 这条边界数得到：过继给 init 的进程不在 kernel 的进程树里；kernel 自己退出以后，那一生留下的进程还在
它的 cgroup 里。第三条钉住口径：写文件留下的页缓存随时可以回收，不算这一份占的。
"""

import sys
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import pytest
from hypermorph import ObjectHandle, PythonClient, Runtime

import kernel_wait

pytestmark = pytest.mark.anyio

# 一份占内存的进程：分配 200 MB 并逐页写过（只分配不写，页不会真的落到内存里），然后睡着。
_HOG = """
import time
block = bytearray(200 << 20)
block[::4096] = bytes(len(block[::4096]))
time.sleep(600)
"""


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


def nobody_stops() -> None:
    pass


@asynccontextmanager
async def _kernel(tmp_path: Path) -> AsyncIterator[tuple[ObjectHandle[Any], ObjectHandle[Any]]]:
    """一个空闲的 kernel 与看板。守护者退出时收掉这一生，测试里起的进程随之不在（docs/explanation/design.rst 的“一生一个 cgroup”）。"""

    (tmp_path / "hog.py").write_text(_HOG)
    async with Runtime() as runtime, kernel_wait.daemon(runtime, nobody_stops) as keeper, PythonClient.local(runtime) as client:
        await runtime.submit(keeper.create, "build", str(tmp_path))
        build = await client.get("build")
        assert (await kernel_wait.wait(build, kernel_wait.is_idle, timeout=30)).reason == "reached"
        yield build, await client.get("board")


# 看板每 2 秒读一轮；等一行变成想要的样子，几轮就够。
_ROUNDS_SECONDS = 15


async def _row(board: ObjectHandle[Any], until: Callable[[dict[str, Any]], bool]) -> dict[str, Any]:
    woke = await kernel_wait.wait(
        board, lambda state: until(state["kernels"].get("build") or {}), timeout=_ROUNDS_SECONDS, silence=_ROUNDS_SECONDS
    )
    assert woke.reason == "reached", woke.state
    return woke.state["kernels"]["build"]


def _read(row: dict[str, Any]) -> bool:
    return row.get("memory_mib") is not None


async def _ran(build: ObjectHandle[Any], source: str) -> None:
    woke = await kernel_wait.cell(build, source, timeout=30)
    assert woke.state["cell"]["status"] == "ok", woke


async def test_a_process_that_left_the_process_tree_still_counts(tmp_path: Path) -> None:
    """双重 fork：中间那个 shell 退出，占内存的进程过继给 init，kernel 的进程树里没有它，cgroup 里有。"""

    async with _kernel(tmp_path) as (build, board):
        before = (await _row(board, _read))["memory_mib"]
        await _ran(build, f"import subprocess\nsubprocess.Popen(['sh', '-c', 'setsid {sys.executable} hog.py &'])")
        await _row(board, lambda row: _read(row) and row["memory_mib"] >= before + 180)


async def test_a_dead_kernel_still_shows_what_its_life_left_behind(tmp_path: Path) -> None:
    """kernel 起一个逃出进程组的进程以后自己退出：dead 的那一生还在 cgroup 里，看板照样数着它，直到重启或回收。"""

    async with _kernel(tmp_path) as (build, board):
        before = (await _row(board, _read))["memory_mib"]
        await _ran(build, f"import subprocess\nsubprocess.Popen([{sys.executable!r}, 'hog.py'], start_new_session=True)")
        await _row(board, lambda row: _read(row) and row["memory_mib"] >= before + 180)
        await build.submit("import os\nos._exit(3)")
        dead = await _row(board, lambda row: row.get("status") == "dead")
        # 死后的那一轮读数：读到的时刻晚于看板看到它死。
        after = await _row(board, lambda row: _read(row) and (dead["at"] is None or row["at"] > dead["at"]))
        # kernel 自己的那份随它退出没了，剩下的是它留下的那个进程。
        assert after["memory_mib"] >= 180, after


async def test_page_cache_from_writing_a_file_does_not_count(tmp_path: Path) -> None:
    """写一个 200 MB 的文件：memory.current 涨 200 MB，工作集不涨（不活跃的文件页随时可以回收）。"""

    async with _kernel(tmp_path) as (build, board):
        before = await _row(board, _read)
        await _ran(build, "with open('cache', 'wb') as file:\n    for _ in range(200):\n        file.write(bytes(1 << 20))")
        settled = await _row(board, lambda row: _read(row) and row["at"] > before["at"])
        settled = await _row(board, lambda row: _read(row) and row["at"] > settled["at"])
        assert settled["memory_mib"] < before["memory_mib"] + 100, (before, settled)
