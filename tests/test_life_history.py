"""每一生一个历史库（docs/explanation/design.rst 的“这一生的历史”）：kernel 的输入写进这一生自己的库，这一生结束时删掉。

起真实的守护者与 kernel。记录完整输出的扩展另有测试；这里只看库属于哪一生：在哪里、什么时候没了。
"""

import sqlite3
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, closing
from pathlib import Path
from typing import Any

import anyio
import pytest
from hypermorph import ObjectHandle, PythonClient, Runtime
from IPython.paths import get_ipython_dir

import kernel_wait

pytestmark = pytest.mark.anyio

# 不指定历史库时 kernel 写的那一个：IPYTHONDIR 下的默认 profile，所有 IPython 共用。kernel 继承这个进程的环境，
# 所以照 IPython 自己的算法在这里取。
_SHARED = Path(get_ipython_dir()) / "profile_default" / "history.sqlite"


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


def nobody_stops() -> None:
    pass


@asynccontextmanager
async def _build(tmp_path: Path) -> AsyncIterator[ObjectHandle[Any]]:
    async with Runtime() as runtime, kernel_wait.daemon(runtime, nobody_stops) as keeper, PythonClient.local(runtime) as client:
        await runtime.submit(keeper.create, "build", str(tmp_path))
        build = await client.get("build")
        assert (await kernel_wait.wait(build, kernel_wait.is_idle, timeout=30)).reason == "reached"
        yield build


async def _run(build: ObjectHandle[Any], source: str) -> str:
    woke = await kernel_wait.cell(build, source, timeout=30)
    assert woke.state["cell"]["status"] == "ok", woke
    return woke.output


async def _history_file(build: ObjectHandle[Any]) -> Path:
    return Path((await _run(build, "print(get_ipython().history_manager.hist_file)")).strip())


def _inputs(path: Path) -> list[tuple[int, str]]:
    # 可写地打开：进程死在写库的中途时留下热日志，读之前要先回滚它，只读的连接做不到（docs/reference/spec.rst 的“历史”）。
    with closing(sqlite3.connect(path)) as connection, connection:
        return connection.execute("SELECT line, source FROM history ORDER BY session, line").fetchall()


async def _written(path: Path, mark: str) -> None:
    """IPython 的保存线程在一格开始执行时写下它的输入；等它落进库里。"""

    with anyio.fail_after(10):
        # 等的是另一个进程写下的文件，没有可以等的事件。
        while not any(mark in source for _, source in _inputs(path)):  # noqa: ASYNC110
            await anyio.sleep(0.05)


def _in_shared(mark: str) -> bool:
    if not _SHARED.exists():
        return False
    with closing(sqlite3.connect(f"file:{_SHARED}?mode=ro", uri=True)) as connection, connection:
        return connection.execute("SELECT count(*) FROM history WHERE source LIKE ?", (f"%{mark}%",)).fetchone()[0] > 0


async def test_a_kernel_writes_its_inputs_into_its_own_history_not_the_shared_one(tmp_path: Path) -> None:
    async with _build(tmp_path) as build:
        path = await _history_file(build)
        assert path.name == "history.sqlite"
        assert path.parent.parent.name.startswith("kernel-wait-"), path
        await _run(build, "mark_7401 = 1")
        await _written(path, "mark_7401")
        assert not _in_shared("mark_7401")


async def test_a_restart_starts_the_new_life_with_an_empty_history(tmp_path: Path) -> None:
    async with _build(tmp_path) as build:
        path = await _history_file(build)
        await _run(build, "mark_7411 = 1")
        await _written(path, "mark_7411")
        launch = (await build.snapshot()).to_dict()["launch"]
        await build.restart()
        woke = await kernel_wait.wait(build, lambda state: state["launch"] == launch + 1 and state["status"] == "idle", timeout=30)
        assert woke.reason == "reached", woke
        assert await _history_file(build) == path
        await _run(build, "mark_7412 = 1")
        await _written(path, "mark_7412")
        inputs = _inputs(path)
        assert not any("mark_7411" in source for _, source in inputs), inputs
        # 新的一生从第一格数起：问库在哪里的那一格是第 1 格。
        assert [line for line, _ in inputs] == [1, 2], inputs


async def test_recycling_removes_the_history(tmp_path: Path) -> None:
    async with _build(tmp_path) as build:
        path = await _history_file(build)
        await build.recycle()
        assert (await kernel_wait.wait(build, lambda state: False, timeout=30)).reason == "ended"
        assert not list(path.parent.glob("history.sqlite*"))


async def test_a_cell_carries_the_number_ipython_gave_it_and_a_new_life_counts_from_one(tmp_path: Path) -> None:
    async with _build(tmp_path) as build:
        first = await kernel_wait.cell(build, "1", timeout=30)
        second = await kernel_wait.cell(build, "2", timeout=30)
        assert (first.state["cell"]["number"], second.state["cell"]["number"]) == (1, 2)
        launch = (await build.snapshot()).to_dict()["launch"]
        await build.restart()
        woke = await kernel_wait.wait(build, lambda state: state["launch"] == launch + 1 and state["status"] == "idle", timeout=30)
        assert woke.reason == "reached", woke
        assert (await kernel_wait.cell(build, "3", timeout=30)).state["cell"]["number"] == 1


async def test_a_dead_kernel_keeps_its_history_until_it_is_recycled(tmp_path: Path) -> None:
    async with _build(tmp_path) as build:
        path = await _history_file(build)
        await _run(build, "mark_7421 = 1")
        await _written(path, "mark_7421")
        await build.submit("import os\nos._exit(3)")
        assert (await kernel_wait.wait(build, lambda state: state["status"] == "dead", timeout=30)).reason == "reached"
        assert any("mark_7421" in source for _, source in _inputs(path))
        await build.recycle()
        assert (await kernel_wait.wait(build, lambda state: False, timeout=30)).reason == "ended"
        assert not path.exists()
