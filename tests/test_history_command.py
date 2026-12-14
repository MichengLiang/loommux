"""kernel 对象的只读命令 ``history`` 与 ``contents``：翻这一生的历史（:ref:`历史`），以及照它画出的那一页。

前半在本地 Runtime 里打开一个 Kernel、没有监督，历史库是测试照 IPython 的表写下的几行；后半起真实的守护者与 kernel。

证明的规格：:ref:`命令 <kernel 对象::命令>`。
"""

from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast

import anyio
import pytest
from histories import write_library, write_output
from hypermorph import ObjectHandle
from puppets import puppet_kernel

from loommux.contract.events import CellFinished, CellRunning, WatchStarted
from loommux.observer import waiting


async def test_the_page_of_a_cell_whose_output_never_got_written_says_so(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # 记录线程没写下它的输出：等过一小会儿以后照实说，不画成“什么都没打印”。
    monkeypatch.setattr(waiting, "_WRITTEN_SECONDS", 0.1)
    library = write_library(tmp_path / "history.sqlite", [(1, "x", None), (2, "x", [])])
    async with puppet_kernel(history=library) as puppet:
        handle = puppet.handle
        await puppet.runs("cell 1", 1)
        await puppet.runs("cell 2", 2)
        assert await waiting.page_of(handle, 1) == (["In [1] · 输出还没写进历史"], False)
        assert await waiting.page_of(handle, 2) == (["In [2]"], False)
        assert await waiting.page_of(handle, 3) is None
        assert await waiting.page_of(handle, 0) is None


async def test_the_page_waits_for_the_recorder_to_write_the_output(tmp_path: Path) -> None:
    library = write_library(tmp_path / "history.sqlite", [(1, "x", None), (2, "x", [])])
    async with puppet_kernel(history=library) as puppet:
        handle = puppet.handle
        await puppet.runs("cell 1", 1)
        await puppet.runs("cell 2", 2)
        page = None

        async def draw() -> None:
            nonlocal page
            page = await waiting.page_of(handle, 1)

        with anyio.fail_after(5):
            async with anyio.create_task_group() as tasks:
                tasks.start_soon(draw)
                # 停下来时它已经读过一次、没读到，正睡在两次读之间。
                await anyio.wait_all_tasks_blocked()
                write_output(library, 1, ["written\n"])
        assert page == (["In [1]:\nwritten"], False)


async def test_a_cell_run_inside_another_is_not_waited_for(tmp_path: Path) -> None:
    # 它没有票，打印的都归外面那一格，历史里永远没有它的输出。
    library = write_library(tmp_path / "history.sqlite", [(1, "run_cell(…)", ["inner\n"]), (2, "inner", None)])
    async with puppet_kernel(history=library) as puppet:
        handle = puppet.handle
        await puppet.runs("cell 1", 1)
        with anyio.fail_after(waiting._WRITTEN_SECONDS / 2):
            assert await waiting.page_of(handle, 2) == (["In [2] · 在另一格里执行的，它的输出在那一格里"], False)


async def test_the_page_of_the_cell_in_the_slot_leaves_its_watches_out(tmp_path: Path) -> None:
    library = write_library(tmp_path / "history.sqlite", [(1, "x", [])])
    async with puppet_kernel(history=library) as puppet:
        handle = puppet.handle
        ticket = await puppet.runs("cell 1", 1)
        long_ago = datetime(2026, 12, 13, tzinfo=UTC)
        await puppet.hears(WatchStarted("train", None, False, long_ago, 1.0, False))
        assert "⏰" in repr(await waiting.wait(handle, timeout=5))
        assert (await waiting.page_of(handle, 1), ticket) == ((["In [1]"], False), "cell-1")


async def test_a_cell_that_ends_and_is_covered_between_two_reads_is_drawn_ended(tmp_path: Path) -> None:
    library = write_library(tmp_path / "history.sqlite", [(1, "x", ["1\n"]), (2, "x", [])])
    async with puppet_kernel(history=library) as puppet:
        handle = puppet.handle
        running = str(await handle.submit("x"))
        await puppet.hears(CellRunning(running, 1))

        class Covering:
            """读过历史以后、读槽位之前，这一格结束，下一格交了进来。"""

            def __getattr__(self, name: str) -> Any:
                return getattr(handle, name)

            async def history(self, *args: int) -> object:
                entries = await handle.history(*args)
                if cast("list[dict[str, Any]]", entries)[0]["status"] == "running":
                    await puppet.hears(CellFinished(running, "ok", None))
                    await handle.submit("later")
                return entries

        assert await waiting.page_of(cast("ObjectHandle[Any]", Covering()), 1) == (["In [1]:\n1"], False)
