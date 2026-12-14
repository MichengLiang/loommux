"""等待的四种醒法：在本地 Runtime 里打开一个小对象，用真实的观察会话核对 wait（:ref:`loommux 规格::观察者的等`）。"""

import copy
import json
import logging
import re
import sqlite3
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from contextlib import asynccontextmanager, closing
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import anyio
import pytest
from hypermorph import LiveObject, ObjectGroup, ObjectHandle, PythonClient, Runtime, modifies
from IPython.core.history import HistoryAccessor

from loommux.contract import delivery
from loommux.contract.events import CellFinished, CellRunning, Notice, WatchFinished, WatchOutput, WatchStarted
from loommux.keeper.kernel import Kernel
from loommux.observer import conditions, waiting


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


async def waits_then(wait: Callable[[], Awaitable[waiting.Wakeup]], act: Callable[[], Awaitable[object]]) -> waiting.Wakeup:
    """先让等的一方等上，再做 ``act``，交回它醒来的那一页：醒来就证明它是被 ``act`` 叫醒的。

    Runtime 与观察都在这个进程里：``anyio.wait_all_tasks_blocked()`` 返回时，等的一方已经看过此刻的状态、停在等的地方。
    原先让 ``act`` 先睡 0.3 秒，机器慢时它可能抢在观察之前，等的一方一来就看到结果，测试空过（docs/explanation/testing.rst
    的“判据只取决于被测的树”）。
    """

    woke: waiting.Wakeup | None = None

    async def run() -> None:
        nonlocal woke
        woke = await wait()

    with anyio.fail_after(5):
        async with anyio.create_task_group() as tasks:
            tasks.start_soon(run)
            await anyio.wait_all_tasks_blocked()
            await act()
    assert woke is not None
    return woke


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
    *,
    status: str = "busy",
    ticket: str = "cell-1",
    cell_status: str = "running",
    watches: dict[str, Any] | None = None,
    full_output: bool = False,
) -> dict[str, Any]:
    return {
        "status": status,
        "cell": {
            "ticket": ticket,
            "number": None,
            "source": "x",
            "status": cell_status,
            "error": None,
            "full_output": full_output,
        },
        "output": ["a\nb\n"],
        "watches": watches or {},
    }


def test_is_idle() -> None:
    assert conditions.is_idle(kernel_state(status="idle"))
    assert not conditions.is_idle(kernel_state(status="busy"))


def test_cell_finished_when_it_ends_or_a_later_cell_took_the_slot() -> None:
    finished = conditions.cell_finished("cell-1")
    assert not finished(kernel_state(cell_status="queued"))
    assert not finished(kernel_state(cell_status="running"))
    assert finished(kernel_state(cell_status="error"))
    assert finished(kernel_state(cell_status="lost"))
    assert finished(kernel_state(ticket="cell-2", cell_status="running"))


def test_watch_finished_once_registered_and_no_longer_running() -> None:
    finished = conditions.watch_finished("test")
    assert not finished(kernel_state())
    assert not finished(kernel_state(watches={"test": {"status": "running", "output": [], "error": None}}))
    assert finished(kernel_state(watches={"test": {"status": "cancelled", "output": [], "error": None}}))


def watch(status: str = "running", *, ticket: str | None = "cell-1", output: str = "", full_output: bool = False) -> dict[str, Any]:
    return {"status": status, "output": [output] if output else [], "error": None, "ticket": ticket, "full_output": full_output}


def test_cell_settled_without_naming_waits_for_the_watches_the_cell_registered() -> None:
    settled = waiting.cell_settled("cell-1")
    assert not settled(kernel_state(cell_status="running"))
    assert settled(kernel_state(cell_status="ok"))
    assert settled(kernel_state(ticket="cell-2", cell_status="running"))
    # 不写 --watch：这一格登记的，就是它要等的。
    assert not settled(kernel_state(cell_status="ok", watches={"test": watch()}))
    assert settled(kernel_state(cell_status="ok", watches={"test": watch("ok")}))
    assert settled(kernel_state(cell_status="ok", watches={"a": watch(), "b": watch("cancelled")}))
    assert not settled(kernel_state(ticket="cell-2", watches={"test": watch()}))
    # 别的格子登记的不算：还在跑的不拖住这一格，早已结束的不一提交就把人叫醒。
    assert settled(kernel_state(cell_status="ok", watches={"other": watch(ticket="cell-0")}))
    assert not settled(kernel_state(cell_status="running", watches={"old": watch("ok", ticket="cell-0")}))


def test_cell_settled_waits_for_a_watch_the_cell_registered() -> None:
    settled = waiting.cell_settled("cell-1", ("test",))
    assert not settled(kernel_state(cell_status="running"))
    # 这一格登记完就结束了：它登记的监视还在跑，接着等。
    assert not settled(kernel_state(cell_status="ok", watches={"test": watch()}))
    assert settled(kernel_state(cell_status="ok", watches={"test": watch("ok")}))
    # 监视先于这一格结束也醒：wait -n。
    assert settled(kernel_state(cell_status="running", watches={"test": watch("error")}))


def test_cell_settled_wakes_when_the_cell_failed_or_did_not_register_the_watch() -> None:
    settled = waiting.cell_settled("cell-1", ("test",))
    assert settled(kernel_state(cell_status="error"))
    assert settled(kernel_state(cell_status="ok"))
    # 名字下是别的格子登记的旧监视：它早已结束，不能一提交就把人叫醒；这一格结束而没有登记新的，醒。
    old = {"test": watch("ok", ticket="cell-0")}
    assert not settled(kernel_state(cell_status="running", watches=old))
    assert settled(kernel_state(cell_status="ok", watches=old))


@pytest.mark.parametrize("ended", ["error", "aborted", "lost"])
def test_cell_settled_wakes_when_the_cell_failed_though_a_watch_it_registered_is_still_running(ended: str) -> None:
    # 出错的一格当场要有人看：它登记好的监视也许还要跑很久，不陪着等。
    running = {"test": watch()}
    assert not waiting.cell_settled("cell-1")(kernel_state(cell_status="ok", watches=running))
    assert waiting.cell_settled("cell-1")(kernel_state(cell_status=ended, watches=running))
    assert waiting.cell_settled("cell-1", ("test",))(kernel_state(cell_status=ended, watches=running))


def test_cell_settled_on_several_watches_wakes_on_the_first_to_end() -> None:
    settled = waiting.cell_settled("cell-1", ("a", "b"))
    assert not settled(kernel_state(cell_status="ok", watches={"a": watch(), "b": watch()}))
    assert settled(kernel_state(cell_status="ok", watches={"a": watch(), "b": watch("cancelled")}))
    assert settled(kernel_state(cell_status="ok", watches={"a": watch()}))


def test_cell_settled_after_being_overtaken_looks_at_the_watches() -> None:
    settled = waiting.cell_settled("cell-1", ("test",))
    assert not settled(kernel_state(ticket="cell-2", watches={"test": watch()}))
    assert settled(kernel_state(ticket="cell-2", watches={"test": watch("ok")}))
    assert settled(kernel_state(ticket="cell-2"))


def test_a_cell_does_not_wait_for_the_appointments_and_services_it_registered() -> None:
    # 登记它们就是说此刻不等（:ref:`约定与安灯：活过了等待的监视`）。
    settled = waiting.cell_settled("cell-1")
    kept = {"later": watch() | {"kind": "appointment"}, "web": watch() | {"kind": "service"}}
    assert settled(kernel_state(cell_status="ok", watches=kept))
    assert not settled(kernel_state(cell_status="ok", watches=kept | {"test": watch() | {"kind": "plain"}}))
    assert conditions.registered_by("cell-1", kernel_state(watches=kept | {"test": watch() | {"kind": "plain"}})) == ("test",)


