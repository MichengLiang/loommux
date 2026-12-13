"""kernel 对象的只读命令 ``history`` 与 ``contents``：翻这一生的历史（:ref:`历史`），以及照它画出的那一页。

前半在本地 Runtime 里打开一个 Kernel、没有监督，历史库是测试照 IPython 的表写下的几行；后半起真实的守护者与 kernel。

证明的规格：:ref:`命令 <kernel 对象::命令>`。
"""

import json
import sqlite3
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, closing
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast

import anyio
import pytest
from hypermorph import CommandUnavailableError, ObjectHandle, PythonClient, Runtime
from IPython.core.history import HistoryAccessor

import loommux
from loommux.contract.events import CellFinished, CellRunning, Notice
from loommux.keeper.kernel import Kernel
from loommux.observer import waiting


def _library(path: Path, rows: list[tuple[int, str, list[Any] | None]]) -> Path:
    """照 IPython 的表写一个只有一个会话的历史库：每行（格子号, 输入, 输出）；输出是一串分段，照记录器写成 JSON；为 None 时
    不写那一行。"""

    with HistoryAccessor(hist_file=str(path)):
        pass  # 建出 IPython 的三张表
    with closing(sqlite3.connect(path)) as connection, connection:
        connection.execute("INSERT INTO sessions VALUES (1, '2026-11-27 00:00:00', NULL, NULL, '')")
        for number, source, output in rows:
            connection.execute("INSERT INTO history VALUES (1, ?, ?, ?)", (number, source, source))
            if output is not None:
                connection.execute("INSERT INTO output_history VALUES (1, ?, ?)", (number, json.dumps(output)))
    return path


@asynccontextmanager
async def _kernel(history: Path | None) -> AsyncIterator[tuple[Runtime, Kernel, ObjectHandle[Any]]]:
    async with Runtime() as runtime, runtime.object_group() as objects, PythonClient.local(runtime) as client:
        instance = objects.open("7", Kernel(identity="7", cwd="/work", description="测试"))
        if history is not None:
            await runtime.submit(instance._ready, 1, 4242, history, ("3.13", "9.0"), None)
        yield runtime, instance, await client.get("7")


async def _contents(handle: ObjectHandle[Any], *args: Any) -> list[dict[str, Any]]:
    return cast("list[dict[str, Any]]", await handle.contents(*args))


async def _history(handle: ObjectHandle[Any], *args: Any, **kwargs: Any) -> list[dict[str, Any]]:
    return cast("list[dict[str, Any]]", await handle.history(*args, **kwargs))


def _told(entry: dict[str, Any]) -> dict[str, Any]:
    """历史里一格的这几样：取自槽位，或它被覆盖之前留下的那一份。"""

    return {name: entry[name] for name in ("ticket", "status", "error", "full_output", "started", "finished", "notices")}


_UNTOLD = dict.fromkeys(("ticket", "status", "error", "full_output", "started", "finished", "notices"))


async def _ran(runtime: Runtime, instance: Kernel, handle: ObjectHandle[Any], number: int, *, launch: int = 1) -> str:
    """交一格，让读者说它带着格子号 ``number`` 执行完了；交回票号。"""

    ticket = str(await handle.submit(f"cell {number}"))
    await runtime.submit(instance._accept, launch, CellRunning(ticket, number))
    await runtime.submit(instance._accept, launch, CellFinished(ticket, "ok", None))
    return ticket


async def test_it_reads_a_range_of_cells_with_their_tickets(tmp_path: Path) -> None:
    picture = {"data": {"image/png": "iVBOR", "text/plain": "<Figure>"}}
    library = _library(tmp_path / "history.sqlite", [(1, "a = 1", []), (2, "print(a)", ["1\n", picture]), (3, "1/0", None)])
    async with _kernel(library) as (runtime, instance, handle):
        first = await _ran(runtime, instance, handle, 1)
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
    library = _library(tmp_path / "history.sqlite", [(1, "a = 1", []), (2, "print(a)", ["1\n"])])
    async with _kernel(library) as (runtime, instance, handle):
        first = await _ran(runtime, instance, handle, 1)
        second = await _ran(runtime, instance, handle, 2)
        for ticket, number in ((first, 1), (second, 2)):
            assert [(entry["number"], entry["ticket"]) for entry in await _history(handle, ticket=ticket)] == [(number, ticket)]
        assert await _history(handle, ticket="cell-99") == []
        # 一眼不进历史，它的票认不出。
        assert await _history(handle, ticket=str(await handle.look("x"))) == []

        await handle.restart()
        await runtime.submit(instance._ready, 2, 4343, library, ("3.13", "9.0"), None)
        # 格子号从头数起：新的一生里同一个号不是那一格，它的状态也不是。
        assert [_told(entry) for entry in await _history(handle)] == [_UNTOLD, _UNTOLD]
        assert await _history(handle, ticket=first) == await _history(handle, ticket=second) == []


