"""看板：投影怎样成行，读数怎样按第几次拉起落到行上，一生的 cgroup 怎样读成读数（:ref:`对象 board`）。

见 :ref:`在场：有人一直踩，就别收`。
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from typing import Any, cast

import anyio
import pytest
from hypermorph import ObjectHandle, PythonClient, Runtime

from loommux.contract.events import CellRunning, WatchStarted
from loommux.keeper.board import Board, Machine, Round, Summary, Usage, summary_of
from loommux.keeper.kernel import Kernel
from loommux.keeper.state import KernelStatus
from loommux.platforms.linux.keeper import Scope

# 监督在就绪时交来这一生的历史库；看板不翻历史，一个不存在的路径就够。
HISTORY = Path("/nonexistent/history.sqlite")


@asynccontextmanager
async def board() -> AsyncIterator[tuple[Runtime, Board, ObjectHandle[Any]]]:
    async with Runtime() as runtime, runtime.object_group() as objects, PythonClient.local(runtime) as client:
        instance = objects.open("board", Board())
        yield runtime, instance, await client.get("board")


T1 = datetime(2026, 11, 24, 12, 20, 1, tzinfo=UTC)
T2 = datetime(2026, 11, 24, 12, 20, 3, tzinfo=UTC)
MACHINE = Machine(available_mib=9000, total_mib=16000, cpu_percent=3.0)
EMPTY = {"memory_mib": None, "cpu_percent": None, "at": None}
# 在场簿上没有它这一家：没声明过。
NOBODY = {"attendees": 0, "last_seen": None}


T0 = datetime(2026, 11, 24, 12, 0, tzinfo=UTC)


def summary(status: KernelStatus = "idle", pid: int | None = 1, cell: str | None = None, watching: int = 0, launch: int = 1) -> Summary:
    return Summary(
        description="跑测试",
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
        await runtime.submit(partial(instance._see, "1"), summary("starting", pid=None))
        assert await rows(handle) == {"1": {**summary("starting", pid=None), **NOBODY, **EMPTY}}


async def test_a_round_puts_each_reading_on_its_row() -> None:
    async with board() as (runtime, instance, handle):
        await runtime.submit(partial(instance._see, "1"), summary(pid=1))
        await runtime.submit(partial(instance._see, "2"), summary("busy", pid=2, cell="cell-1"))
        await runtime.submit(instance._record, Round({"1": usage(40, T1), "2": usage(345, T1)}, MACHINE))
        assert await rows(handle) == {
            "1": {**summary(pid=1), **NOBODY, **shown(usage(40, T1))},
            "2": {**summary("busy", pid=2, cell="cell-1"), **NOBODY, **shown(usage(345, T1))},
        }
        assert (await handle.snapshot()).to_dict()["machine"] == MACHINE


async def test_a_kernel_missing_from_a_round_keeps_its_last_reading() -> None:
    async with board() as (runtime, instance, handle):
        for kernel in ("1", "2"):
            await runtime.submit(partial(instance._see, kernel), summary())
        await runtime.submit(instance._record, Round({"1": usage(40, T1), "2": usage(345, T1)}, MACHINE))
        await runtime.submit(instance._record, Round({"1": usage(41, T2)}, None))
        now = await rows(handle)
        assert (now["1"]["memory_mib"], now["1"]["at"]) == (41, T2)
        assert (now["2"]["memory_mib"], now["2"]["at"]) == (345, T1)
        assert (await handle.snapshot()).to_dict()["machine"] == MACHINE


async def test_a_restart_clears_the_readings_and_a_late_reading_of_the_old_life_is_dropped() -> None:
    async with board() as (runtime, instance, handle):
        await runtime.submit(partial(instance._see, "1"), summary())
        await runtime.submit(instance._record, Round({"1": usage(40, T1)}, None))
        await runtime.submit(partial(instance._see, "1"), summary("restarting", launch=2))
        assert (await rows(handle))["1"] == {**summary("restarting", launch=2), **NOBODY, **EMPTY}
        # 读的时候还是第一次拉起的那一生，交到时那一行已经是第二次：这份读数属于旧一生。
        await runtime.submit(instance._record, Round({"1": usage(42, T2, launch=1)}, None))
        assert (await rows(handle))["1"] == {**summary("restarting", launch=2), **NOBODY, **EMPTY}
        await runtime.submit(instance._record, Round({"1": usage(43, T2, launch=2)}, None))
        assert (await rows(handle))["1"]["memory_mib"] == 43


async def test_a_dead_kernel_keeps_its_readings() -> None:
    """进程自己退出，这一生留下的进程还在它的 cgroup 里，读数照样留着、照样更新。"""

    async with board() as (runtime, instance, handle):
        await runtime.submit(partial(instance._see, "1"), summary())
        await runtime.submit(instance._record, Round({"1": usage(240, T1)}, None))
        await runtime.submit(partial(instance._see, "1"), summary("dead", pid=None))
        assert (await rows(handle))["1"] == {**summary("dead", pid=None), **NOBODY, **shown(usage(240, T1))}
        await runtime.submit(instance._record, Round({"1": usage(239, T2)}, None))
        assert (await rows(handle))["1"]["memory_mib"] == 239


async def test_a_gone_kernel_loses_its_row_and_readings_do_not_bring_it_back() -> None:
    async with board() as (runtime, instance, handle):
        await runtime.submit(partial(instance._see, "1"), summary())
        await runtime.submit(instance._gone, "1")
        await runtime.submit(instance._record, Round({"1": usage(40, T1)}, None))
        assert await rows(handle) == {}


async def test_the_board_watches_kernel_objects_through_their_projection() -> None:
    """接法同守护者：Runtime.views 的投影交给 _see，对象结束时 on_complete 交给 _gone。"""

    async with Runtime() as runtime, runtime.object_group() as objects, PythonClient.local(runtime) as client:
        instance = objects.open("board", Board())
        handle = await client.get("board")
        kernel = objects.open("1", Kernel(identity="1", cwd="/tmp", description="测试"))
        runtime.attach(runtime.views("1", summary_of), into=partial(instance._see, "1"), on_complete=partial(instance._gone, "1"))
        await runtime.submit(kernel._ready, 1, 4242, HISTORY, ("3.13", "9.0"), None)

        async def until(check: Any) -> dict[str, Any]:
            with anyio.fail_after(5):
                async with handle.observe() as states:
                    async for state in states:
                        kernels = cast(dict[str, Any], state["kernels"])
                        if check(kernels):
                            return kernels
            raise AssertionError("看板结束了")

        seen = await until(lambda kernels: kernels.get("1", {}).get("pid") == 4242)
        assert seen["1"]["description"] == "测试"
        # 行上带着描述（:ref:`号与描述：地址不变，含义可改`）：改了描述，看板那一行跟着换。
        await runtime.submit(kernel.set_description, "改跑全量测试")
        await until(lambda kernels: kernels["1"]["description"] == "改跑全量测试")
        await runtime.submit(kernel.submit, "print(1)")
        await runtime.submit(kernel._accept, 1, CellRunning("cell-1", 1))
        await runtime.submit(kernel._accept, 1, WatchStarted("crawl", None, False))
        seen = await until(lambda kernels: kernels["1"]["cell_status"] == "running" and kernels["1"]["watching"] == 1)
        assert (seen["1"]["status"], seen["1"]["cell"]) == ("busy", "cell-1")

        await objects.close("1")
        assert await until(lambda kernels: "1" not in kernels) == {}


def test_a_summary_takes_only_the_scalars_of_a_kernel() -> None:
    state = {
        "description": "跑测试",
        "status": "busy",
        "pid": 7,
        "launch": 2,
        "touched": T0,
        "cell": {"ticket": "cell-3", "number": 2, "source": "x", "status": "running", "error": None},
        "glance": None,
        "output": ["lots\n" * 100],
        "watches": {"a": {"status": "running", "output": [], "error": None}, "b": {"status": "ok", "output": [], "error": None}},
        "notices": [],
    }
    assert summary_of(state) == Summary(
        description="跑测试", status="busy", pid=7, launch=2, cell="cell-3", cell_status="running", watching=1, touched=T0, running=True
    )
    assert summary_of({**state, "cell": None, "watches": {}}) == Summary(
        description="跑测试", status="busy", pid=7, launch=2, cell=None, cell_status=None, watching=0, touched=T0, running=True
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
        "description": "跑测试",
        "status": status,
        "pid": None,
        "launch": 1,
        "touched": T0,
        "cell": None,
        "glance": None if glance is None else {"ticket": "look-1", "status": glance},
        "watches": {"w": {"status": watch}},
    }
    assert summary_of(state)["running"] is running


def test_a_life_reads_as_its_working_set_and_cpu_time(tmp_path: Path) -> None:
    """工作集是 memory.current 减去 inactive_file；scope 被 systemd 收走（目录不在）时没有读数。"""

    (tmp_path / "memory.current").write_text("954000000\n")
    (tmp_path / "memory.stat").write_text("anon 539000000\nfile 400000000\ninactive_file 400000000\n")
    (tmp_path / "cpu.stat").write_text("usage_usec 1234567\nuser_usec 1000000\nsystem_usec 234567\n")
    assert Scope(tmp_path).usage() == (554000000, 1234567)
    assert Scope(tmp_path / "collected.scope").usage() is None


async def test_a_row_carries_its_households_presence() -> None:
    # 在场簿投影到行上：一家（号的第一节相同）按住数相加、最后见到取最晚的；新开的一行从在场簿已有的那一条补上。
    async with board() as (runtime, instance, handle):
        await runtime.submit(partial(instance._see, "1"), summary())
        await runtime.submit(partial(instance._see, "2"), summary())
        await runtime.submit(instance._present, {"1": {"attendees": 1, "last_seen": T1}})
        now = await rows(handle)
        assert (now["1"]["attendees"], now["1"]["last_seen"]) == (1, T1)
        assert (now["2"]["attendees"], now["2"]["last_seen"]) == (0, None)
        await runtime.submit(partial(instance._see, "1/1"), summary())
        assert (await rows(handle))["1/1"]["last_seen"] == T1
        await runtime.submit(instance._present, {"1": {"attendees": 0, "last_seen": T2}, "1/1": {"attendees": 0, "last_seen": T1}})
        now = await rows(handle)
        assert (now["1"]["attendees"], now["1"]["last_seen"], now["1/1"]["last_seen"]) == (0, T2, T2)