def test_a_page_draws_each_named_watch_after_the_cell() -> None:
    state = kernel_state(cell_status="ok") | {"output": ["registered\n"]}
    state["watches"] = {
        "test": watch("ok", output="3 passed\n"),
        "train": watch(output="".join(f"epoch {i}\n" for i in range(9))),
        "old": watch("ok", ticket="cell-0", output="stale\n"),
    }
    woke = waiting.Wakeup("reached", state, ticket="cell-1", watches=("test", "train", "old", "never"))
    assert repr(woke).splitlines() == [
        "cell-1:",
        "registered",
        "watch test:",
        "3 passed",
        "watch train · 还在跑:",
        *(f"epoch {i}" for i in range(4, 9)),
        "watch old · 这一格没有登记它",
        "watch never · 这一格没有登记它",
    ]


def test_every_output_turned_into_a_prompt_is_logged_with_where_whose_and_how_long(caplog: pytest.LogCaptureFixture) -> None:
    state = kernel_state(cell_status="ok") | {"output": [ROWS], "watches": {"test": watch("ok", output=ROWS)}}
    state["cell"]["number"] = 3
    with caplog.at_level(logging.INFO):
        repr(waiting.Wakeup("reached", state, ticket="cell-1", watches=("test",)))
    assert [(record.event, record.fields) for record in caplog.records] == [  # pyright: ignore[reportAttributeAccessIssue]
        ("page.omitted", {"ticket": "cell-1", "where": where, "tokens": delivery.tokens(ROWS)}) for where in ("In [3]", "watch test")
    ]


def test_a_page_drawn_again_says_whether_it_was_omitted_and_logs_nothing(caplog: pytest.LogCaptureFixture) -> None:
    # 人翻历史时看的那一页：没有谁醒来，所以不记日志，只把有没有省略交回去。
    with caplog.at_level(logging.INFO):
        pages = [waiting.redrawn(timed("running", started=0) | {"output": ["a\n"]}, T0 + timedelta(seconds=7))]
        pages.append(waiting.redrawn(timed("ok") | {"output": [ROWS]}, T0))
    assert pages == [(["In [3] · 7.0 s · 还在跑:\na"], False), (["In [3]:\n" + delivery.omitted_cell(ROWS, 3)], True)]
    assert caplog.records == []


def test_a_watch_over_the_limit_is_delivered_as_its_prompt_unless_it_was_registered_for_full_output() -> None:
    state = kernel_state(cell_status="ok") | {"output": []}
    state["watches"] = {"test": watch("error", output=ROWS) | {"error": "RuntimeError: boom"}}
    lines = repr(waiting.Wakeup("reached", state, ticket="cell-1", watches=("test",))).splitlines()
    assert lines == [
        "cell-1",
        "watch test · RuntimeError: boom:",
        "输出已省略：3,000 行，18,000 字，17.58 KiB；超过 8,192 token 的上限。",
        *delivery.omitted_watch(ROWS, "test").splitlines()[1:],
    ]
    state["watches"]["test"]["full_output"] = True
    whole = repr(waiting.Wakeup("reached", state, ticket="cell-1", watches=("test",))).splitlines()
    assert whole[2:] == ["row 1"] * 3000


def test_the_cell_part_is_the_slot_and_its_output_without_the_notices() -> None:
    state = kernel_state()
    talking = state | {
        "notices": ["⚠ 体征｜可用内存跌破 2G"],
        "watches": {"w": {"status": "running", "output": ["x"], "error": None}},
    }
    assert waiting.cell_part(talking) == waiting.cell_part(state)
    assert waiting.cell_part(state | {"output": ["a\nb\nc\n"]}) != waiting.cell_part(state)
    assert waiting.cell_part(kernel_state(cell_status="ok")) != waiting.cell_part(state)


def test_the_watch_part_is_that_watch_alone() -> None:
    part = waiting.watch_part("test")
    running = {"status": "running", "output": [], "error": None}
    assert part(kernel_state()) is None
    assert part(kernel_state(watches={"test": running})) == running
    other = kernel_state(watches={"test": running, "other": running | {"output": ["chatter"]}})
    assert part(other) == part(kernel_state(watches={"test": running}))


def test_the_parts_of_several_named_watches_move_when_any_of_them_does() -> None:
    # 点名等它们时，静默的闹钟看的是这几个：哪一个有了新输出都重拨，没点名的不算。
    parts = waiting.watch_parts(("a", "b"))
    before = kernel_state(watches={"a": watch(), "b": watch(), "c": watch()})
    for name, moved in (("a", True), ("b", True), ("c", False)):
        after = before | {"watches": before["watches"] | {name: watch(output="more\n")}}
        assert (parts(after) != parts(before)) is moved, name


def test_a_running_cell_says_it_is_still_running_and_how_long_it_has_been_silent() -> None:
    # 元信息只在第一行；下面原样，不缩进、不加竖线。静默醒来时说多久没有新输出，那是这次等待的静默闹钟。
    assert repr(waiting.Wakeup("quiet", kernel_state(), silence=35)).splitlines() == ["cell-1 · 还在跑，35 s 没有新输出:", "a", "b"]
    assert repr(waiting.Wakeup("timeout", kernel_state(), silence=35)).splitlines() == ["cell-1 · 还在跑:", "a", "b"]


def test_a_wakeup_shows_the_cell_number_once_the_kernel_gave_one() -> None:
    state = kernel_state()
    state["cell"]["number"] = 3
    assert repr(waiting.Wakeup("timeout", state)).splitlines()[0] == "In [3] · 还在跑:"


def test_a_wakeup_puts_every_notice_in_an_envelope_after_the_output() -> None:
    # 还在跑的一格只给尾巴；环境的话不跟着它截，装在信封里放在最后。
    state = kernel_state() | {
        "output": ["".join(f"line {number}\n" for number in range(20))],
        "notices": ["⚠ 体征｜可用内存跌破 2G", "两行的\n一句话"],
    }
    shown = repr(waiting.Wakeup("quiet", state)).splitlines()
    assert shown[1:] == [
        *(f"line {number}" for number in range(15, 20)),
        "<notice>",
        "⚠ 体征｜可用内存跌破 2G",
        "两行的",
        "一句话",
        "</notice>",
    ]


ROWS = "row 1\n" * 3000  # 12,000 个 o200k token：3,000 行、18,000 字


def test_a_finished_cell_within_the_limit_is_delivered_whole() -> None:
    # 结束了的一格不再只给尾巴：8,192 token 以内整段交出。
    state = kernel_state(cell_status="ok") | {"output": ["".join(f"line {number}\n" for number in range(20))]}
    assert repr(waiting.Wakeup("reached", state)).splitlines() == ["cell-1:", *(f"line {number}" for number in range(20))]


def test_a_finished_cell_over_the_limit_is_delivered_as_a_prompt_while_its_output_stays() -> None:
    state = kernel_state(cell_status="error")
    state |= {
        "output": [ROWS],
        "cell": state["cell"] | {"number": 4, "error": "ZeroDivisionError: division by zero"},
    }
    woke = waiting.Wakeup("reached", state)
    # 输出换成提示语时回溯看不见，错误写在第一行，不随着省略。原文不动。
    assert repr(woke).splitlines() == [
        "In [4] · ZeroDivisionError: division by zero:",
        "输出已省略：3,000 行，18,000 字，17.58 KiB；超过 8,192 token 的上限。",
        *delivery.omitted_cell(ROWS, 4).splitlines()[1:],
    ]
    assert woke.output == ROWS


