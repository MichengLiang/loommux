"""看板：kernel 对象的投影怎样成行，一轮读数怎样落到行上，usage_request 的回答怎样译成读数（docs/spec.rst 的"对象 board"）。"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from functools import partial
from typing import Any, cast

import anyio
import pytest
from hypermorph import ObjectHandle, PythonClient, Runtime

from kernel_wait.board import Board, Glance, Machine, Round, Usage, glance_of, machine_of, usage_of
from kernel_wait.events import CellOutput, CellRunning, WatchStarted
from kernel_wait.kernel import Kernel, KernelStatus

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


def glance(status: KernelStatus = "idle", pid: int | None = 1, cell: str | None = None, watching: int = 0) -> Glance:
    return Glance(status=status, pid=pid, cell=cell, cell_status=None if cell is None else "running", watching=watching)


def usage(memory_mib: int, at: datetime) -> Usage:
    return Usage(memory_mib=memory_mib, cpu_percent=1.0, at=at)


async def rows(handle: ObjectHandle[Any]) -> dict[str, Any]:
    return (await handle.snapshot()).to_dict()["kernels"]


async def test_a_kernel_glance_makes_a_row_with_no_readings_yet() -> None:
    async with board() as (runtime, instance, handle):
        await runtime.submit(partial(instance._see, "build"), glance("starting", pid=None))
        assert await rows(handle) == {"build": {**glance("starting", pid=None), **EMPTY}}


async def test_a_round_puts_each_answer_on_its_row() -> None:
    async with board() as (runtime, instance, handle):
        await runtime.submit(partial(instance._see, "build"), glance(pid=1))
        await runtime.submit(partial(instance._see, "train"), glance("busy", pid=2, cell="cell-1"))
        await runtime.submit(instance._record, Round({"build": usage(40, T1), "train": usage(345, T1)}, MACHINE))
        assert await rows(handle) == {
            "build": {**glance(pid=1), **usage(40, T1)},
            "train": {**glance("busy", pid=2, cell="cell-1"), **usage(345, T1)},
        }
        assert (await handle.snapshot()).to_dict()["machine"] == MACHINE


async def test_a_kernel_that_did_not_answer_in_time_keeps_its_last_reading() -> None:
    async with board() as (runtime, instance, handle):
        for name in ("build", "train"):
            await runtime.submit(partial(instance._see, name), glance())
        await runtime.submit(instance._record, Round({"build": usage(40, T1), "train": usage(345, T1)}, MACHINE))
        await runtime.submit(instance._record, Round({"build": usage(41, T2)}, None))
        now = await rows(handle)
        assert (now["build"]["memory_mib"], now["build"]["at"]) == (41, T2)
        assert (now["train"]["memory_mib"], now["train"]["at"]) == (345, T1)
        assert (await handle.snapshot()).to_dict()["machine"] == MACHINE


async def test_readings_clear_when_the_kernel_stops_answering_and_late_answers_are_dropped() -> None:
    async with board() as (runtime, instance, handle):
        await runtime.submit(partial(instance._see, "build"), glance())
        await runtime.submit(instance._record, Round({"build": usage(40, T1)}, None))
        await runtime.submit(partial(instance._see, "build"), glance("restarting"))
        assert (await rows(handle))["build"] == {**glance("restarting"), **EMPTY}
        # 问的时候还空闲、回答到时已在重启：这份读数属于旧进程。
        await runtime.submit(instance._record, Round({"build": usage(42, T2)}, None))
        assert (await rows(handle))["build"] == {**glance("restarting"), **EMPTY}


async def test_a_gone_kernel_loses_its_row_and_answers_do_not_bring_it_back() -> None:
    async with board() as (runtime, instance, handle):
        await runtime.submit(partial(instance._see, "build"), glance())
        await runtime.submit(instance._gone, "build")
        await runtime.submit(instance._record, Round({"build": usage(40, T1)}, None))
        assert await rows(handle) == {}


async def test_the_board_watches_kernel_objects_through_their_projection() -> None:
    """接法同守护者：Runtime.views 的投影交给 _see，对象结束时 on_complete 交给 _gone。"""

    async with Runtime() as runtime, runtime.object_group() as objects, PythonClient.local(runtime) as client:
        instance = objects.open("board", Board())
        handle = await client.get("board")
        kernel = objects.open("build", Kernel(cwd="/tmp", ask=lambda intent: None))
        runtime.attach(
            runtime.views("build", glance_of), into=partial(instance._see, "build"), on_complete=partial(instance._gone, "build")
        )
        await runtime.submit(kernel._ready, 4242)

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
        await runtime.submit(kernel._accept, CellRunning("cell-1"))
        await runtime.submit(kernel._accept, WatchStarted("crawl"))
        seen = await until(lambda kernels: kernels["build"]["cell_status"] == "running" and kernels["build"]["watching"] == 1)
        assert (seen["build"]["status"], seen["build"]["cell"]) == ("busy", "cell-1")

        # 输出的追加不改变投影：看板不出新版本。
        version = (await handle.snapshot()).version
        for _ in range(5):
            await runtime.submit(kernel._accept, CellOutput("cell-1", "a line\n"))
        await anyio.sleep(0.05)
        assert (await handle.snapshot()).version == version

        await objects.close("build")
        assert await until(lambda kernels: "build" not in kernels) == {}


def test_a_glance_takes_only_the_scalars_of_a_kernel() -> None:
    state = {
        "status": "busy",
        "pid": 7,
        "cell": {"ticket": "cell-3", "source": "x", "status": "running", "error": None},
        "output": "lots\n" * 100,
        "watches": {"a": {"status": "running", "output": "", "error": None}, "b": {"status": "ok", "output": "", "error": None}},
        "notices": [],
    }
    assert glance_of(state) == Glance(status="busy", pid=7, cell="cell-3", cell_status="running", watching=1)
    assert glance_of({**state, "cell": None, "watches": {}}) == Glance(
        status="busy", pid=7, cell=None, cell_status=None, watching=0
    )


def test_a_usage_reply_becomes_readings_in_mebibytes() -> None:
    reply = {
        "pid": 4242,
        "kernel_memory": 345 * (1 << 20),
        "kernel_cpu": 12.34,
        "host_cpu_percent": 5.0,
        "host_virtual_memory": {"available": 9 * (1 << 30), "total": 16 * (1 << 30)},
    }
    assert usage_of(reply, T1) == Usage(memory_mib=345, cpu_percent=12.3, at=T1)
    assert machine_of(reply) == Machine(available_mib=9216, total_mib=16384, cpu_percent=5.0)


def test_a_reply_without_readings_makes_none() -> None:
    # ipykernel 在没有 psutil 的环境里只回答 hostname、pid 与 cpu_count。
    assert usage_of({"hostname": "h", "pid": 1, "cpu_count": 8}, T1) is None
    assert machine_of({"hostname": "h", "pid": 1, "cpu_count": 8}) is None
