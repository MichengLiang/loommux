"""kernel 对象的只读命令 ``history`` 与 ``contents``：翻这一生的历史（:ref:`历史`）。

前半在本地 Runtime 里打开一个 Kernel、没有监督，历史库是测试照 IPython 的表写下的几行；最后一条起真实的守护者与 kernel。照它画出的那一页是
守护者与观察者的接缝，在 ``tests/seams/``。

证明的规格：:ref:`命令 <kernel 对象::命令>`。
"""

from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast

import pytest
from becoming import becomes
from cells import ran
from histories import recorded, write_library
from hypermorph import CommandUnavailableError, ObjectHandle
from keepers import KernelFactory
from puppets import puppet_kernel
from states import words

import loommux
from loommux.contract.events import CellFinished, CellRunning, Notice


async def _contents(handle: ObjectHandle[Any], *args: Any) -> list[dict[str, Any]]:
    return cast("list[dict[str, Any]]", await handle.contents(*args))


async def _history(handle: ObjectHandle[Any], *args: Any, **kwargs: Any) -> list[dict[str, Any]]:
    return cast("list[dict[str, Any]]", await handle.history(*args, **kwargs))


def _told(entry: dict[str, Any]) -> dict[str, Any]:
    """历史里一格的这几样：取自槽位，或它被覆盖之前留下的那一份。"""

    return {name: entry[name] for name in ("ticket", "status", "error", "full_output", "started", "finished", "asleep", "notices")}


_UNTOLD = dict.fromkeys(("ticket", "status", "error", "full_output", "started", "finished", "asleep", "notices"))


async def test_it_reads_a_range_of_cells_with_their_tickets(tmp_path: Path) -> None:
    picture = {"data": {"image/png": "iVBOR", "text/plain": "<Figure>"}}
    library = write_library(tmp_path / "history.sqlite", [(1, "a = 1", []), (2, "print(a)", ["1\n", picture]), (3, "1/0", None)])
    async with puppet_kernel(history=library) as puppet:
        handle = puppet.handle
        first = await puppet.runs("cell 1", 1)
        entries = await _history(handle)
        assert [(entry["number"], entry["ticket"], entry["source"], entry["output"]) for entry in entries] == [
            (1, first, "a = 1", []),
            (2, None, "print(a)", ["1\n", picture]),
            (3, None, "1/0", None),
        ]
        assert [entry["number"] for entry in await _history(handle, 2, 3)] == [2, 3]
        assert [entry["number"] for entry in await _history(handle, 2, 2)] == [2]
        assert [entry["number"] for entry in await _history(handle, 3)] == [3]


async def test_a_ticket_names_one_cell_of_this_life(tmp_path: Path) -> None:
    library = write_library(tmp_path / "history.sqlite", [(1, "a = 1", []), (2, "print(a)", ["1\n"])])
    async with puppet_kernel(history=library) as puppet:
        handle = puppet.handle
        first = await puppet.runs("cell 1", 1)
        second = await puppet.runs("cell 2", 2)
        for ticket, number in ((first, 1), (second, 2)):
            assert [(entry["number"], entry["ticket"]) for entry in await _history(handle, ticket=ticket)] == [(number, ticket)]
        assert await _history(handle, ticket="cell-99") == []
        # 一眼不进历史，它的票认不出。
        assert await _history(handle, ticket=str(await handle.look("x"))) == []

        await handle.restart()
        await puppet.ready(2, 4343, library)
        # 格子号从头数起：新的一生里同一个号不是那一格，它的状态也不是。
        assert [_told(entry) for entry in await _history(handle)] == [_UNTOLD, _UNTOLD]
        assert await _history(handle, ticket=first) == await _history(handle, ticket=second) == []


async def test_a_covered_cell_still_says_how_it_went(tmp_path: Path) -> None:
    library = write_library(tmp_path / "history.sqlite", [(number, "x", ["1\n"]) for number in (1, 2, 3)])
    started, finished = datetime(2026, 12, 13, 12, 0, tzinfo=UTC), datetime(2026, 12, 13, 12, 0, 2, tzinfo=UTC)
    async with puppet_kernel(history=library) as puppet:
        handle = puppet.handle
        # 1 号不经守护者交，例如一格里再执行的一格：没有票号，什么都不替它编。
        failed = str(await handle.submit("1/0", full_output=True))
        await puppet.hears(
            CellRunning(failed, 2, started),
            Notice("内存紧", wakes=False),
            CellFinished(failed, "error", "ZeroDivisionError: division by zero", finished),
        )
        told = {
            "ticket": failed,
            "status": "error",
            "error": "ZeroDivisionError: division by zero",
            "full_output": True,
            "started": started,
            "finished": finished,
            "asleep": 0,
            "notices": words("内存紧", wakes=False),
        }
        assert [_told(entry) for entry in await _history(handle, 1, 2)] == [_UNTOLD, told]

        # 下一格覆盖了它，环境的话也换了：它的还在，正在跑的这一格说的是自己的。
        running = str(await handle.submit("x"))
        await puppet.hears(CellRunning(running, 3, finished))
        now = {
            "ticket": running,
            "status": "running",
            "error": None,
            "full_output": False,
            "started": finished,
            "finished": None,
            "asleep": 0,
        }
        assert [_told(entry) for entry in await _history(handle)] == [_UNTOLD, told, now | {"notices": []}]
        assert await _contents(handle) == [
            {"number": 1, "ticket": None, "status": None, "started": None, "finished": None, "asleep": None, "head": "x"},
            {"number": 2, "ticket": failed, "status": "error", "started": started, "finished": finished, "asleep": 0, "head": "x"},
            {"number": 3, "ticket": running, "status": "running", "started": finished, "finished": None, "asleep": 0, "head": "x"},
        ]