def test_a_failed_cell_shown_whole_leaves_the_error_to_its_traceback() -> None:
    state = kernel_state(cell_status="error")
    traceback = "Traceback (most recent call last)\n  ...\nZeroDivisionError: division by zero\n"
    state |= {"output": [traceback], "cell": state["cell"] | {"number": 4, "error": "ZeroDivisionError: division by zero"}}
    # 回溯的最后一行就是那句错误，第一行不写第二遍。
    assert repr(waiting.Wakeup("reached", state)).splitlines() == ["In [4]:", *traceback.splitlines()]


def test_a_cell_submitted_with_full_output_is_delivered_whole_over_the_limit() -> None:
    state = kernel_state(cell_status="ok", full_output=True) | {"output": [ROWS]}
    assert repr(waiting.Wakeup("reached", state)).splitlines()[1:] == ["row 1"] * 3000


def test_a_failed_cell_delivered_whole_by_request_leaves_the_error_to_its_traceback() -> None:
    # 说了 --full-output 的一格再长也整段交出，回溯看得见，第一行就不写第二遍。
    state = kernel_state(cell_status="error", full_output=True)
    state |= {"output": [ROWS], "cell": state["cell"] | {"number": 4, "error": "ZeroDivisionError: division by zero"}}
    assert repr(waiting.Wakeup("reached", state)).splitlines()[0] == "In [4]:"


def test_a_running_cell_over_the_limit_still_shows_its_last_lines() -> None:
    # 还在跑的那一格没有产出可交：最后几行是进度，不换成提示语。
    state = kernel_state() | {"output": [ROWS]}
    assert repr(waiting.Wakeup("timeout", state)).splitlines()[1:] == ["row 1"] * 5


def test_each_line_of_progress_is_cut_at_two_hundred_letters() -> None:
    state = kernel_state() | {"output": ["长" * 200 + "\n" + "长" * 201 + "\n"]}
    assert repr(waiting.Wakeup("timeout", state)).splitlines()[1:] == ["长" * 200] * 2


def test_the_limit_counts_the_letters_a_reader_sees() -> None:
    # 进度条一遍遍重写同一行：原样远超上界，看得见的只有最后一行。
    bar = "".join(f"\r\x1b[32m训练 {i:4d}/2000 |{'█' * (i // 100)}| loss {1 / (i + 1):.4f}\x1b[0m" for i in range(2000))
    state = kernel_state(cell_status="ok") | {"output": [bar + "\n"]}
    assert repr(waiting.Wakeup("reached", state)).splitlines()[1:] == ["训练 1999/2000 |███████████████████| loss 0.0005"]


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
    woke = waiting.Wakeup("reached", kernel_state() | {"output": [output]})
    assert repr(woke).splitlines()[1:] == [
        "collected 3 items",
        "E   assert 200 == 150",
        "E   where 200 = water()",
        "kept",
        "FAILED test_shelf.py::test_water",
    ]
    assert woke.output == output


def test_glance_finished_once_the_look_is_done_or_replaced() -> None:
    finished = waiting.glance_finished("look-2")
    look = {"ticket": "look-2", "number": None, "source": "x", "status": "running", "error": None, "full_output": False}
    assert not finished({"glance": look | {"status": "queued"}})
    assert not finished({"glance": look})
    assert finished({"glance": look | {"status": "ok"}})
    assert finished({"glance": look | {"ticket": "look-3"}})


def test_the_glance_part_is_the_look_and_its_output() -> None:
    state = kernel_state() | {
        "glance": {"ticket": "look-1", "number": None, "source": "x", "status": "running", "error": None, "full_output": False},
        "glance_output": [],
    }
    assert waiting.glance_part(state | {"output": ["more\n"], "notices": ["n"]}) == waiting.glance_part(state)
    assert waiting.glance_part(state | {"glance_output": ["42\n"]}) != waiting.glance_part(state)


def test_a_look_page_shows_the_look_and_its_output_without_the_notices() -> None:
    state = kernel_state() | {
        "glance": {"ticket": "look-1", "number": None, "source": "x", "status": "ok", "error": None, "full_output": False},
        "glance_output": ["'epoch 3/10'\n"],
        "notices": ["⚠ 体征｜可用内存跌破 2G"],
    }
    woke = waiting.Wakeup("reached", state, slot="glance")
    assert woke.output == "'epoch 3/10'\n"
    assert repr(woke).splitlines() == ["看一眼:", "'epoch 3/10'"]


def test_a_look_over_the_limit_points_at_its_own_output() -> None:
    state = kernel_state() | {
        "glance": {"ticket": "look-1", "number": None, "source": "x", "status": "ok", "error": None, "full_output": False},
        "glance_output": [ROWS],
    }
    assert repr(waiting.Wakeup("reached", state, slot="glance")).splitlines()[1:] == [
        "输出已省略：3,000 行，18,000 字，17.58 KiB；超过 8,192 token 的上限。",
        "如果要完整读：再看一眼，第一行写 %%loommux --full-output。",
        "如果不确定要不要全读：在这一眼的代码里只取需要的那一段，切片、搜索用 Python。",
    ]


def recalled(output: list[Any] | None, **cell: Any) -> dict[str, Any]:
    """从历史里取回的 In [3]（keeper/state.py 的 Entry），跑了 2 秒。"""

    ran = {"status": "ok", "error": None, "full_output": False, "started": T0, "finished": T0 + timedelta(seconds=2), "notices": []}
    return {"number": 3, "ticket": "cell-7", "source": "x", "output": output} | ran | cell


def test_a_page_overtaken_by_a_later_cell_draws_its_own_cell_from_the_history() -> None:
    state = kernel_state(ticket="cell-8") | {"notices": ["属于 cell-8 的话"]}
    woke = waiting.Wakeup("reached", state, ticket="cell-7", entry=recalled(["mine\n"]))
    assert woke.output == "mine\n"
    # 状态里的环境的话属于后来那一格，不画。
    assert repr(woke).splitlines() == ["In [3] · 2.0 s · 之后 cell-8 已交进来:", "mine"]
    state["cell"]["number"] = 4
    assert repr(woke).splitlines()[0] == "In [3] · 2.0 s · 之后 In [4] 已交进来:"


def test_a_recalled_cell_is_delivered_as_its_submitter_said() -> None:
    # 槽位上的 full_output 是后来那一格的；取回的那一格照交它时说的交付。
    state = kernel_state(ticket="cell-8", full_output=True)
    limited = repr(waiting.Wakeup("reached", state, ticket="cell-7", entry=recalled([ROWS]))).splitlines()
    assert limited[1].startswith("输出已省略：3,000 行") and "Outputs[3]" in limited[2]
    whole = repr(waiting.Wakeup("reached", state, ticket="cell-7", entry=recalled([ROWS], full_output=True))).splitlines()
    assert whole[1:] == ["row 1"] * 3000


def test_a_recalled_cell_says_how_it_went_and_what_it_was_told() -> None:
    # 回溯随输出一起换成了提示语：第一行不写，读的人就看不出它失败了。
    state = kernel_state(ticket="cell-8")
    entry = recalled([ROWS], status="error", error="ZeroDivisionError: division by zero", notices=["内存紧"])
    page = repr(waiting.Wakeup("reached", state, ticket="cell-7", entry=entry)).splitlines()
    assert page[0] == "In [3] · 2.0 s · ZeroDivisionError: division by zero · 之后 cell-8 已交进来:"
    assert page[-3:] == ["<notice>", "内存紧", "</notice>"]