async def test_a_covered_cell_still_says_how_it_went(tmp_path: Path) -> None:
    library = _library(tmp_path / "history.sqlite", [(number, "x", ["1\n"]) for number in (1, 2, 3)])
    started, finished = datetime(2026, 12, 13, 12, 0, tzinfo=UTC), datetime(2026, 12, 13, 12, 0, 2, tzinfo=UTC)
    async with _kernel(library) as (runtime, instance, handle):
        # 1 号不经守护者交，例如开机文件里的：没有票号，什么都不替它编。
        failed = str(await handle.submit("1/0", full_output=True))
        await runtime.submit(instance._accept, 1, CellRunning(failed, 2, started))
        await runtime.submit(instance._accept, 1, Notice("内存紧"))
        await runtime.submit(instance._accept, 1, CellFinished(failed, "error", "ZeroDivisionError: division by zero", finished))
        told = {
            "ticket": failed,
            "status": "error",
            "error": "ZeroDivisionError: division by zero",
            "full_output": True,
            "started": started,
            "finished": finished,
            "notices": ["内存紧"],
        }
        assert [_told(entry) for entry in await _history(handle, 1, 2)] == [_UNTOLD, told]

        # 下一格覆盖了它，环境的话也换了：它的还在，正在跑的这一格说的是自己的。
        running = str(await handle.submit("x"))
        await runtime.submit(instance._accept, 1, CellRunning(running, 3, finished))
        now = {"ticket": running, "status": "running", "error": None, "full_output": False, "started": finished, "finished": None}
        assert [_told(entry) for entry in await _history(handle)] == [_UNTOLD, told, now | {"notices": []}]
        assert await _contents(handle) == [
            {"number": 1, "ticket": None, "status": None, "started": None, "finished": None, "head": "x"},
            {"number": 2, "ticket": failed, "status": "error", "started": started, "finished": finished, "head": "x"},
            {"number": 3, "ticket": running, "status": "running", "started": finished, "finished": None, "head": "x"},
        ]


async def test_the_contents_show_the_first_line_after_the_header(tmp_path: Path) -> None:
    sources = [
        "import os",
        "\n\n  %%loommux --wait 60 --silence 20\n\n    train()\nmore()",
        "%%loommux --full-output\n%%bash\nls",
        "%%loommux",
        "  \n",
        "# " + "长" * 200,
    ]
    library = _library(tmp_path / "history.sqlite", [(number, source, ["x"]) for number, source in enumerate(sources, start=1)])
    async with _kernel(library) as (_, _, handle):
        lines = await _contents(handle)
        assert [line["head"] for line in lines] == ["import os", "train()", "%%bash", "", "", "# " + "长" * 118]
        assert [line["number"] for line in await _contents(handle, 2, 3)] == [2, 3]


