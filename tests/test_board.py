"""看板：投影怎样成行，读数怎样按第几次拉起落到行上，一生的 cgroup 怎样读成读数（docs/reference/spec.rst 的"对象 board"）。"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from typing import Any, cast

import anyio
import pytest
from hypermorph import ObjectHandle, PythonClient, Runtime

from kernel_wait.application import _cgroup_reading
from kernel_wait.board import Board, Machine, Round, Summary, Usage, summary_of
from kernel_wait.events import CellRunning, WatchStarted
from kernel_wait.kernel import Kernel, KernelStatus

# 监督在就绪时交来这一生的历史库；看板不翻历史，一个不存在的路径就够。
HISTORY = Path("/nonexistent/history.sqlite")

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@asynccontextmanager
async def board() -> AsyncIterator[tuple[Runtime, Board, ObjectHandle[Any]]]:
    async with Runtime() as runtime, runtime.object_group() as objects, PythonClient.local(runtime) as client:
        instance = objects.open("board", Board())
        yield runtime, instance, await client.get("board")


T1 = datetime(2026, 11, 24, 12, 20, 1, tzinfo=UTC)
T2 = datetime(2026, 11, 24, 12, 20, 3, tzinfo=UTC)
MACHINE = Machine(available_mib=9000, total_mib=16000, cpu_percent=3.0)
EMPTY = {"memory_mib": None, "cpu_percent": None, "at": None}
# 在场簿上没有它这一家：没声明过（design.rst 的“在场”）。
NOBODY = {"attendees": 0, "last_seen": None}


T0 = datetime(2026, 11, 24, 12, 0, tzinfo=UTC)


def summary(status: KernelStatus = "idle", pid: int | None = 1, cell: str | None = None, watching: int = 0, launch: int = 1) -> Summary:
    return Summary(
        status=status,
        pid=pid,
        launch=launch,
        cell=cell,
        cell_status=None if cell is None else "running",
        watching=watching,
        touched=T0,
        running=status == "busy" or watching > 0,
    )


def usage(memory_mib: int, at: datetime, launch: int = 1) -> Usage:
    return Usage(launch=launch, memory_mib=memory_mib, cpu_percent=1.0, at=at)


def shown(reading: Usage) -> dict[str, Any]:
    """一份读数落到行上的那三项。"""

    return {"memory_mib": reading["memory_mib"], "cpu_percent": reading["cpu_percent"], "at": reading["at"]}


async def rows(handle: ObjectHandle[Any]) -> dict[str, Any]:
    return (await handle.snapshot()).to_dict()["kernels"]


async def test_a_kernel_summary_makes_a_row_with_no_readings_yet() -> None:
    async with board() as (runtime, instance, handle):
        await runtime.submit(partial(instance._see, "build"), summary("starting", pid=None))
        assert await rows(handle) == {"build": {**summary("starting", pid=None), **NOBODY, **EMPTY}}


async def test_a_round_puts_each_reading_on_its_row() -> None:
    async with board() as (runtime, instance, handle):
        await runtime.submit(partial(instance._see, "build"), summary(pid=1))
        await runtime.submit(partial(instance._see, "train"), summary("busy", pid=2, cell="cell-1"))
        await runtime.submit(instance._record, Round({"build": usage(40, T1), "train": usage(345, T1)}, MACHINE))
        assert await rows(handle) == {
            "build": {**summary(pid=1), **NOBODY, **shown(usage(40, T1))},
            "train": {**summary("busy", pid=2, cell="cell-1"), **NOBODY, **shown(usage(345, T1))},
        }
        assert (await handle.snapshot()).to_dict()["machine"] == MACHINE


async def test_a_kernel_missing_from_a_round_keeps_its_last_reading() -> None:
    async with board() as (runtime, instance, handle):
        for name in ("build", "train"):
            await runtime.submit(partial(instance._see, name), summary())
        await runtime.submit(instance._record, Round({"build": usage(40, T1), "train": usage(345, T1)}, MACHINE))
        await runtime.submit(instance._record, Round({"build": usage(41, T2)}, None))
        now = await rows(handle)
        assert (now["build"]["memory_mib"], now["build"]["at"]) == (41, T2)
        assert (now["train"]["memory_mib"], now["train"]["at"]) == (345, T1)
        assert (await handle.snapshot()).to_dict()["machine"] == MACHINE


async def test_a_restart_clears_the_readings_and_a_late_reading_of_the_old_life_is_dropped() -> None:
    async with board() as (runtime, instance, handle):
        await runtime.submit(partial(instance._see, "build"), summary())
        await runtime.submit(instance._record, Round({"build": usage(40, T1)}, None))
        await runtime.submit(partial(instance._see, "build"), summary("restarting", launch=2))
        assert (await rows(handle))["build"] == {**summary("restarting", launch=2), **NOBODY, **EMPTY}
        # 读的时候还是第一次拉起的那一生，交到时那一行已经是第二次：这份读数属于旧一生。
        await runtime.submit(instance._record, Round({"build": usage(42, T2, launch=1)}, None))
        assert (await rows(handle))["build"] == {**summary("restarting", launch=2), **NOBODY, **EMPTY}
        await runtime.submit(instance._record, Round({"build": usage(43, T2, launch=2)}, None))
        assert (await rows(handle))["build"]["memory_mib"] == 43


async def test_a_dead_kernel_keeps_its_readings() -> None:
    """进程自己退出，这一生留下的进程还在它的 cgroup 里，读数照样留着、照样更新。"""

    async with board() as (runtime, instance, handle):
        await runtime.submit(partial(instance._see, "build"), summary())
        await runtime.submit(instance._record, Round({"build": usage(240, T1)}, None))
        await runtime.submit(partial(instance._see, "build"), summary("dead", pid=None))
        assert (await rows(handle))["build"] == {**summary("dead", pid=None), **NOBODY, **shown(usage(240, T1))}
        await runtime.submit(instance._record, Round({"build": usage(239, T2)}, None))
        assert (await rows(handle))["build"]["memory_mib"] == 239


async def test_a_gone_kernel_loses_its_row_and_readings_do_not_bring_it_back() -> None:
    async with board() as (runtime, instance, handle):
        await runtime.submit(partial(instance._see, "build"), summary())
        await runtime.submit(instance._gone, "build")
        await runtime.submit(instance._record, Round({"build": usage(40, T1)}, None))
        assert await rows(handle) == {}


async def test_the_board_watches_kernel_objects_through_their_projection() -> None:
    """接法同守护者：Runtime.views 的投影交给 _see，对象结束时 on_complete 交给 _gone。"""

    async with Runtime() as runtime, runtime.object_group() as objects, PythonClient.local(runtime) as client:
        instance = objects.open("board", Board())
        handle = await client.get("board")
        kernel = objects.open("build", Kernel(name="build", cwd="/tmp"))
        runtime.attach(
            runtime.views("build", summary_of), into=partial(instance._see, "build"), on_complete=partial(instance._gone, "build")
        )
        await runtime.submit(kernel._ready, 1, 4242, HISTORY)

        async def until(check: Any) -> dict[str, Any]:
            with anyio.fail_after(5):
                async with handle.observe() as states:
                    async for state in states:
                        kernels = cast(dict[str, Any], state["kernels"])
                        if check(kernels):
                            return kernels
            raise AssertionError("看板结束了")

        await until(lambda kernels: kernels.get("build", {}).get("pid") == 4242)
        await runtime.submit(kernel.submit, "print(1)")
        await runtime.submit(kernel._accept, 1, CellRunning("cell-1", 1))
        await runtime.submit(kernel._accept, 1, WatchStarted("crawl", None, False))
        seen = await until(lambda kernels: kernels["build"]["cell_status"] == "running" and kernels["build"]["watching"] == 1)
        assert (seen["build"]["status"], seen["build"]["cell"]) == ("busy", "cell-1")

        await objects.close("build")
        assert await until(lambda kernels: "build" not in kernels) == {}


def test_a_summary_takes_only_the_scalars_of_a_kernel() -> None:
    state = {
        "status": "busy",
        "pid": 7,
        "launch": 2,
        "touched": T0,
        "cell": {"ticket": "cell-3", "number": 2, "source": "x", "status": "running", "error": None},
        "glance": None,
        "output": "lots\n" * 100,
        "watches": {"a": {"status": "running", "output": "", "error": None}, "b": {"status": "ok", "output": "", "error": None}},
        "notices": [],
    }
    assert summary_of(state) == Summary(
        status="busy", pid=7, launch=2, cell="cell-3", cell_status="running", watching=1, touched=T0, running=True
    )
    assert summary_of({**state, "cell": None, "watches": {}}) == Summary(
        status="busy", pid=7, launch=2, cell=None, cell_status=None, watching=0, touched=T0, running=True
    )


@pytest.mark.parametrize(
    ("status", "glance", "watch", "running"),
    [
        ("idle", None, "ok", False),
        ("busy", None, "ok", True),
        ("idle", "queued", "ok", True),
        ("idle", "running", "ok", True),
        ("idle", "ok", "ok", False),
        ("idle", None, "running", True),
        ("dead", "lost", "lost", False),
    ],
)
def test_running_means_a_cell_a_glance_or_a_watch_is_still_going(status: str, glance: str | None, watch: str, running: bool) -> None:
    """“在跑”只在投影里判：前台一格在执行、最近一眼还没看完，或有运行中的监视；自动回收不收在跑的。"""

    state = {
        "status": status,
        "pid": None,
        "launch": 1,
        "touched": T0,
        "cell": None,
        "glance": None if glance is None else {"ticket": "look-1", "status": glance},
        "watches": {"w": {"status": watch}},
    }
    assert summary_of(state)["running"] is running


async def test_a_life_reads_as_its_working_set_and_cpu_time(tmp_path: Path) -> None:
    """工作集是 memory.current 减去 inactive_file；scope 被 systemd 收走（目录不在）时没有读数。"""

    (tmp_path / "memory.current").write_text("954000000\n")
    (tmp_path / "memory.stat").write_text("anon 539000000\nfile 400000000\ninactive_file 400000000\n")
    (tmp_path / "cpu.stat").write_text("usage_usec 1234567\nuser_usec 1000000\nsystem_usec 234567\n")
    assert await _cgroup_reading(tmp_path) == (554000000, 1234567)
    assert await _cgroup_reading(tmp_path / "collected.scope") is None


async def test_a_row_carries_its_households_presence() -> None:
    # 在场簿投影到行上：一家（身份第一节相同）按住数相加、最后见到取最晚的；新开的一行从在场簿已有的那一条补上。
    async with board() as (runtime, instance, handle):
        await runtime.submit(partial(instance._see, "a"), summary())
        await runtime.submit(partial(instance._see, "b"), summary())
        await runtime.submit(instance._present, {"a": {"attendees": 1, "last_seen": T1}})
        now = await rows(handle)
        assert (now["a"]["attendees"], now["a"]["last_seen"]) == (1, T1)
        assert (now["b"]["attendees"], now["b"]["last_seen"]) == (0, None)
        await runtime.submit(partial(instance._see, "a/x"), summary())
        assert (await rows(handle))["a/x"]["last_seen"] == T1
        await runtime.submit(instance._present, {"a": {"attendees": 0, "last_seen": T2}, "a/x": {"attendees": 0, "last_seen": T1}})
        now = await rows(handle)
        assert (now["a"]["attendees"], now["a"]["last_seen"], now["a/x"]["last_seen"]) == (0, T2, T2)