def test_a_page_overtaken_says_when_the_output_is_not_written_yet_or_gone() -> None:
    state = kernel_state(ticket="cell-8")
    assert repr(waiting.Wakeup("reached", state, ticket="cell-7", entry=recalled(None))).splitlines() == [
        "In [3] · 2.0 s · 输出还没写进历史 · 之后 cell-8 已交进来"
    ]
    assert repr(waiting.Wakeup("reached", state, ticket="cell-7")).splitlines() == ["cell-7 · 已被 cell-8 覆盖，不在这一生的历史里，取不回"]


def test_a_page_whose_cell_is_still_in_the_slot_is_drawn_from_the_slot() -> None:
    woke = waiting.Wakeup("reached", kernel_state(cell_status="ok"), ticket="cell-1")
    assert woke.overtaken_by is None
    assert repr(woke).splitlines()[0] == "cell-1:"


T0 = datetime(2026, 11, 28, 12, 0, tzinfo=UTC)


def timed(cell_status: str, **times: float) -> dict[str, Any]:
    """一格 In [3]，开始与结束（或醒来）的时刻以 T0 后的秒数给出。"""

    state = kernel_state(cell_status=cell_status)
    state["cell"] |= {"number": 3} | {name: T0 + timedelta(seconds=seconds) for name, seconds in times.items()}
    return state


def test_the_first_line_carries_how_long_it_took() -> None:
    # 写法同 loommux 0.4：不到一秒写毫秒，一秒以上一位小数的秒，不换算成分钟。
    assert repr(waiting.Wakeup("reached", timed("ok", started=0, finished=1.234))).splitlines()[0] == "In [3] · 1.2 s:"
    assert repr(waiting.Wakeup("reached", timed("ok", started=0, finished=0.012))).splitlines()[0] == "In [3] · 12 ms:"
    assert repr(waiting.Wakeup("reached", timed("ok", started=0, finished=600))).splitlines()[0] == "In [3] · 600.0 s:"
    # 还在跑的从醒来那一刻算：这一页画的是醒来时的样子。
    running = waiting.Wakeup("quiet", timed("running", started=0), silence=35, at=T0 + timedelta(seconds=47.3))
    assert repr(running).splitlines()[0] == "In [3] · 47.3 s · 还在跑，35 s 没有新输出:"
    # 隔着 HTTP 的快照里，时刻是 ISO 8601 的文字。
    remote = timed("ok")
    remote["cell"] |= {"started": T0.isoformat(), "finished": (T0 + timedelta(seconds=2)).isoformat()}
    assert repr(waiting.Wakeup("reached", remote)).splitlines()[0] == "In [3] · 2.0 s:"


@pytest.mark.parametrize(("seconds", "written"), [(0.999, "999 ms"), (0.9996, "1.0 s"), (1.0, "1.0 s")])
def test_milliseconds_are_written_until_they_round_to_a_whole_second(seconds: float, written: str) -> None:
    assert repr(waiting.Wakeup("reached", timed("ok", started=0, finished=seconds))).splitlines()[0] == f"In [3] · {written}:"


def test_a_cell_that_did_not_run_says_why_under_its_ticket() -> None:
    assert repr(waiting.Wakeup("timeout", kernel_state(cell_status="queued"))) == "cell-1 · 排队，还没开始执行"
    assert repr(waiting.Wakeup("reached", kernel_state(cell_status="aborted"))) == "cell-1 · 没有执行，kernel 中止了它"


def test_a_lost_cell_says_why() -> None:
    dead = timed("lost") | {"status": "dead", "error": "进程自己退出了，退出码 3"}
    assert repr(waiting.Wakeup("reached", dead)).splitlines() == ["In [3] · 丢了：进程自己退出了，退出码 3:", "a", "b"]
    assert repr(waiting.Wakeup("reached", timed("lost") | {"status": "idle"})).splitlines()[0] == "In [3] · 丢了：kernel 重启了:"
    recycled = timed("lost") | {"status": "stopping"}
    assert repr(waiting.Wakeup("reached", recycled)).splitlines()[0] == "In [3] · 丢了：kernel 被回收:"
    # 没能启动时丢的，也写 kernel 的 error；别的状态下 error 是别的事，不当作原因。
    failed = timed("lost") | {"status": "failed", "error": "systemd-run: boom"}
    assert repr(waiting.Wakeup("reached", failed)).splitlines()[0] == "In [3] · 丢了：systemd-run: boom:"
    stopping = recycled | {"error": "进程自己退出了，退出码 3"}
    assert repr(waiting.Wakeup("reached", stopping)).splitlines()[0] == "In [3] · 丢了：kernel 被回收:"
    # 等的期间被回收：对象结束了，第一行已经说了回收，不再加一遍。
    assert repr(waiting.Wakeup("ended", recycled)).splitlines()[0] == "In [3] · 丢了：kernel 被回收:"


def test_a_recycled_kernel_is_said_on_the_first_line() -> None:
    shown = repr(waiting.Wakeup("ended", timed("ok", started=0, finished=1) | {"status": "stopping"})).splitlines()
    assert shown[0] == "In [3] · 1.0 s · kernel 已被回收:"
    assert repr(waiting.Wakeup("ended", {"status": "stopping", "cell": None, "watches": {}})) == "kernel 正在回收"


def test_a_main_shell_without_a_cell_says_what_the_kernel_is_doing() -> None:
    def page(status: str, error: str | None = None) -> str:
        return repr(waiting.Wakeup("reached", {"status": status, "error": error, "cell": None, "watches": {}}))

    assert page("idle") == "kernel 空闲，这一生还没交过格子"
    assert page("starting") == "kernel 还在启动"
    assert page("restarting") == "kernel 还在重启"
    assert page("failed", "systemd-run: boom") == "kernel 没能启动：systemd-run: boom"
    assert page("dead", "进程自己退出了，退出码 3") == "kernel 进程已退出：进程自己退出了，退出码 3"


def test_a_watch_section_says_how_it_ended() -> None:
    state = kernel_state(cell_status="ok") | {"output": []}
    state["watches"] = {
        "w": watch("cancelled") | {"started": T0, "finished": T0 + timedelta(seconds=3)},
        "e": watch("error", output="Traceback\n") | {"error": "RuntimeError: boom"},
    }
    assert repr(waiting.Wakeup("reached", state, ticket="cell-1", watches=("w", "e"))).splitlines() == [
        "cell-1",
        "watch w · 3.0 s · 被取消",
        "watch e:",
        "Traceback",
    ]


def andon(number: int = 2, **watches: dict[str, Any]) -> dict[str, Any]:
    """第 ``number`` 格刚跑完、没有输出的那一页的状态，带着这些监视。"""

    state = kernel_state(cell_status="ok", ticket=f"cell-{number}") | {"output": []}
    state["cell"]["number"] = number
    state["watches"] = watches
    return state


def page(state: dict[str, Any], seconds: float, **said: Any) -> list[str]:  # noqa: ANN401
    return repr(waiting.Wakeup("reached", state, at=T0 + timedelta(seconds=seconds), **said)).splitlines()


EPOCHS = "".join(f"epoch {i}\n" for i in range(9))


def test_a_watch_past_its_time_lights_on_every_page_until_someone_handles_it() -> None:
    pending = watch(ticket="cell-1", output=EPOCHS) | {"kind": "plain", "remind": T0, "started": T0}
    assert page(andon(train=pending), 30, ticket="cell-2") == [
        "In [2]",
        "<notice>",
        "⏰ watch train · 30.0 s · 待处理:",
        *(f"epoch {i}" for i in range(4, 9)),
        "</notice>",
    ]
    # wait 等来的那一页（只画点名的监视）也亮：画页面的人顺带看一眼本子。
    state = andon(train=pending, test=watch("ok", ticket="cell-2", output="3 passed\n"))
    drawn = page(state, 30, watches=("test",))
    assert "⏰ watch train · 30.0 s · 待处理:" in drawn and drawn[-1] == "</notice>", drawn


