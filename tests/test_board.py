"""看板：一轮读数怎样落到行上，usage_request 的回答怎样译成一行（docs/spec.rst 的"对象 board"）。"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Any

import pytest
from hypermorph import ObjectHandle, PythonClient, Runtime

from kernel_wait.board import Board, Machine, Round, Usage, machine_of, usage_of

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


def usage(pid: int, memory_mib: int, at: datetime) -> Usage:
    return Usage(pid=pid, memory_mib=memory_mib, cpu_percent=1.0, at=at)


MACHINE = Machine(available_mib=9000, total_mib=16000, cpu_percent=3.0)


async def rows(handle: ObjectHandle[Any]) -> dict[str, Any]:
    return (await handle.snapshot()).to_dict()["kernels"]


async def test_a_round_puts_each_answer_on_its_own_row() -> None:
    async with board() as (runtime, instance, handle):
        await runtime.submit(
            instance._record,
            Round(frozenset({"build", "train"}), {"build": usage(1, 40, T1), "train": usage(2, 345, T1)}, MACHINE),
        )
        assert await rows(handle) == {"build": usage(1, 40, T1), "train": usage(2, 345, T1)}
        assert (await handle.snapshot()).to_dict()["machine"] == MACHINE


async def test_a_kernel_that_did_not_answer_in_time_keeps_its_last_reading() -> None:
    async with board() as (runtime, instance, handle):
        await runtime.submit(
            instance._record,
            Round(frozenset({"build", "train"}), {"build": usage(1, 40, T1), "train": usage(2, 345, T1)}, MACHINE),
        )
        await runtime.submit(instance._record, Round(frozenset({"build", "train"}), {"build": usage(1, 41, T2)}, None))
        assert await rows(handle) == {"build": usage(1, 41, T2), "train": usage(2, 345, T1)}
        assert (await handle.snapshot()).to_dict()["machine"] == MACHINE


async def test_a_kernel_no_longer_idle_or_busy_loses_its_row() -> None:
    async with board() as (runtime, instance, handle):
        await runtime.submit(
            instance._record,
            Round(frozenset({"build", "train"}), {"build": usage(1, 40, T1), "train": usage(2, 345, T1)}, MACHINE),
        )
        await runtime.submit(instance._record, Round(frozenset({"build"}), {"build": usage(1, 40, T2)}, MACHINE))
        assert list(await rows(handle)) == ["build"]


def test_a_usage_reply_becomes_a_row_in_mebibytes() -> None:
    reply = {
        "pid": 4242,
        "kernel_memory": 345 * (1 << 20),
        "kernel_cpu": 12.34,
        "host_cpu_percent": 5.0,
        "host_virtual_memory": {"available": 9 * (1 << 30), "total": 16 * (1 << 30)},
    }
    assert usage_of(reply, T1) == Usage(pid=4242, memory_mib=345, cpu_percent=12.3, at=T1)
    assert machine_of(reply) == Machine(available_mib=9216, total_mib=16384, cpu_percent=5.0)


def test_a_reply_without_readings_makes_no_row() -> None:
    # ipykernel 在没有 psutil 的环境里只回答 hostname、pid 与 cpu_count。
    assert usage_of({"hostname": "h", "pid": 1, "cpu_count": 8}, T1) is None
    assert machine_of({"hostname": "h", "pid": 1, "cpu_count": 8}) is None
