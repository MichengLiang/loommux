"""kernel 对象：守卫的原话、状态的流转、槽位的覆盖、旧一生的结论（docs/spec.rst 的"kernel 对象"）。

在本地 Runtime 里打开一个 Kernel，没有监督：命令只改状态，监督的结论与读者的事件由测试经私有入口提交。
"""

import signal
import subprocess
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from typing import Any

import anyio
import pytest
from hypermorph import CommandUnavailableError, ObjectHandle, PythonClient, Runtime, StateUpdate

from kernel_wait import kernel as kernel_module
from kernel_wait.events import CellFinished, CellOutput, CellRunning, Notice, WatchFinished, WatchOutput, WatchStarted
from kernel_wait.kernel import NOTICE_MAX_CHARACTERS, NOTICES_PER_CELL, Kernel

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@asynccontextmanager
async def kernel(*, ready: bool = True, pid: int = 4242) -> AsyncIterator[tuple[Runtime, Kernel, ObjectHandle[Any]]]:
    async with Runtime() as runtime, runtime.object_group() as objects, PythonClient.local(runtime) as client:
        instance = objects.open("build", Kernel(cwd="/work"))
        if ready:
            await runtime.submit(instance._ready, 1, pid)
        yield runtime, instance, await client.get("build")


async def state(handle: ObjectHandle[Any]) -> dict[str, Any]:
    return (await handle.snapshot()).to_dict()


async def refused(command: Any, *args: Any) -> str:
    with pytest.raises(CommandUnavailableError) as raised:
        await command(*args)
    return str(raised.value)


async def test_a_starting_kernel_takes_no_cells_until_it_is_ready() -> None:
    async with kernel(ready=False) as (runtime, instance, handle):
        assert "kernel 还在启动" in await refused(handle.submit, "1")
        await runtime.submit(instance._ready, 1, 4242)
        assert (await state(handle))["status"] == "idle"
        assert (await state(handle))["pid"] == 4242


async def test_a_cell_takes_the_slot_and_the_kernel_refuses_the_next_until_it_ends() -> None:
    async with kernel() as (runtime, instance, handle):
        assert await handle.submit("print(1)") == "cell-1"
        now = await state(handle)
        assert now["status"] == "busy" and now["cell"]["status"] == "queued"
        assert now["cell"]["source"] == "print(1)"
        assert "正在执行 cell-1，等它结束再交" in await refused(handle.submit, "2")
        assert "cell-1 还没开始执行" in await refused(handle.interrupt)

        await runtime.submit(instance._accept, 1, CellRunning("cell-1"))
        await runtime.submit(instance._accept, 1, CellOutput("cell-1", "1\n"))
        await runtime.submit(instance._accept, 1, CellFinished("cell-1", "error", "KeyboardInterrupt: "))
        now = await state(handle)
        assert now["status"] == "idle" and now["output"] == "1\n"
        assert now["cell"] == {"ticket": "cell-1", "source": "print(1)", "status": "error", "error": "KeyboardInterrupt: "}
        assert "没有正在执行的格子" in await refused(handle.interrupt)


@pytest.fixture
def group() -> Iterator[tuple[subprocess.Popen[bytes], subprocess.Popen[bytes]]]:
    """一个自成一组的 sleep 当“kernel 进程”，同组里另一个 sleep 代表监视起的子进程。

    两个都留在这个会话里：进程不能加入另一个会话的进程组。
    """

    leader = subprocess.Popen(["sleep", "30"], process_group=0)
    member = subprocess.Popen(["sleep", "30"], process_group=leader.pid)
    yield leader, member
    for process in (leader, member):
        process.kill()
        process.wait()


async def test_an_interrupt_signals_the_kernel_without_going_through_the_supervisor(
    group: tuple[subprocess.Popen[bytes], subprocess.Popen[bytes]],
) -> None:
    """中断不改状态，命令里直接发信号，只发给 kernel 进程：同一个进程组里的别的进程收不到它。"""

    leader, member = group
    async with kernel(pid=leader.pid) as (runtime, instance, handle):
        await handle.submit("while True: pass")
        await runtime.submit(instance._accept, 1, CellRunning("cell-1"))
        before = (await handle.snapshot()).version
        await handle.interrupt()
        assert await anyio.to_thread.run_sync(leader.wait, 5) == -signal.SIGINT
        assert (await handle.snapshot()).version == before
        assert member.poll() is None, "同组的进程也收到了中断"


async def test_a_new_cell_clears_the_slot_and_late_words_of_the_old_one_are_dropped() -> None:
    async with kernel() as (runtime, instance, handle):
        await handle.submit("a")
        await runtime.submit(instance._accept, 1, Notice("这一格跑了 1.2 秒"))
        await runtime.submit(instance._accept, 1, CellFinished("cell-1", "ok", None))
        assert (await state(handle))["notices"] == ["这一格跑了 1.2 秒"]
        await handle.submit("b")
        await runtime.submit(instance._accept, 1, CellOutput("cell-1", "late\n"))
        now = await state(handle)
        assert (now["cell"]["ticket"], now["output"], now["notices"]) == ("cell-2", "", [])