def test_a_watch_does_not_light_before_its_time_nor_where_it_is_already_drawn_nor_on_the_page_of_its_cell() -> None:
    later = watch(ticket="cell-1", output=EPOCHS) | {"kind": "appointment", "remind": T0 + timedelta(seconds=90), "started": T0}
    assert page(andon(later=later), 30, ticket="cell-2") == ["In [2]"]
    due = later | {"remind": T0}
    # 点名等它的那一页本来就画它；登记它的那一格的那一页刚把它交出去。
    assert "⏰" not in "\n".join(page(andon(later=due), 30, watches=("later",)))
    assert page(andon(1, later=due), 30, ticket="cell-1") == ["In [1]"]
    # 服务不会成为待处理，已经结束的也不会：它的结局由信来说。
    assert page(andon(web=due | {"kind": "service"}), 30, ticket="cell-2") == ["In [2]"]
    assert page(andon(done=due | {"status": "cancelled"}), 30, ticket="cell-2") == ["In [2]"]


def test_a_watch_lights_from_the_very_moment_it_was_kept_for_and_each_one_has_its_own_lamp() -> None:
    due = watch(ticket="cell-1") | {"kind": "appointment", "remind": T0 + timedelta(seconds=30), "started": T0}
    state = andon(a=due, b=due)
    assert page(state, 29.9, ticket="cell-2") == ["In [2]"]
    assert page(state, 30, ticket="cell-2") == [
        "In [2]",
        "<notice>",
        "⏰ watch a · 30.0 s · 待处理",
        "⏰ watch b · 30.0 s · 待处理",
        "</notice>",
    ]


def test_a_watch_does_not_light_on_the_page_of_the_cell_that_moved_it_nor_once_its_cancel_was_asked_for() -> None:
    # 那一格刚把它交代过：改约它的那一页不亮，下一页照常亮；取消从请求那一刻起就算处理过（2026-12-03 走一遍实测）。
    due = watch(ticket="cell-1", output=EPOCHS) | {"kind": "appointment", "remind": T0, "started": T0, "reminded_by": "cell-2"}
    assert page(andon(train=due), 30, ticket="cell-2") == ["In [2]"]
    assert "⏰ watch train" in "\n".join(page(andon(3, train=due), 30, ticket="cell-3"))
    asked = due | {"reminded_by": None, "cancelling": True}
    assert page(andon(3, train=asked), 30, ticket="cell-3") == ["In [3]"]


def test_a_watch_that_ended_by_itself_is_delivered_once_as_a_letter_on_the_page_of_its_cell() -> None:
    ended = {"started": T0, "finished": T0 + timedelta(seconds=70), "kind": "appointment"}
    state = andon(
        check=watch("ok", ticket="cell-1", output="FAILED test_a\n1 failed\n") | ended | {"belongs": "cell-2"},
        boom=watch("error", ticket="cell-1", output="Traceback\n") | ended | {"belongs": "cell-2", "error": "RuntimeError: x"},
        gone=watch("cancelled", ticket="cell-1") | ended | {"belongs": "cell-2"},
        old=watch("ok", ticket="cell-1", output="stale\n") | ended | {"belongs": "cell-1"},
    )
    state["notices"] = ["· 体征｜平静"]
    assert page(state, 80, ticket="cell-2") == [
        "In [2]",
        "<notice>",
        "· 体征｜平静",
        "📬 watch check · 70.0 s:",
        "FAILED test_a",
        "1 failed",
        "📬 watch boom · 70.0 s:",
        "Traceback",
        "</notice>",
    ]
    # 这一页已经画了它（这一格登记、点名等它）：信不再送一次。
    drawn = page(state | {"watches": {"check": state["watches"]["check"] | {"ticket": "cell-2"}}}, 80, ticket="cell-2", watches=("check",))
    assert "📬" not in "\n".join(drawn)
    # 等它的那次调用已经画过它（守护者记着送到了）：同样不送。
    seen = state | {"watches": {"check": state["watches"]["check"] | {"delivered": True}}}
    assert "📬" not in "\n".join(page(seen, 80, ticket="cell-2"))


def test_a_letter_over_the_limit_is_delivered_as_the_prompt_of_its_watch() -> None:
    ended = {"started": T0, "finished": T0 + timedelta(seconds=5), "kind": "appointment", "belongs": "cell-2"}
    state = andon(check=watch("ok", ticket="cell-1", output=ROWS) | ended)
    assert page(state, 80, ticket="cell-2")[2:-1] == ["📬 watch check · 5.0 s:", *delivery.omitted_watch(ROWS, "check").splitlines()]


def _drawn_twice() -> dict[str, Any]:
    """第 2 格登记了 test、点名等它；它跑着时 short 自己结束了，结局归它。"""

    ended = {"started": T0, "finished": T0 + timedelta(seconds=1), "kind": "appointment"}
    return andon(
        short=watch("ok", ticket="cell-2", output="done\n") | ended | {"belongs": "cell-2"},
        test=watch("ok", ticket="cell-2", output="3 passed\n") | ended,
    )


def test_a_page_names_the_endings_it_drew_named_or_as_letters() -> None:
    state = _drawn_twice()
    assert waiting.Wakeup("reached", state, ticket="cell-2", watches=("test",)).endings == ["test", "short"]
    # 守护者已经记着送到了的不再报。
    seen = state | {"watches": {name: w | {"delivered": True} for name, w in state["watches"].items()}}
    assert waiting.Wakeup("reached", seen, ticket="cell-2", watches=("test",)).endings == []
    # 只画监视的那一页（wait 点名）、一眼的那一页、画取回的那一格的那一页上没有信。
    assert waiting.Wakeup("reached", state, watches=("test",)).endings == ["test"]
    assert waiting.Wakeup("reached", state, slot="glance").endings == []
    assert waiting.Wakeup("reached", state, ticket="cell-1").endings == []


def test_a_named_watch_the_cell_did_not_register_is_not_drawn_so_its_letter_and_lamp_stay() -> None:
    # 格子头点名了别的格子登记的监视：那一页只写一行“这一格没有登记它”，没画它的那一段，信与 ⏰ 照旧。改之前按“点名了”
    # 算画过：信被压掉、也不报，再交一格它就随监视退场了（2026-12-12 审读）。
    ended = {"started": T0, "finished": T0 + timedelta(seconds=5), "kind": "plain"}
    state = andon(
        x=watch("ok", ticket="cell-1", output="done\n") | ended | {"belongs": "cell-2"},
        train=watch(ticket="cell-1", output="epoch 1\n") | {"kind": "appointment", "remind": T0, "started": T0},
    )
    woke = waiting.Wakeup("reached", state, ticket="cell-2", watches=("x", "train"), at=T0 + timedelta(seconds=30))
    lines = repr(woke).splitlines()
    assert "watch x · 这一格没有登记它" in lines and "📬 watch x · 5.0 s:" in lines
    assert "⏰ watch train · 30.0 s · 待处理:" in lines
    assert woke.endings == ["x"]


_HEAD = re.compile(r"^(?:📬 )?watch (\S+?)(?::| ·)")