async def test_the_page_of_a_cell_whose_output_never_got_written_says_so(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # 记录线程没写下它的输出：等过一小会儿以后照实说，不画成“什么都没打印”。
    monkeypatch.setattr(waiting, "_WRITTEN_SECONDS", 0.1)
    library = _library(tmp_path / "history.sqlite", [(1, "x", None), (2, "x", [])])
    async with _kernel(library) as (runtime, instance, handle):
        await _ran(runtime, instance, handle, 1)
        await _ran(runtime, instance, handle, 2)
        assert await waiting.page_of(handle, 1) == (["In [1] · 输出还没写进历史"], False)
        assert await waiting.page_of(handle, 2) == (["In [2]"], False)
        assert await waiting.page_of(handle, 3) is None


async def test_a_ticket_with_a_range_is_refused(tmp_path: Path) -> None:
    async with _kernel(_library(tmp_path / "history.sqlite", [])) as (_, _, handle):
        with pytest.raises(Exception, match="不再给 first 与 last"):
            await _history(handle, 2, ticket="cell-1")
        with pytest.raises(Exception, match="不再给 first 与 last"):
            await _history(handle, last=2, ticket="cell-1")


async def test_a_missing_library_is_an_empty_history_and_is_not_created(tmp_path: Path) -> None:
    library = tmp_path / "history.sqlite"
    async with _kernel(library) as (_, _, handle):
        assert await _history(handle) == []
    assert not library.exists()


async def test_history_is_refused_while_there_is_no_life_to_read(tmp_path: Path) -> None:
    library = _library(tmp_path / "history.sqlite", [(1, "a = 1", [])])

    async def refused(handle: ObjectHandle[Any]) -> str:
        reasons = []
        for read in (handle.history, handle.contents):
            with pytest.raises(CommandUnavailableError) as raised:
                await read()
            reasons.append(str(raised.value).partition(": ")[2])
        (reason,) = set(reasons)
        return reason

    async with _kernel(None) as (runtime, instance, handle):
        assert "kernel 还在启动" in await refused(handle)
        await runtime.submit(instance._failed, 1, "RuntimeError: 起不来")
        assert "kernel 没能启动：restart 或 recycle" in await refused(handle)
    async with _kernel(library) as (runtime, instance, handle):
        await runtime.submit(instance._died, 1, "进程自己退出了，退出码 3")
        assert [entry["number"] for entry in await _history(handle)] == [1]
        await handle.restart()
        assert "kernel 正在重启" in await refused(handle)
        await handle.recycle()
        assert "kernel 正在回收" in await refused(handle)


async def test_the_daemon_reads_the_life_it_runs(idle_kernel) -> None:
    async with idle_kernel() as build:
        tickets = []
        for source in ("a = 41", 'print("a is", a)', "a + 1"):
            woke = await loommux.cell(build, source, timeout=30)
            assert woke.state["cell"]["status"] == "ok", woke
            tickets.append(woke.state["cell"]["ticket"])
        # 记录线程在 kernel 里写库，与读者各收一份收尾消息，谁先谁后不定：cell() 醒来时这一格可能还没写下。
        with anyio.fail_after(10):
            entries = await _history(build)
            # 等的是 kernel 里另一个线程写下的文件，没有可以等的事件。
            while any(entry["output"] is None for entry in entries):
                await anyio.sleep(0.05)
                entries = await _history(build)
        assert [(entry["number"], entry["ticket"], entry["source"]) for entry in entries] == [
            (1, tickets[0], "a = 41"),
            (2, tickets[1], 'print("a is", a)'),
            (3, tickets[2], "a + 1"),
        ]
        assert [entry["output"] for entry in entries] == [[], ["a is 41\n"], ["42\n"]]

        # 正在跑的一格还没写进历史；kernel 忙着照样能翻。
        running = str(await build.submit('import time\nprint("started", flush=True)\ntime.sleep(30)'))
        assert (await loommux.wait(build, lambda state: "started" in loommux.as_text(state["output"]), timeout=30)).reason == "reached"
        (entry,) = await _history(build, ticket=running)
        assert entry["number"] == 4 and entry["output"] is None

        # 进程死了：这一生的历史留着，照样能翻。当场退出的那一格自己的输入不一定在：IPython 在另一个线程里写输入，
        # 进程退得比它快。
        await build.interrupt()
        assert (await loommux.wait(build, loommux.cell_finished(running), timeout=30)).reason == "reached"
        await build.submit("import os\nos._exit(3)")
        assert (await loommux.wait(build, lambda state: state["status"] == "dead", timeout=30)).reason == "reached"
        assert [entry["number"] for entry in await _history(build, 1, 4)] == [1, 2, 3, 4]

        # 重启：旧一生的历史随它删掉，新的一生从第 1 格数起。
        await build.restart()
        assert (await loommux.wait(build, lambda state: state["launch"] == 2 and state["status"] == "idle", timeout=30)).reason == "reached"
        assert await _history(build) == []
        assert await _history(build, ticket=tickets[0]) == []
