"""等待的四种醒法，与格子头写错时在交之前就拒（:ref:`loommux 规格::观察者的等`）。

在本地 Runtime 里打开一个小对象，用真实的观察会话核对 ``wait``。
"""

from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from types import SimpleNamespace
from typing import Any, cast

import anyio
import pytest
from becoming import waits_then
from hypermorph import LiveObject, ObjectGroup, ObjectHandle, PythonClient, Runtime, modifies

from loommux.observer import waiting
from loommux.observer.page import Wakeup


class Lamp(LiveObject):
    level: int = 0
    hum: int = 0

    @modifies("level")
    def brighten(self) -> int:
        self.level += 1
        return self.level

    @modifies("hum")
    def buzz(self) -> None:
        self.hum += 1


@asynccontextmanager
async def lamp() -> AsyncIterator[tuple[ObjectGroup, ObjectHandle[Any]]]:
    async with Runtime() as runtime, runtime.object_group() as objects, PythonClient.local(runtime) as client:
        objects.open("lamp", Lamp())
        yield objects, await client.get("lamp")


def never(state: Mapping[str, Any]) -> bool:
    return False


async def test_what_already_happened_wakes_at_once() -> None:
    async with lamp() as (_, handle):
        await handle.brighten()
        with anyio.fail_after(5):
            woke = await waiting.wait(handle, lambda state: state["level"] >= 1, timeout=60, silence=60)
    assert (woke.reason, woke.state["level"]) == ("reached", 1)


async def test_a_change_wakes_the_waiter() -> None:
    async with lamp() as (_, handle):
        woke = await waits_then(lambda: waiting.wait(handle, lambda state: state["level"] >= 1, timeout=60, silence=60), handle.brighten)
    assert woke.reason == "reached"


async def test_nothing_new_for_a_while_is_quiet() -> None:
    async with lamp() as (_, handle):
        woke = await waiting.wait(handle, never, timeout=60, silence=0.2)
    assert woke.reason == "quiet"


async def test_steady_changes_without_the_condition_run_out_the_clock() -> None:
    async with lamp() as (_, handle), anyio.create_task_group() as tasks:

        async def keep_pressing() -> None:
            while True:
                await handle.brighten()
                await anyio.sleep(0.02)

        tasks.start_soon(keep_pressing)
        woke = await waiting.wait(handle, never, timeout=0.3, silence=60)
        tasks.cancel_scope.cancel()
        assert woke.reason == "timeout" and woke.state["level"] > 0


async def test_both_alarms_due_together_report_quiet() -> None:
    async with lamp() as (_, handle):
        woke = await waiting.wait(handle, never, timeout=0.2, silence=0.2)
    assert woke.reason == "quiet"


async def test_changes_outside_the_part_on_watches_do_not_keep_the_wait_awake() -> None:
    # 别处一直在变，看的那一部分不动：静默照样到。到点远在 60 秒后，结论不随机器快慢翻转。
    async with lamp() as (_, handle), anyio.create_task_group() as tasks:

        async def keep_buzzing() -> None:
            while True:
                await handle.buzz()
                await anyio.sleep(0.02)

        tasks.start_soon(keep_buzzing)
        with anyio.fail_after(30):
            woke = await waiting.wait(handle, never, timeout=60, silence=0.2, on=lambda state: state["level"])
        tasks.cancel_scope.cancel()
        assert woke.reason == "quiet" and woke.state["hum"] > 0


async def test_an_object_that_ends_ends_the_wait() -> None:
    observing = anyio.Event()

    def until(state: Mapping[str, Any]) -> bool:
        observing.set()
        return False

    woke: Wakeup | None = None
    async with lamp() as (objects, handle), anyio.create_task_group() as tasks:

        async def wait() -> None:
            nonlocal woke
            woke = await waiting.wait(handle, until, timeout=60, silence=60)

        tasks.start_soon(wait)
        with anyio.fail_after(5):
            await observing.wait()
            await objects.close("lamp")
    assert woke is not None and (woke.reason, woke.state["level"]) == ("ended", 0)


async def test_alarms_are_positive_seconds() -> None:
    async with lamp() as (_, handle):
        with pytest.raises(ValueError):
            await waiting.wait(handle, never, timeout=0)


class _Untouched:
    """一个只交得出自己是谁的句柄：格子头写错时 cell 与 look 在交之前就报错，别的都不该被调用。

    身份是本地的（不经网络）：请求的那一行结局要写是哪台 kernel（docs/explanation/logs.rst）。
    """

    descriptor = SimpleNamespace(object_id="7")

    def __getattr__(self, name: str) -> Any:
        raise AssertionError(f"不该调用 {name}")


@pytest.mark.parametrize(
    ("source", "given", "problem"),
    [
        ("%%loommux --wai 5\nx", {}, "--wai"),
        # 给了参数，写错的格子头也不放过。
        ("%%loommux --wait abc\nx", {"timeout": 3}, "--wait"),
    ],
)
async def test_cell_refuses_a_malformed_header_and_submits_nothing(source: str, given: dict[str, Any], problem: str) -> None:
    with pytest.raises(ValueError, match=problem):
        await waiting.cell(cast("ObjectHandle[Any]", _Untouched()), source, **given)


async def test_look_refuses_a_watch() -> None:
    with pytest.raises(ValueError, match="--watch"):
        await waiting.look(cast("ObjectHandle[Any]", _Untouched()), "%%loommux --watch test\nx")


def test_an_alarm_takes_the_argument_then_the_header_then_ten_seconds() -> None:
    assert waiting._alarm(3, 900) == 3
    assert waiting._alarm(None, 900) == 900
    assert waiting._alarm(None, None) == 10


async def test_wait_takes_the_condition_in_one_place() -> None:
    async with lamp() as (_, handle):
        with pytest.raises(ValueError, match="只在一处说"):
            await waiting.wait(handle, never, watches=["test"])