def test_the_endings_a_page_reports_are_exactly_the_endings_it_drew() -> None:
    # 报送到的与画出来的是同一件事：每一种页面上，endings 等于这一页画成一段、结局是 ok 或 error、还没送到的那些监视。
    ended = {"started": T0, "finished": T0 + timedelta(seconds=1), "kind": "appointment"}
    state = andon(
        test=watch("ok", ticket="cell-2", output="3 passed\n") | ended,
        short=watch("ok", ticket="cell-2", output="done\n") | ended | {"belongs": "cell-2"},
        x=watch("error", ticket="cell-1", output="Traceback\n") | ended | {"belongs": "cell-2"},
        seen=watch("ok", ticket="cell-2", output="old\n") | ended | {"belongs": "cell-2", "delivered": True},
        gone=watch("cancelled", ticket="cell-2") | ended | {"belongs": "cell-2"},
        busy=watch(ticket="cell-2", output="epoch 1\n") | {"kind": "plain", "started": T0},
    )
    pages = [
        waiting.Wakeup("reached", state, ticket="cell-2", watches=("test", "x", "busy")),
        waiting.Wakeup("timeout", state, ticket="cell-2"),
        waiting.Wakeup("reached", state, watches=("test", "gone", "seen")),
        waiting.Wakeup("reached", state, slot="glance"),
        waiting.Wakeup("reached", state, ticket="cell-1", watches=("test",)),
        waiting.Wakeup("ended", state, ticket="cell-2", watches=("test",)),
    ]
    for woke in pages:
        lines = repr(woke).splitlines()
        heads = [match[1] for line in lines if "这一格没有登记它" not in line and (match := _HEAD.match(line))]
        drawn = [
            name for name in heads if state["watches"][name]["status"] in ("ok", "error") and not state["watches"][name].get("delivered")
        ]
        assert sorted(woke.endings) == sorted(drawn), (woke, lines)


async def test_a_letter_reported_once_is_not_sent_again_when_its_cell_wakes_again() -> None:
    # 同一格先闹钟醒、再 wait 到跑完：改之前两页都送同一封信（2026-12-11 实测）。第一页画完报给守护者，第二页不再送。
    # 守护者那一份状态；每一页拿的是醒来那一刻的快照。
    kept = _drawn_twice()
    reported: list[list[str]] = []

    async def delivered(names: list[str]) -> None:
        reported.append(names)
        for name in names:
            kept["watches"][name]["delivered"] = True

    handle = cast(ObjectHandle[Any], SimpleNamespace(delivered=delivered))
    first = await waiting._delivered(handle, waiting.Wakeup("timeout", copy.deepcopy(kept), ticket="cell-2"))
    assert "📬 watch short" in repr(first)
    assert reported == [["short"]]
    second = await waiting._delivered(handle, waiting.Wakeup("reached", copy.deepcopy(kept), ticket="cell-2"))
    assert "📬" not in repr(second) and reported == [["short"]]


async def _ended_while_the_cell_ran(runtime: Runtime, kernel: Kernel, ticket: str) -> None:
    """这一格跑着时，它登记的一个带约定的监视结束了：格子不等它，结局归这一格。"""

    await runtime.submit(kernel._accept, 1, CellRunning(ticket, 1))
    await runtime.submit(kernel._accept, 1, WatchStarted("short", ticket, False, remind=100))
    await runtime.submit(kernel._accept, 1, WatchOutput("short", "done\n"))
    await runtime.submit(kernel._accept, 1, WatchFinished("short", "ok", None))


async def test_waiting_twice_on_a_cell_brings_its_letter_once() -> None:
    # 经真的 wait 与 kernel 对象：闹钟先响的那一页送信并报送到，跑完的那一页不再送（2026-12-11 实测改之前两页都送）。
    async with _kernel() as (runtime, kernel, handle):
        ticket = str(await handle.submit("watches.start('short', job(), remind=100); await later()"))
        await _ended_while_the_cell_ran(runtime, kernel, ticket)
        first = await waiting.wait(handle, timeout=0.2, silence=60)
        assert first.reason == "timeout" and "📬 watch short:" in repr(first).splitlines()
        await runtime.submit(kernel._accept, 1, CellFinished(ticket, "ok", None))
        with anyio.fail_after(5):
            second = await waiting.wait(handle, timeout=60, silence=60)
        assert second.reason == "reached" and "📬" not in repr(second)
        assert (await handle.snapshot()).to_dict()["watches"]["short"]["delivered"]


async def test_leaving_early_owes_a_page_until_one_shows_how_it_ended() -> None:
    # :ref:`没看过就过去了的一格`：画了“还在跑”的那一页说他先走了，画了跑完的样子就不欠；点名监视的那一页没有画它，不算。
    async with _kernel() as (runtime, kernel, handle):

        async def owed() -> int | None:
            return (await handle.snapshot()).to_dict()["cell"]["unread"]

        woke = await waiting.cell(handle, "long", timeout=0.1, silence=60)
        assert woke.reason == "timeout" and await owed() == 0
        await _ended_while_the_cell_ran(runtime, kernel, "cell-1")
        await runtime.submit(kernel._accept, 1, Notice(text="说了一句"))
        await waiting.wait(handle, timeout=0.1, silence=60)
        assert await owed() == 1
        await runtime.submit(kernel._accept, 1, CellFinished("cell-1", "ok", None))
        await waiting.wait(handle, watches=["short"], timeout=5, silence=5)
        assert await owed() == 1
        await waiting.wait(handle, timeout=5, silence=5)
        assert await owed() is None


async def test_a_wait_that_is_called_off_owes_the_whole_page() -> None:
    async with _kernel() as (_runtime, _kernel_object, handle):
        with anyio.move_on_after(0.1):
            await waiting.cell(handle, "long", timeout=60, silence=60)
        assert (await handle.snapshot()).to_dict()["cell"]["unread"] == 0


async def test_cell_reports_the_letter_its_page_brought() -> None:
    async with _kernel() as (runtime, kernel, handle):

        async def run() -> None:
            await _ended_while_the_cell_ran(runtime, kernel, "cell-1")
            await runtime.submit(kernel._accept, 1, CellFinished("cell-1", "ok", None))

        woke = await waits_then(lambda: waiting.cell(handle, "watches.start('short', job(), remind=100)", timeout=60, silence=60), run)
        assert "📬 watch short:" in repr(woke).splitlines()
        assert (await handle.snapshot()).to_dict()["watches"]["short"]["delivered"]


def test_every_twentieth_cell_lists_the_services_still_running() -> None:
    services = {
        "web": watch(ticket="cell-3") | {"kind": "service", "started": T0},
        "api": watch(ticket="cell-4") | {"kind": "service", "started": T0 + timedelta(seconds=600)},
        "dead": watch("error", ticket="cell-4") | {"kind": "service", "started": T0, "belongs": "cell-9"},
    }
    assert page(andon(20, **services), 7200, ticket="cell-20")[-3:] == [
        "<notice>",
        "· 服务｜watch web 跑了 7200.0 s · watch api 跑了 6600.0 s",
        "</notice>",
    ]
    assert page(andon(19, **services), 7200, ticket="cell-19") == ["In [19]"]
    # 别的监视夹在中间不挡住后面的服务；没有在跑的服务时不写这一行。
    mixed = {"w": watch(ticket="cell-20"), "web": services["web"]}
    assert "· 服务｜watch web 跑了 7200.0 s" in page(andon(20, **mixed), 7200, ticket="cell-20")
    assert page(andon(20, dead=services["dead"]), 7200, ticket="cell-20") == ["In [20]"]