async def test_the_contents_show_the_first_line_after_the_header(tmp_path: Path) -> None:
    sources = [
        "import os",
        "\n\n  %%loommux --done-within 60 --longest-quiet 20\n\n    train()\nmore()",
        "%%loommux --full-output\n%%bash\nls",
        "%%loommux",
        "  \n",
        "# " + "长" * 200,
    ]
    library = write_library(tmp_path / "history.sqlite", [(number, source, ["x"]) for number, source in enumerate(sources, start=1)])
    async with puppet_kernel(history=library) as puppet:
        handle = puppet.handle
        lines = await _contents(handle)
        assert [line["head"] for line in lines] == ["import os", "train()", "%%bash", "", "", "# " + "长" * 118]
        assert [line["number"] for line in await _contents(handle, 2, 3)] == [2, 3]


async def test_a_ticket_with_a_range_is_refused(tmp_path: Path) -> None:
    async with puppet_kernel(history=write_library(tmp_path / "history.sqlite", [])) as puppet:
        handle = puppet.handle
        with pytest.raises(Exception, match="不再给 first 与 last"):
            await _history(handle, 2, ticket="cell-1")
        with pytest.raises(Exception, match="不再给 first 与 last"):
            await _history(handle, last=2, ticket="cell-1")


async def test_a_missing_library_is_an_empty_history_and_is_not_created(tmp_path: Path) -> None:
    library = tmp_path / "history.sqlite"
    async with puppet_kernel(history=library) as puppet:
        handle = puppet.handle
        assert await _history(handle) == []
    assert not library.exists()


async def test_history_is_refused_while_there_is_no_life_to_read(tmp_path: Path) -> None:
    library = write_library(tmp_path / "history.sqlite", [(1, "a = 1", [])])

    async def refused(handle: ObjectHandle[Any]) -> str:
        reasons = []
        for read in (handle.history, handle.contents):
            with pytest.raises(CommandUnavailableError) as raised:
                await read()
            reasons.append(str(raised.value).partition(": ")[2])
        (reason,) = set(reasons)
        return reason

    async with puppet_kernel(ready=False) as puppet:
        handle = puppet.handle
        assert "kernel 还在启动" in await refused(handle)
        await puppet.failed("RuntimeError: 起不来")
        assert "kernel 没能启动：restart 或 recycle" in await refused(handle)
    async with puppet_kernel(history=library) as puppet:
        handle = puppet.handle
        await puppet.died("进程自己退出了，退出码 3")
        assert [entry["number"] for entry in await _history(handle)] == [1]
        await handle.restart()
        assert "kernel 正在重启" in await refused(handle)
        await handle.recycle()
        assert "kernel 正在回收" in await refused(handle)
    # 还没就绪进程就没了：上一生的历史已经放下，新的一生没有历史。
    async with puppet_kernel(history=library) as puppet:
        handle = puppet.handle
        await handle.restart()
        await puppet.died("进程自己退出了，退出码 3", launch=2)
        assert "kernel 的进程已经退出" in await refused(handle)


async def test_the_daemon_reads_the_life_it_runs(idle_kernel: KernelFactory) -> None:
    async with idle_kernel() as build:
        tickets = []
        for source in ("a = 41", 'print("a is", a)', "a + 1"):
            tickets.append((await ran(build, source)).state["cell"]["ticket"])
        # 记录线程在 kernel 里写库，与读者各收一份收尾消息，谁先谁后不定：cell() 醒来时这一格可能还没写下。
        for number in (1, 2, 3):
            await recorded(build, number)
        entries = await _history(build)
        assert [(entry["number"], entry["ticket"], entry["source"]) for entry in entries] == [
            (1, tickets[0], "a = 41"),
            (2, tickets[1], 'print("a is", a)'),
            (3, tickets[2], "a + 1"),
        ]
        assert [entry["output"] for entry in entries] == [[], ["a is 41\n"], ["42\n"]]

        # 正在跑的一格还没写进历史；kernel 忙着照样能翻。
        running = str(await build.submit('import time\nprint("started", flush=True)\ntime.sleep(30)'))
        await becomes(build, lambda state: "started" in loommux.as_text(state["output"]))
        (entry,) = await _history(build, ticket=running)
        assert entry["number"] == 4 and entry["output"] is None

        # 进程死了：这一生的历史留着，照样能翻。当场退出的那一格自己的输入不一定在：IPython 在另一个线程里写输入，
        # 进程退得比它快。
        await build.interrupt()
        await becomes(build, loommux.cell_finished(running))
        await build.submit("import os\nos._exit(3)")
        await becomes(build, lambda state: state["status"] == "dead")
        assert [entry["number"] for entry in await _history(build, 1, 4)] == [1, 2, 3, 4]

        # 重启：旧一生的历史随它删掉，新的一生从第 1 格数起。
        await build.restart()
        await becomes(build, lambda state: state["launch"] == 2 and state["status"] == "idle")
        assert await _history(build) == []
        assert await _history(build, ticket=tickets[0]) == []
