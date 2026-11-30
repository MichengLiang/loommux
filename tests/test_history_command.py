"""kernel 对象的只读命令 ``history``：翻这一生的历史（docs/reference/spec.rst 的“历史”）。

前半在本地 Runtime 里打开一个 Kernel、没有监督，历史库是测试照 IPython 的表写下的几行；后半起真实的守护者与 kernel。
"""

import sqlite3
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, closing
from pathlib import Path
from typing import Any, cast

import anyio
import pytest
from hypermorph import CommandUnavailableError, ObjectHandle, PythonClient, Runtime
from IPython.core.history import HistoryAccessor

import kernel_wait
from kernel_wait.events import CellFinished, CellRunning
from kernel_wait.kernel import Kernel

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


def _library(path: Path, rows: list[tuple[int, str, str | None]]) -> Path:
    """照 IPython 的表写一个只有一个会话的历史库：每行（格子号, 输入, 输出）；输出为 None 时不写那一行。"""

    with HistoryAccessor(hist_file=str(path)):
        pass  # 建出 IPython 的三张表
    with closing(sqlite3.connect(path)) as connection, connection:
        connection.execute("INSERT INTO sessions VALUES (1, '2026-11-27 00:00:00', NULL, NULL, '')")
        for number, source, output in rows:
            connection.execute("INSERT INTO history VALUES (1, ?, ?, ?)", (number, source, source))
            if output is not None:
                connection.execute("INSERT INTO output_history VALUES (1, ?, ?)", (number, output))
    return path


@asynccontextmanager
async def _kernel(history: Path | None) -> AsyncIterator[tuple[Runtime, Kernel, ObjectHandle[Any]]]:
    async with Runtime() as runtime, runtime.object_group() as objects, PythonClient.local(runtime) as client:
        instance = objects.open("build", Kernel(name="build", cwd="/work"))
        if history is not None:
            await runtime.submit(instance._ready, 1, 4242, history)
        yield runtime, instance, await client.get("build")


async def _history(handle: ObjectHandle[Any], *args: Any, **kwargs: Any) -> list[dict[str, Any]]:
    return cast("list[dict[str, Any]]", await handle.history(*args, **kwargs))


async def _ran(runtime: Runtime, instance: Kernel, handle: ObjectHandle[Any], number: int, *, launch: int = 1) -> str:
    """交一格，让读者说它带着格子号 ``number`` 执行完了；交回票号。"""

    ticket = str(await handle.submit(f"cell {number}"))
    await runtime.submit(instance._accept, launch, CellRunning(ticket, number))
    await runtime.submit(instance._accept, launch, CellFinished(ticket, "ok", None))
    return ticket


async def test_it_reads_a_range_of_cells_with_their_tickets(tmp_path: Path) -> None:
    library = _library(tmp_path / "history.sqlite", [(1, "a = 1", ""), (2, "print(a)", "1\n"), (3, "1/0", None)])
    async with _kernel(library) as (runtime, instance, handle):
        first = await _ran(runtime, instance, handle, 1)
        assert await _history(handle) == [
            {"number": 1, "ticket": first, "source": "a = 1", "output": ""},
            {"number": 2, "ticket": None, "source": "print(a)", "output": "1\n"},
            {"number": 3, "ticket": None, "source": "1/0", "output": None},
        ]
        assert [entry["number"] for entry in await _history(handle, 2, 3)] == [2, 3]
        assert [entry["number"] for entry in await _history(handle, 2, 2)] == [2]
        assert [entry["number"] for entry in await _history(handle, 3)] == [3]


async def test_a_ticket_names_one_cell_of_this_life(tmp_path: Path) -> None:
    library = _library(tmp_path / "history.sqlite", [(1, "a = 1", ""), (2, "print(a)", "1\n")])
    async with _kernel(library) as (runtime, instance, handle):
        await _ran(runtime, instance, handle, 1)
        second = await _ran(runtime, instance, handle, 2)
        assert await _history(handle, ticket=second) == [{"number": 2, "ticket": second, "source": "print(a)", "output": "1\n"}]
        assert await _history(handle, ticket="cell-99") == []
        # 一眼不进历史，它的票认不出。
        assert await _history(handle, ticket=str(await handle.look("x"))) == []

        await handle.restart()
        await runtime.submit(instance._ready, 2, 4343, library)
        assert await _history(handle, ticket=second) == []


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
    library = _library(tmp_path / "history.sqlite", [(1, "a = 1", "")])

    async def refused(handle: ObjectHandle[Any]) -> str:
        with pytest.raises(CommandUnavailableError) as raised:
            await _history(handle)
        return str(raised.value)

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


def nobody_stops() -> None:
    pass


async def test_the_daemon_reads_the_life_it_runs(tmp_path: Path) -> None:
    async with Runtime() as runtime, kernel_wait.daemon(runtime, nobody_stops) as keeper, PythonClient.local(runtime) as client:
        await runtime.submit(keeper.create, "build", str(tmp_path))
        build = await client.get("build")
        assert (await kernel_wait.wait(build, kernel_wait.is_idle, timeout=30)).reason == "reached"
        tickets = []
        for source in ("a = 41", 'print("a is", a)', "a + 1"):
            woke = await kernel_wait.cell(build, source, timeout=30)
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
        assert [entry["output"] for entry in entries] == ["", "a is 41\n", "42\n"]

        # 正在跑的一格还没写进历史；kernel 忙着照样能翻。
        running = str(await build.submit('import time\nprint("started", flush=True)\ntime.sleep(30)'))
        assert (await kernel_wait.wait(build, lambda state: "started" in state["output"], timeout=30)).reason == "reached"
        (entry,) = await _history(build, ticket=running)
        assert entry["number"] == 4 and entry["output"] is None

        # 进程死了：这一生的历史留着，照样能翻。当场退出的那一格自己的输入不一定在：IPython 在另一个线程里写输入，
        # 进程退得比它快。
        await build.interrupt()
        assert (await kernel_wait.wait(build, kernel_wait.cell_finished(running), timeout=30)).reason == "reached"
        await build.submit("import os\nos._exit(3)")
        assert (await kernel_wait.wait(build, lambda state: state["status"] == "dead", timeout=30)).reason == "reached"
        assert [entry["number"] for entry in await _history(build, 1, 4)] == [1, 2, 3, 4]

        # 重启：旧一生的历史随它删掉，新的一生从第 1 格数起。
        await build.restart()
        assert (
            await kernel_wait.wait(build, lambda state: state["launch"] == 2 and state["status"] == "idle", timeout=30)
        ).reason == "reached"
        assert await _history(build) == []
        assert await _history(build, ticket=tickets[0]) == []