def _library(path: Path, rows: list[tuple[int, str, list[Any] | None]]) -> Path:
    """照 IPython 的表写一个只有一个会话的历史库：每行（格子号, 输入, 输出）；输出是一串分段，照记录器写成 JSON；为 None 时
    不写那一行。"""

    with HistoryAccessor(hist_file=str(path)):
        pass
    with closing(sqlite3.connect(path)) as connection, connection:
        connection.execute("INSERT INTO sessions VALUES (1, '2026-11-27 00:00:00', NULL, NULL, '')")
        for number, source, output in rows:
            connection.execute("INSERT INTO history VALUES (1, ?, ?, ?)", (number, source, source))
            if output is not None:
                connection.execute("INSERT INTO output_history VALUES (1, ?, ?)", (number, json.dumps(output)))
    return path


class _Overtaken:
    """一个 kernel 句柄：交一格时，它在交回票号之前就让这一格开始、结束，再交下一格占住槽位。

    等的人醒来的第一帧里，槽位已经是别人的格子：观察跳过了这一格结束的那几版，正是 cell() 要从历史里取回自己那一格的
    情形。restart 为真时，结束以后先重启、换到新的一生再交下一格。
    """

    def __init__(self, handle: ObjectHandle[Any], runtime: Runtime, kernel: Kernel, library: Path, *, restart: bool) -> None:
        self._handle = handle
        self._runtime = runtime
        self._kernel = kernel
        self._library = library
        self._restart = restart

    def __getattr__(self, name: str) -> Any:
        return getattr(self._handle, name)

    async def submit(self, source: str, full_output: bool = False) -> str:
        ticket = str(await self._handle.submit(source, full_output=full_output))
        await self._runtime.submit(self._kernel._accept, 1, CellRunning(ticket, 1))
        await self._runtime.submit(self._kernel._accept, 1, CellFinished(ticket, "ok", None))
        if self._restart:
            await self._handle.restart()
            await self._runtime.submit(self._kernel._ready, 2, 4343, self._library, ("3.13", "9.0"), None)
        await self._handle.submit("later")
        return ticket


@asynccontextmanager
async def _overtaken(library: Path, *, restart: bool = False) -> AsyncIterator[ObjectHandle[Any]]:
    async with Runtime() as runtime, runtime.object_group() as objects, PythonClient.local(runtime) as client:
        kernel = objects.open("7", Kernel(identity="7", cwd="/work", description="测试"))
        await runtime.submit(kernel._ready, 1, 4242, library, ("3.13", "9.0"), None)
        handle = await client.get("7")
        yield cast("ObjectHandle[Any]", _Overtaken(handle, runtime, kernel, library, restart=restart))


async def test_cell_recalls_its_own_cell_when_a_later_one_took_the_slot(tmp_path: Path) -> None:
    library = _library(tmp_path / "history.sqlite", [(1, "mine", ["mine\n"])])
    async with _overtaken(library) as handle:
        with anyio.fail_after(5):
            woke = await waiting.cell(handle, "mine", timeout=60, silence=60)
    assert (woke.reason, woke.ticket, woke.overtaken_by) == ("reached", "cell-1", "cell-2")
    assert woke.entry is not None
    assert (woke.entry["number"], woke.entry["ticket"], woke.entry["source"], woke.entry["output"]) == (1, "cell-1", "mine", ["mine\n"])
    assert woke.output == "mine\n"


async def test_cell_polls_until_the_recorder_writes_its_output(tmp_path: Path) -> None:
    library = _library(tmp_path / "history.sqlite", [(1, "mine", None)])
    async with _overtaken(library) as handle:

        async def write() -> None:
            # 等的一方已经读过一次、没读到，正睡在两次读之间。
            with closing(sqlite3.connect(library)) as connection, connection:
                connection.execute("INSERT INTO output_history VALUES (1, 1, ?)", (json.dumps(["written\n"]),))

        woke = await waits_then(lambda: waiting.cell(handle, "mine", timeout=60, silence=60), write)
        assert woke.entry is not None and woke.entry["output"] == ["written\n"]


async def test_cell_gives_up_polling_when_its_time_is_up(tmp_path: Path) -> None:
    library = _library(tmp_path / "history.sqlite", [(1, "mine", None)])
    async with _overtaken(library) as handle:
        with anyio.fail_after(5):
            woke = await waiting.cell(handle, "mine", timeout=0.3, silence=60)
    assert woke.entry is not None and woke.entry["output"] is None
    assert repr(woke).splitlines()[0] == "In [1] · 输出还没写进历史 · 之后 cell-2 已交进来"


async def test_cell_says_its_cell_is_gone_when_the_life_ended(tmp_path: Path) -> None:
    library = _library(tmp_path / "history.sqlite", [(1, "mine", "mine\n")])
    async with _overtaken(library, restart=True) as handle:
        with anyio.fail_after(5):
            woke = await waiting.cell(handle, "mine", timeout=60, silence=60)
    assert woke.entry is None
    assert repr(woke).splitlines()[0] == "cell-1 · 已被 cell-2 覆盖，不在这一生的历史里，取不回"


class _Untouched:
    """一个只交得出自己是谁的句柄：说法冲突时 cell 与 look 在交之前就报错，别的都不该被调用。

    身份是本地的（不经网络）：请求的那一行结局要写是哪台 kernel（docs/explanation/logs.rst）。
    """

    descriptor = SimpleNamespace(object_id="7")

    def __getattr__(self, name: str) -> Any:
        raise AssertionError(f"不该调用 {name}")


@pytest.mark.parametrize(
    ("source", "given", "problem"),
    [
        ("%%loommux --wait 5\nx", {"timeout": 3}, "timeout 与格子头的 --wait"),
        ("%%loommux --silence 5\nx", {"silence": 3}, "silence 与格子头的 --silence"),
        ("%%loommux --watch test\nx", {"watches": ("test",)}, "--watch"),
        ("%%loommux --wai 5\nx", {}, "--wai"),
    ],
)
async def test_cell_refuses_a_saying_given_in_two_places_and_submits_nothing(source: str, given: dict[str, Any], problem: str) -> None:
    with pytest.raises(ValueError, match=problem):
        await waiting.cell(cast("ObjectHandle[Any]", _Untouched()), source, **given)


async def test_look_refuses_a_watch_and_a_saying_given_twice() -> None:
    with pytest.raises(ValueError, match="--watch"):
        await waiting.look(cast("ObjectHandle[Any]", _Untouched()), "%%loommux --watch test\nx")
    with pytest.raises(ValueError, match="timeout 与格子头的 --wait"):
        await waiting.look(cast("ObjectHandle[Any]", _Untouched()), "%%loommux --wait 5\nx", timeout=3)


def test_an_alarm_is_said_in_one_place_or_defaults_to_ten_seconds() -> None:
    assert waiting._one_of("timeout", None, "--wait", None) == 10
    assert waiting._one_of("timeout", 3, "--wait", None) == 3
    assert waiting._one_of("timeout", None, "--wait", 900) == 900


# 不给唤醒条件的 wait：接着等主壳此刻的这一格，或点名的监视。没有监督：
# 读者的事件由测试经私有入口提交。
@asynccontextmanager
async def _kernel() -> AsyncIterator[tuple[Runtime, Kernel, ObjectHandle[Any]]]:
    async with Runtime() as runtime, runtime.object_group() as objects, PythonClient.local(runtime) as client:
        kernel = objects.open("7", Kernel(identity="7", cwd="/work", description="测试"))
        await runtime.submit(kernel._ready, 1, 4242, Path("/nonexistent/history.sqlite"), ("3.13", "9.0"), None)
        yield runtime, kernel, await client.get("7")