async def test_watches_stream_into_their_slots_and_a_new_watch_replaces_the_old() -> None:
    async with kernel() as (runtime, instance, handle):
        for event in (WatchStarted("test"), WatchOutput("test", "1 passed\n"), WatchOutput("test", "2 passed\n")):
            await runtime.submit(instance._accept, 1, event)
        await runtime.submit(instance._accept, 1, WatchFinished("test", "ok", None))
        assert (await state(handle))["watches"]["test"] == {
            "status": "ok",
            "output": "1 passed\n2 passed\n",
            "output_dropped": 0,
            "error": None,
        }
        await runtime.submit(instance._accept, 1, WatchStarted("test"))
        assert (await state(handle))["watches"]["test"] == {"status": "running", "output": "", "output_dropped": 0, "error": None}


async def test_a_restart_loses_what_had_not_finished() -> None:
    async with kernel() as (runtime, instance, handle):
        await handle.submit("await forever()")
        await runtime.submit(instance._accept, 1, CellRunning("cell-1"))
        await runtime.submit(instance._accept, 1, WatchStarted("slow"))
        await handle.restart()
        now = await state(handle)
        assert (now["status"], now["launch"]) == ("restarting", 2)
        assert "已经在重启" in await refused(handle.restart)
        await runtime.submit(instance._ready, 2, 4343)
        now = await state(handle)
        assert (now["status"], now["pid"], now["cell"]["status"], now["watches"]["slow"]["status"]) == (
            "idle",
            4343,
            "lost",
            "lost",
        )


async def test_conclusions_and_events_of_an_earlier_launch_are_dropped() -> None:
    """重启以后旧一生迟到的结论与事件不改写新的一生；连按两次重启，第二次也认得出来。"""

    async with kernel() as (runtime, instance, handle):
        await handle.submit("x")
        await handle.restart()
        await runtime.submit(instance._ready, 1, 1111)
        await runtime.submit(instance._died, 1, "旧进程退出了")
        await runtime.submit(instance._accept, 1, CellOutput("cell-1", "old\n"))
        now = await state(handle)
        assert (now["status"], now["launch"], now["pid"], now["output"], now["error"]) == ("restarting", 2, 4242, "", None)

        await runtime.submit(instance._ready, 2, 2222)
        await handle.restart()
        await runtime.submit(instance._failed, 2, "旧的那次没能启动")
        now = await state(handle)
        assert (now["status"], now["launch"], now["error"]) == ("restarting", 3, None)
        await runtime.submit(instance._ready, 3, 3333)
        assert ((await state(handle))["status"], (await state(handle))["pid"]) == ("idle", 3333)


async def test_a_dead_kernel_takes_no_cells_until_it_is_restarted() -> None:
    async with kernel() as (runtime, instance, handle):
        await handle.submit("import os; os._exit(3)")
        await runtime.submit(instance._died, 1, "进程自己退出了，退出码 3")
        now = await state(handle)
        assert (now["status"], now["pid"], now["cell"]["status"]) == ("dead", None, "lost")
        assert "kernel 的进程已经退出：restart 或 recycle" in await refused(handle.submit, "1")
        await handle.restart()


async def test_recycling_is_pressed_once_and_nothing_brings_the_kernel_back() -> None:
    async with kernel() as (runtime, instance, handle):
        await handle.recycle()
        assert (await state(handle))["status"] == "stopping"
        assert "已经在回收" in await refused(handle.recycle)
        await runtime.submit(instance._ready, 1, 4444)
        assert (await state(handle))["status"] == "stopping"


async def test_a_kernel_that_could_not_start_says_why() -> None:
    async with kernel(ready=False) as (runtime, instance, handle):
        await runtime.submit(instance._failed, 1, "FileNotFoundError: /nowhere")
        now = await state(handle)
        assert (now["status"], now["error"]) == ("failed", "FileNotFoundError: /nowhere")
        assert "kernel 没能启动：restart 或 recycle" in await refused(handle.submit, "1")


async def test_notices_are_bounded_and_say_how_many_were_not_kept() -> None:
    async with kernel() as (runtime, instance, handle):
        await handle.submit("x")
        await runtime.submit(instance._accept, 1, Notice("长" * 600))
        for number in range(NOTICES_PER_CELL + 1):
            await runtime.submit(instance._accept, 1, Notice(f"n{number}"))
        notices = (await state(handle))["notices"]
        assert notices[0] == "长" * (NOTICE_MAX_CHARACTERS - 1) + "…"
        assert notices[1:NOTICES_PER_CELL] == [f"n{number}" for number in range(NOTICES_PER_CELL - 1)]
        assert notices[NOTICES_PER_CELL:] == ["还有 2 条没有留下"]

        await runtime.submit(instance._accept, 1, CellFinished("cell-1", "ok", None))
        await handle.submit("y")
        await runtime.submit(instance._accept, 1, Notice("again"))
        assert (await state(handle))["notices"] == ["again"]


