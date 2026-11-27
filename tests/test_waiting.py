"""等待的四种醒法：在本地 Runtime 里打开一个小对象，用真实的观察会话核对 wait（docs/spec.rst 的"观察者的等"）。"""

from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from typing import Any

import anyio
import pytest
from hypermorph import LiveObject, ObjectGroup, ObjectHandle, PythonClient, Runtime, modifies

from kernel_wait import waiting

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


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
    async with lamp() as (_, handle), anyio.create_task_group() as tasks:

        async def press() -> None:
            await handle.brighten()

        tasks.start_soon(press)
        with anyio.fail_after(5):
            woke = await waiting.wait(handle, lambda state: state["level"] >= 1, timeout=60, silence=60)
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

    woke: waiting.Wakeup | None = None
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


def kernel_state(
    *, status: str = "busy", ticket: str = "cell-1", cell_status: str = "running", watches: dict[str, Any] | None = None
) -> dict[str, Any]:
    return {
        "status": status,
        "cell": {"ticket": ticket, "number": None, "source": "x", "status": cell_status, "error": None},
        "output": "a\nb\n",
        "watches": watches or {},
    }


def test_is_idle() -> None:
    assert waiting.is_idle(kernel_state(status="idle"))
    assert not waiting.is_idle(kernel_state(status="busy"))


def test_cell_finished_when_it_ends_or_a_later_cell_took_the_slot() -> None:
    finished = waiting.cell_finished("cell-1")
    assert not finished(kernel_state(cell_status="queued"))
    assert not finished(kernel_state(cell_status="running"))
    assert finished(kernel_state(cell_status="error"))
    assert finished(kernel_state(cell_status="lost"))
    assert finished(kernel_state(ticket="cell-2", cell_status="running"))


def test_watch_finished_once_registered_and_no_longer_running() -> None:
    finished = waiting.watch_finished("test")
    assert not finished(kernel_state())
    assert not finished(kernel_state(watches={"test": {"status": "running", "output": "", "error": None}}))
    assert finished(kernel_state(watches={"test": {"status": "cancelled", "output": "", "error": None}}))


def test_the_cell_part_is_the_slot_and_its_output_without_the_notices() -> None:
    state = kernel_state()
    talking = state | {
        "notices": ["⚠ 体征｜可用内存跌破 2G"],
        "watches": {"w": {"status": "running", "output": "x", "error": None}},
    }
    assert waiting.cell_part(talking) == waiting.cell_part(state)
    assert waiting.cell_part(state | {"output": "a\nb\nc\n"}) != waiting.cell_part(state)
    assert waiting.cell_part(kernel_state(cell_status="ok")) != waiting.cell_part(state)


def test_the_watch_part_is_that_watch_alone() -> None:
    part = waiting.watch_part("test")
    running = {"status": "running", "output": "", "error": None}
    assert part(kernel_state()) is None
    assert part(kernel_state(watches={"test": running})) == running
    other = kernel_state(watches={"test": running, "other": running | {"output": "chatter"}})
    assert part(other) == part(kernel_state(watches={"test": running}))


def test_a_wakeup_shows_the_reason_the_cell_and_the_last_lines() -> None:
    shown = repr(waiting.Wakeup("quiet", kernel_state()))
    assert shown.splitlines() == ["Wakeup(quiet) · kernel busy", "  cell-1 running", "  │ a", "  │ b"]


def test_a_wakeup_shows_the_cell_number_once_the_kernel_gave_one() -> None:
    state = kernel_state()
    state["cell"]["number"] = 3
    assert repr(waiting.Wakeup("quiet", state)).splitlines()[1] == "  cell-1 · In[3] running"


def test_a_wakeup_shows_every_notice_apart_from_the_tail_of_the_output() -> None:
    # 输出只给尾巴；环境的话不跟着它截，单独成段。
    state = kernel_state() | {
        "output": "".join(f"line {number}\n" for number in range(20)),
        "notices": ["⚠ 体征｜可用内存跌破 2G"],
    }
    shown = repr(waiting.Wakeup("quiet", state)).splitlines()
    assert shown[2:] == [*(f"  │ line {number}" for number in range(15, 20)), "  环境｜⚠ 体征｜可用内存跌破 2G"]


def test_a_wakeup_shows_the_output_as_the_letters_a_reader_sees() -> None:
    # 输出是终端的原料；显示剥成看得见的字，规则与检查器画终端输出的相同。剥完再取最后 5 行。
    output = (
        "\x1b]0;pytest\x07\x1b[1m===== test session starts =====\x1b[0m\n"
        "collecting 1 item\r\x1b[2Kcollected 3 items\n"
        "\x1b[31mE   assert 200 == 150\n"
        "E   where 200 = water()\x1b[0m\n"
        "kept\r\n"
        "\x1b[1m\x1b[31mFAILED\x1b[0m test_shelf.py::test_water\n"
        "\x1b[3"
    )
    woke = waiting.Wakeup("reached", kernel_state() | {"output": output})
    assert repr(woke).splitlines()[2:] == [
        "  │ collected 3 items",
        "  │ E   assert 200 == 150",
        "  │ E   where 200 = water()",
        "  │ kept",
        "  │ FAILED test_shelf.py::test_water",
    ]
    assert woke.output == output


def test_glance_finished_once_the_look_is_done_or_replaced() -> None:
    finished = waiting.glance_finished("look-2")
    look = {"ticket": "look-2", "number": None, "source": "x", "status": "running", "error": None}
    assert not finished({"glance": look})
    assert finished({"glance": look | {"status": "ok"}})
    assert finished({"glance": look | {"ticket": "look-3"}})


def test_the_glance_part_is_the_look_and_its_output() -> None:
    state = kernel_state() | {
        "glance": {"ticket": "look-1", "number": None, "source": "x", "status": "running", "error": None},
        "glance_output": "",
    }
    assert waiting.glance_part(state | {"output": "more\n", "notices": ["n"]}) == waiting.glance_part(state)
    assert waiting.glance_part(state | {"glance_output": "42\n"}) != waiting.glance_part(state)


def test_a_look_page_shows_the_look_and_its_output_without_the_notices() -> None:
    state = kernel_state() | {
        "glance": {"ticket": "look-1", "number": None, "source": "x", "status": "ok", "error": None},
        "glance_output": "'epoch 3/10'\n",
        "notices": ["⚠ 体征｜可用内存跌破 2G"],
    }
    woke = waiting.Wakeup("reached", state, slot="glance")
    assert woke.output == "'epoch 3/10'\n"
    assert repr(woke).splitlines() == ["Wakeup(reached) · kernel busy", "  look-1 ok", "  │ 'epoch 3/10'"]