async def test_wait_on_a_kernel_with_nothing_running_wakes_at_once() -> None:
    async with _kernel() as (runtime, kernel, handle):
        with anyio.fail_after(5):
            fresh = await waiting.wait(handle, timeout=60, silence=60)
        assert (fresh.reason, repr(fresh)) == ("reached", "kernel 空闲，这一生还没交过格子")
        ticket = str(await handle.submit("print(1)"))
        await runtime.submit(kernel._accept, 1, CellRunning(ticket, 1))
        await runtime.submit(kernel._accept, 1, CellFinished(ticket, "ok", None))
        with anyio.fail_after(5):
            woke = await waiting.wait(handle, timeout=60, silence=60)
    assert woke.reason == "reached"
    assert repr(woke).splitlines()[0] == "In [1]"


async def test_wait_on_a_kernel_waits_for_the_cell_on_the_main_shell() -> None:
    async with _kernel() as (runtime, kernel, handle):
        ticket = str(await handle.submit("train()"))
        await runtime.submit(kernel._accept, 1, CellRunning(ticket, 1))
        woke = await waits_then(
            lambda: waiting.wait(handle, timeout=60, silence=60),
            lambda: runtime.submit(kernel._accept, 1, CellFinished(ticket, "ok", None)),
        )
        assert (woke.reason, woke.state["cell"]["status"]) == ("reached", "ok")


async def test_wait_on_a_kernel_still_running_comes_back_with_the_alarm() -> None:
    async with _kernel() as (runtime, kernel, handle):
        ticket = str(await handle.submit("train()"))
        await runtime.submit(kernel._accept, 1, CellRunning(ticket, 1))
        woke = await waiting.wait(handle, timeout=0.3, silence=60)
    assert woke.reason == "timeout"
    assert repr(woke).splitlines()[0] == "In [1] · 还在跑"


def test_wait_on_the_main_shell_counts_a_cell_overtaken_as_finished() -> None:
    settled = waiting.main_shell_settled()
    assert not settled(kernel_state(cell_status="running"))
    # 记下的是第一帧上的那一格：槽位被后来的格子占了，它必然已经结束。
    assert settled(kernel_state(ticket="cell-2", cell_status="running"))
    assert waiting.main_shell_settled()(kernel_state(cell_status="ok"))
    assert waiting.main_shell_settled()({"status": "idle", "cell": None, "output": [], "watches": {}})


def test_wait_on_the_main_shell_waits_out_starting_and_restarting() -> None:
    for starting in ("starting", "restarting"):
        settled = waiting.main_shell_settled()
        assert not settled({"status": starting, "cell": None, "output": [], "watches": {}})
        assert settled({"status": "idle", "cell": None, "output": [], "watches": {}})
    # 没能启动、死掉也是离开了启动：没有可等的。
    assert waiting.main_shell_settled()({"status": "failed", "cell": None, "output": [], "watches": {}})


async def test_wait_on_a_kernel_that_is_starting_comes_back_once_it_is_idle() -> None:
    async with Runtime() as runtime, runtime.object_group() as objects, PythonClient.local(runtime) as client:
        kernel = objects.open("7", Kernel(identity="7", cwd="/work", description="测试"))
        handle = await client.get("7")
        woke = await waits_then(
            lambda: waiting.wait(handle, timeout=60, silence=60),
            lambda: runtime.submit(kernel._ready, 1, 4242, Path("/nonexistent/history.sqlite"), ("3.13", "9.0"), None),
        )
    assert (woke.reason, woke.state["status"]) == ("reached", "idle")


async def test_wait_on_a_kernel_that_is_restarting_comes_back_once_it_is_up_again() -> None:
    async with _kernel() as (runtime, kernel, handle):
        # 上一生交过一格：重启以后等主壳，等的是新一生，不是上一生留下的那一格（loommux#011）。
        ticket = str(await handle.submit("x"))
        await runtime.submit(kernel._accept, 1, CellRunning(ticket, 1))
        await runtime.submit(kernel._accept, 1, CellFinished(ticket, "ok", None))
        await handle.restart()
        woke = await waits_then(
            lambda: waiting.wait(handle, timeout=60, silence=60),
            lambda: runtime.submit(kernel._ready, 2, 4343, Path("/nonexistent/history.sqlite"), ("3.13", "9.0"), None),
        )
    assert (woke.reason, woke.state["status"], woke.state["pid"]) == ("reached", "idle", 4343)
    assert repr(woke) == "kernel 空闲，这一生还没交过格子"


def test_a_cell_or_glance_whose_slot_a_restart_emptied_says_it_was_lost() -> None:
    # 重启按下时没跑完的记为 lost，新一生就绪时槽位清空；读得慢的人可能跳过 lost 那一版，直接读到空槽位。按票号等的那一格
    # 或那一眼不在、槽位又是空的，只能是重启清掉的。
    emptied = {"status": "idle", "cell": None, "output": [], "glance": None, "glance_output": [], "watches": {}}
    assert repr(waiting.Wakeup("reached", emptied, ticket="cell-3")) == "cell-3 · 丢了：kernel 重启了"
    assert repr(waiting.Wakeup("reached", emptied, slot="glance", ticket="look-2")) == "look-2 · 丢了：kernel 重启了"


def test_wait_on_named_watches_wakes_on_the_first_to_end_or_when_there_is_nothing_to_wait_for() -> None:
    settled = waiting.watches_settled(("test", "lint"))
    assert not settled(kernel_state(cell_status="ok", watches={"test": watch(ticket="cell-0"), "lint": watch()}))
    # 不认登记它的格子：名字下的那一个结束就醒。
    assert settled(kernel_state(cell_status="ok", watches={"test": watch("ok", ticket="cell-0"), "lint": watch()}))
    # 名字下还没有监视：主壳上的格子还没开始或还在跑，它也许正要登记；主壳空了就没有可等的。
    assert not settled(kernel_state(cell_status="queued", watches={"test": watch()}))
    assert not settled(kernel_state(cell_status="running", watches={"test": watch()}))
    assert settled(kernel_state(cell_status="ok", watches={"test": watch()}))


async def test_wait_on_a_named_watch_draws_it_and_looks_at_it_alone() -> None:
    async with _kernel() as (runtime, kernel, handle):
        ticket = str(await handle.submit("watches.start('test', run())"))
        await runtime.submit(kernel._accept, 1, CellRunning(ticket, 1))
        await runtime.submit(kernel._accept, 1, WatchStarted("test", ticket, False))
        await runtime.submit(kernel._accept, 1, CellFinished(ticket, "ok", None))

        async def run() -> None:
            for i in range(3):
                await runtime.submit(kernel._accept, 1, WatchOutput("test", f"{i} passed\n"))
            await runtime.submit(kernel._accept, 1, WatchFinished("test", "ok", None))

        woke = await waits_then(lambda: waiting.wait(handle, watches=["test"], timeout=60, silence=60), run)
    assert woke.reason == "reached"
    # 点名监视的 wait 只画监视：主壳上那一格与它无关。
    assert repr(woke).splitlines() == ["watch test:", "0 passed", "1 passed", "2 passed"]


def test_a_page_of_a_plain_wait_draws_the_watch_under_the_name_whichever_cell_registered_it() -> None:
    state = kernel_state(cell_status="ok", watches={"test": watch("ok", ticket="cell-0", output="done\n")})
    woke = waiting.Wakeup("reached", state, watches=("test", "never"))
    assert repr(woke).splitlines() == ["watch test:", "done", "watch never · 没有这个监视：还没有登记，或已经退场"]


async def test_wait_takes_the_condition_in_one_place() -> None:
    async with lamp() as (_, handle):
        with pytest.raises(ValueError, match="只在一处说"):
            await waiting.wait(handle, never, watches=["test"])