# 输出的上界（docs/spec.rst 的“输出的上界”）：测试里把上界缩到 100 字、留 50 字，一行 20 字。


@pytest.fixture
def small_window(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(kernel_module, "OUTPUT_MAX_CHARACTERS", 100)
    monkeypatch.setattr(kernel_module, "OUTPUT_KEPT_CHARACTERS", 50)


def line(number: int) -> str:
    return f"line {number:03d} " + "." * 10 + "\n"


@pytest.mark.usefixtures("small_window")
async def test_the_output_is_cut_in_half_at_a_line_start_and_the_count_is_kept() -> None:
    async with kernel() as (runtime, instance, handle):
        await handle.submit("x")
        await runtime.submit(instance._accept, 1, CellRunning("cell-1"))
        printed = ""
        for number in range(12):
            printed += line(number)
            await runtime.submit(instance._accept, 1, CellOutput("cell-1", line(number)))
        now = await state(handle)
        assert len(now["output"]) <= 100 and now["output"].startswith("line ") and now["output"].endswith(line(11))
        assert now["output_dropped"] > 0 and now["output_dropped"] + len(now["output"]) == len(printed)
        assert printed.endswith(now["output"])


@pytest.mark.usefixtures("small_window")
async def test_under_the_bound_an_output_is_one_append_and_a_cut_is_one_replace() -> None:
    async with kernel() as (runtime, instance, handle):
        await handle.submit("x")
        await runtime.submit(instance._accept, 1, CellRunning("cell-1"))
        async with handle.observe_frames() as frames:
            await anext(frames)
            kinds: list[str] = []
            for number in range(8):
                await runtime.submit(instance._accept, 1, CellOutput("cell-1", line(number)))
                frame = await anext(frames)
                assert isinstance(frame, StateUpdate)
                kinds.append(",".join(sorted({op.kind for op in frame.operations if op.path == ("output",)})))
        # 一次裁到一半：裁的那一次是整段 replace，之后又是一条条 append。
        assert kinds == ["append"] * 5 + ["replace"] + ["append"] * 2


@pytest.mark.usefixtures("small_window")
async def test_a_line_longer_than_a_quarter_of_what_is_kept_is_cut_where_it_stands() -> None:
    async with kernel() as (runtime, instance, handle):
        await handle.submit("x")
        await runtime.submit(instance._accept, 1, CellRunning("cell-1"))
        await runtime.submit(instance._accept, 1, CellOutput("cell-1", "z" * 10_000 + "\n"))
        now = await state(handle)
        # 行首在留下部分的头四分之一之外：不为对齐把最新的一段裁没，照字裁。
        assert (len(now["output"]), now["output_dropped"]) == (50, 10_001 - 50)


@pytest.mark.usefixtures("small_window")
async def test_a_new_cell_starts_the_count_from_zero() -> None:
    async with kernel() as (runtime, instance, handle):
        await handle.submit("x")
        await runtime.submit(instance._accept, 1, CellOutput("cell-1", "z" * 500))
        await runtime.submit(instance._accept, 1, CellFinished("cell-1", "ok", None))
        assert (await state(handle))["output_dropped"] > 0
        await handle.submit("y")
        now = await state(handle)
        assert (now["output"], now["output_dropped"]) == ("", 0)


@pytest.mark.usefixtures("small_window")
async def test_a_watch_output_is_bounded_the_same_way_and_stays_an_append_under_the_bound() -> None:
    async with kernel() as (runtime, instance, handle):
        await runtime.submit(instance._accept, 1, WatchStarted("train"))
        async with handle.observe_frames() as frames:
            await anext(frames)
            kinds: list[str] = []
            for number in range(8):
                await runtime.submit(instance._accept, 1, WatchOutput("train", line(number)))
                frame = await anext(frames)
                assert isinstance(frame, StateUpdate)
                kinds.append(",".join(sorted({op.kind for op in frame.operations if op.path == ("watches", "train", "output")})))
        assert kinds == ["append"] * 5 + ["replace"] + ["append"] * 2
        watch = (await state(handle))["watches"]["train"]
        assert watch["output_dropped"] + len(watch["output"]) == 8 * 20 and watch["output"].startswith("line ")
        await runtime.submit(instance._accept, 1, WatchStarted("train"))
        assert (await state(handle))["watches"]["train"]["output_dropped"] == 0
