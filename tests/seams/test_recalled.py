"""从历史里画出的那一页：槽位已经是别人的了，照守护者记下的历史画出自己那一格（:ref:`每一格的状态与时刻：覆盖之前留下`）。

没有真 kernel：历史库是测试照 IPython 的表写下的几行，守护者真的去读它，观察者真的照读到的画。

证明的规格：:ref:`历史`、:ref:`醒来那一页 <loommux 规格::醒来那一页>`。
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast

import anyio
import pytest
from becoming import waits_then
from histories import write_library, write_output
from hypermorph import ObjectHandle
from puppets import Puppet, puppet_kernel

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
        assert await waiting.page_of(handle, 1) == (["Out[1] · 输出还没写进历史"], False)
        assert await waiting.page_of(handle, 2) == (["Out[2]"], False)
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
        assert page == (["Out[1]:\nwritten"], False)


async def test_a_cell_run_inside_another_is_not_waited_for(tmp_path: Path) -> None:
    # 它没有票，打印的都归外面那一格，历史里永远没有它的输出。
    library = write_library(tmp_path / "history.sqlite", [(1, "run_cell(…)", ["inner\n"]), (2, "inner", None)])
    async with puppet_kernel(history=library) as puppet:
        handle = puppet.handle
        await puppet.runs("cell 1", 1)
        with anyio.fail_after(waiting._WRITTEN_SECONDS / 2):
            assert await waiting.page_of(handle, 2) == (["Out[2] · 在另一格里执行的，它的输出在那一格里"], False)


async def test_the_page_of_the_cell_in_the_slot_leaves_its_watches_out(tmp_path: Path) -> None:
    library = write_library(tmp_path / "history.sqlite", [(1, "x", [])])
    async with puppet_kernel(history=library) as puppet:
        handle = puppet.handle
        ticket = await puppet.runs("cell 1", 1)
        long_ago = datetime(2026, 12, 13, tzinfo=UTC)
        await puppet.hears(WatchStarted("train", None, False, long_ago, 1.0, False))
        # 不点名的 wait 会把亮着的它当成没着落的接着等（loommux#053）；这里只要此刻这一页，唤醒条件立即成立。
        assert "⏰" in repr(await waiting.wait(handle, lambda _state: True, done_within=5))
        assert (await waiting.page_of(handle, 1), ticket) == ((["Out[1]"], False), "cell-1")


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

        assert await waiting.page_of(cast("ObjectHandle[Any]", Covering()), 1) == (["Out[1]:\n1"], False)


class _Overtaken:
    """一个 kernel 句柄：交一格时，它在交回票号之前就让这一格开始、结束，再交下一格占住槽位。

    等的人醒来的第一帧里，槽位已经是别人的格子：观察跳过了这一格结束的那几版，正是 cell() 要从历史里取回自己那一格的
    情形。restart 为真时，结束以后先重启、换到新的一生再交下一格。
    """

    def __init__(self, puppet: Puppet, library: Path, *, restart: bool) -> None:
        self._puppet = puppet
        self._library = library
        self._restart = restart

    def __getattr__(self, name: str) -> Any:
        return getattr(self._puppet.handle, name)

    async def submit(self, source: str, full_output: bool = False, **expectation: float) -> str:
        puppet, handle = self._puppet, self._puppet.handle
        ticket = str(await handle.submit(source, full_output=full_output, **expectation))
        await puppet.hears(CellRunning(ticket, 1), CellFinished(ticket, "ok", None))
        if self._restart:
            await handle.restart()
            await puppet.ready(2, history=self._library)
        await handle.submit("later")
        return ticket


@asynccontextmanager
async def _overtaken(library: Path, *, restart: bool = False) -> AsyncIterator[ObjectHandle[Any]]:
    async with puppet_kernel(history=library) as puppet:
        yield cast("ObjectHandle[Any]", _Overtaken(puppet, library, restart=restart))


async def test_cell_recalls_its_own_cell_when_a_later_one_took_the_slot(tmp_path: Path) -> None:
    library = write_library(tmp_path / "history.sqlite", [(1, "mine", ["mine\n"])])
    async with _overtaken(library) as handle:
        with anyio.fail_after(5):
            woke = await waiting.cell(handle, "mine", done_within=60, longest_quiet=60)
    assert (woke.reason, woke.ticket, woke.overtaken_by) == ("reached", "cell-1", "cell-2")
    assert woke.entry is not None
    assert (woke.entry["number"], woke.entry["ticket"], woke.entry["source"], woke.entry["output"]) == (1, "cell-1", "mine", ["mine\n"])
    assert woke.output == "mine\n"


async def test_cell_recalls_its_own_cell_even_when_an_alarm_brings_it_back(tmp_path: Path) -> None:
    # 自己那一格早就结束了，还在等它登记的监视；槽位已经是后来的格子的。先回来的那一页照样画自己那一格，不说它取不回。
    library = write_library(tmp_path / "history.sqlite", [(1, "mine", ["mine\n"])])
    async with puppet_kernel(history=library) as puppet:

        async def overtaken() -> None:
            await puppet.hears(CellRunning("cell-1", 1), WatchStarted("build", "cell-1", False), CellFinished("cell-1", "ok", None))
            await puppet.handle.submit("later")

        woke = await waits_then(lambda: waiting.cell(puppet.handle, "mine", done_within=0.3, longest_quiet=60), overtaken)
    assert woke.reason == "overdue"
    assert repr(woke).splitlines() == [
        "Out[1] · 之后 cell-2 已交进来:",
        "mine",
        "watch build · 还在跑 · 过了预计的 0.3 s",
    ]


async def test_cell_polls_until_the_recorder_writes_its_output(tmp_path: Path) -> None:
    library = write_library(tmp_path / "history.sqlite", [(1, "mine", None)])
    async with _overtaken(library) as handle:

        async def write() -> None:
            # 等的一方已经读过一次、没读到，正睡在两次读之间。
            write_output(library, 1, ["written\n"])

        woke = await waits_then(lambda: waiting.cell(handle, "mine", done_within=60, longest_quiet=60), write)
        assert woke.entry is not None and woke.entry["output"] == ["written\n"]


async def test_cell_gives_up_polling_when_its_time_is_up(tmp_path: Path) -> None:
    library = write_library(tmp_path / "history.sqlite", [(1, "mine", None)])
    async with _overtaken(library) as handle:
        with anyio.fail_after(5):
            woke = await waiting.cell(handle, "mine", done_within=0.3, longest_quiet=60)
    assert woke.entry is not None and woke.entry["output"] is None
    assert repr(woke).splitlines()[0] == "Out[1] · 输出还没写进历史 · 之后 cell-2 已交进来"


async def test_cell_says_its_cell_is_gone_when_the_life_ended(tmp_path: Path) -> None:
    library = write_library(tmp_path / "history.sqlite", [(1, "mine", "mine\n")])
    async with _overtaken(library, restart=True) as handle:
        with anyio.fail_after(5):
            woke = await waiting.cell(handle, "mine", done_within=60, longest_quiet=60)
    assert woke.entry is None
    assert repr(woke).splitlines()[0] == "cell-1 · 已被 cell-2 覆盖，不在这一生的历史里，取不回"
