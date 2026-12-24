"""等待的四种醒法，与格子头写错时在交之前就拒（:ref:`loommux 规格::观察者的等`）。

第五种，有话到了，要一台 kernel，在 ``tests/seams/test_called.py``。

在本地 Runtime 里打开一个小对象，用真实的观察会话核对 ``wait``。
"""

from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any, cast

import anyio
import pytest
from becoming import waits_then
from hypermorph import LiveObject, ObjectGroup, ObjectHandle, PythonClient, Runtime, modifies

from loommux.contract import header
from loommux.contract.estimates import Estimates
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
            woke = await waiting.wait(handle, lambda state: state["level"] >= 1, done_within=60, longest_quiet=60)
    assert (woke.reason, woke.state["level"]) == ("reached", 1)


async def test_a_change_wakes_the_waiter() -> None:
    async with lamp() as (_, handle):
        woke = await waits_then(
            lambda: waiting.wait(handle, lambda state: state["level"] >= 1, done_within=60, longest_quiet=60), handle.brighten
        )
    assert woke.reason == "reached"


async def test_nothing_new_for_a_while_is_quiet() -> None:
    async with lamp() as (_, handle):
        woke = await waiting.wait(handle, never, done_within=60, longest_quiet=0.05)
    assert woke.reason == "quiet"


async def test_steady_changes_without_the_condition_run_out_the_clock() -> None:
    async with lamp() as (_, handle), anyio.create_task_group() as tasks:

        async def keep_pressing() -> None:
            while True:
                await handle.brighten()
                await anyio.sleep(0.01)

        tasks.start_soon(keep_pressing)
        woke = await waiting.wait(handle, never, done_within=0.1, longest_quiet=60)
        tasks.cancel_scope.cancel()
        assert woke.reason == "overdue" and woke.state["level"] > 0


async def test_both_defaults_due_together_report_quiet() -> None:
    # 没写的两个默认同时到：说安静，读的人由此知道它一声没出。默认是 10 秒，这里直接给生效值。
    async with lamp() as (_, handle):
        woke = await waiting._wait(  # pyright: ignore[reportPrivateUsage]
            handle, never, watches=(), expected=Estimates(0.05, 0.05, frozenset()), since=datetime.now(UTC)
        )
    assert woke.reason == "quiet"


async def test_a_written_quiet_equal_to_done_within_only_wakes_overdue() -> None:
    # 写成一样是说这件活中途不出声：一声不出也不报安静，只报过了预计（:ref:`预估写成对工作的断言`）。
    async with lamp() as (_, handle):
        woke = await waiting.wait(handle, never, done_within=0.05, longest_quiet=0.05)
    assert woke.reason == "overdue"


def test_quiet_is_heard_unless_it_was_written_no_shorter_than_done_within() -> None:
    assert Estimates.of(30, 8).hears_quiet
    assert not Estimates.of(30, 30).hears_quiet
    assert not Estimates.of(30, 45).hears_quiet
    # 只写了安静、恰好等于默认的 10 秒，也是写的人说的。
    assert not Estimates.of(None, 10).hears_quiet
    # 没写的 10 秒不是谁的判断：只写 done_within、两个都没写，照旧听。
    assert Estimates.of(30, None).hears_quiet
    assert Estimates.of(None, None).hears_quiet


async def test_changes_outside_the_part_on_watches_do_not_keep_the_wait_awake() -> None:
    # 别处一直在变，看的那一部分不动：静默照样到。到点远在 60 秒后，结论不随机器快慢翻转。
    async with lamp() as (_, handle), anyio.create_task_group() as tasks:

        async def keep_buzzing() -> None:
            while True:
                await handle.buzz()
                await anyio.sleep(0.01)

        tasks.start_soon(keep_buzzing)
        with anyio.fail_after(30):
            woke = await waiting.wait(handle, never, done_within=60, longest_quiet=0.1, on=lambda state: state["level"])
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
            woke = await waiting.wait(handle, until, done_within=60, longest_quiet=60)

        tasks.start_soon(wait)
        with anyio.fail_after(5):
            await observing.wait()
            await objects.close("lamp")
    assert woke is not None and (woke.reason, woke.state["level"]) == ("ended", 0)


async def test_alarms_are_positive_seconds() -> None:
    # 报错用新名字：原来漏到 Hypermorph 那一层，说的是“timeout must be…”，照着写 timeout= 又被拒。
    async with lamp() as (_, handle):
        with pytest.raises(ValueError, match="done_within 要一个正的有限秒数"):
            await waiting.wait(handle, never, done_within=0)
        with pytest.raises(ValueError, match="longest_quiet 要一个正的有限秒数"):
            await waiting.wait(handle, never, longest_quiet=float("nan"))


@pytest.mark.parametrize("entry", [waiting.cell, waiting.look])
async def test_cell_and_look_check_the_estimates_before_submitting(entry: Any) -> None:
    with pytest.raises(ValueError, match="done_within 要一个正的有限秒数"):
        await entry(cast("ObjectHandle[Any]", _Untouched()), "x", done_within=-1)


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
        ("%%loommux --done-within abc\nx", {"done_within": 3}, "--done-within"),
    ],
)
async def test_cell_refuses_a_malformed_header_and_submits_nothing(source: str, given: dict[str, Any], problem: str) -> None:
    with pytest.raises(ValueError, match=problem):
        await waiting.cell(cast("ObjectHandle[Any]", _Untouched()), source, **given)


async def test_look_refuses_a_watch() -> None:
    with pytest.raises(ValueError, match="--watch"):
        await waiting.look(cast("ObjectHandle[Any]", _Untouched()), "%%loommux --watch test\nx")


def test_an_expectation_takes_the_argument_then_the_header_then_ten_seconds_and_remembers_which_were_written() -> None:
    said = header.Header(done_within=900, longest_quiet=None)
    assert Estimates.of(3, None, said) == Estimates(3, 10, frozenset({"done_within"}))
    assert Estimates.of(None, None, said) == Estimates(900, 10, frozenset({"done_within"}))
    # 没写的是默认的 10 秒，不是谁的预估：那一页不拿它对账。
    assert Estimates.of(None, None) == Estimates(10, 10, frozenset())


@pytest.mark.parametrize("entry", [waiting.cell, waiting.look, waiting.wait])
def test_timeout_is_refused_with_how_to_write_it_here(entry: Any) -> None:
    # timeout 是写等待时人人顺手的那个词：写了它，当场说这里写什么（:ref:`预估写成对工作的断言`）。
    with pytest.raises(TypeError, match="这里没有 timeout：写 done_within="):
        entry(cast("ObjectHandle[Any]", _Untouched()), **({"source": "x"} if entry is not waiting.wait else {}), timeout=5)


async def test_wait_takes_the_condition_in_one_place() -> None:
    async with lamp() as (_, handle):
        with pytest.raises(ValueError, match="只在一处说"):
            await waiting.wait(handle, never, watches=["test"])
