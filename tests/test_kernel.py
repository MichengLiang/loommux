"""kernel 对象：守卫的原话、状态的流转、槽位的覆盖（docs/spec.rst 的"kernel 对象"）。

在本地 Runtime 里打开一个 Kernel，意图收进一个列表而不交给监督；监督的结果经私有入口提交。
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import pytest
from hypermorph import CommandUnavailableError, ObjectHandle, PythonClient, Runtime

from kernel_wait.events import CellFinished, CellOutput, CellRunning, Notice, WatchFinished, WatchOutput, WatchStarted
from kernel_wait.kernel import NOTICE_MAX_CHARACTERS, NOTICES_PER_CELL, Execute, Intent, Interrupt, Kernel, Recycle, Restart

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@asynccontextmanager
async def kernel(*, ready: bool = True) -> AsyncIterator[tuple[Runtime, Kernel, ObjectHandle[Any], list[Intent]]]:
    asked: list[Intent] = []
    async with Runtime() as runtime, runtime.object_group() as objects, PythonClient.local(runtime) as client:
        instance = objects.open("build", Kernel(cwd="/work", ask=asked.append))
        if ready:
            await runtime.submit(instance._ready, 4242)
        yield runtime, instance, await client.get("build"), asked


async def state(handle: ObjectHandle[Any]) -> dict[str, Any]:
    return (await handle.snapshot()).to_dict()


async def refused(command: Any, *args: Any) -> str:
    with pytest.raises(CommandUnavailableError) as raised:
        await command(*args)
    return str(raised.value)


async def test_a_starting_kernel_takes_no_cells_until_it_is_ready() -> None:
    async with kernel(ready=False) as (runtime, instance, handle, _):
        assert "kernel 还在启动" in await refused(handle.submit, "1")
        await runtime.submit(instance._ready, 4242)
        assert (await state(handle))["status"] == "idle"
        assert (await state(handle))["pid"] == 4242


async def test_a_cell_takes_the_slot_and_the_kernel_refuses_the_next_until_it_ends() -> None:
    async with kernel() as (runtime, instance, handle, asked):
        assert await handle.submit("print(1)") == "cell-1"
        assert asked == [Execute("cell-1", "print(1)")]
        now = await state(handle)
        assert now["status"] == "busy" and now["cell"]["status"] == "queued"
        assert "正在执行 cell-1，等它结束再交" in await refused(handle.submit, "2")
        assert "cell-1 还没开始执行" in await refused(handle.interrupt)

        await runtime.submit(instance._accept, CellRunning("cell-1"))
        await handle.interrupt()
        assert asked[-1] == Interrupt()
        await runtime.submit(instance._accept, CellOutput("cell-1", "1\n"))
        await runtime.submit(instance._accept, CellFinished("cell-1", "error", "KeyboardInterrupt: "))
        now = await state(handle)
        assert now["status"] == "idle" and now["output"] == "1\n"
        assert now["cell"] == {"ticket": "cell-1", "source": "print(1)", "status": "error", "error": "KeyboardInterrupt: "}
        assert "没有正在执行的格子" in await refused(handle.interrupt)


async def test_a_new_cell_clears_the_slot_and_late_words_of_the_old_one_are_dropped() -> None:
    async with kernel() as (runtime, instance, handle, _):
        await handle.submit("a")
        await runtime.submit(instance._accept, Notice("这一格跑了 1.2 秒"))
        await runtime.submit(instance._accept, CellFinished("cell-1", "ok", None))
        assert (await state(handle))["notices"] == ["这一格跑了 1.2 秒"]
        await handle.submit("b")
        await runtime.submit(instance._accept, CellOutput("cell-1", "late\n"))
        now = await state(handle)
        assert (now["cell"]["ticket"], now["output"], now["notices"]) == ("cell-2", "", [])


async def test_watches_stream_into_their_slots_and_a_new_watch_replaces_the_old() -> None:
    async with kernel() as (runtime, instance, handle, _):
        for event in (WatchStarted("test"), WatchOutput("test", "1 passed\n"), WatchOutput("test", "2 passed\n")):
            await runtime.submit(instance._accept, event)
        await runtime.submit(instance._accept, WatchFinished("test", "ok", None))
        assert (await state(handle))["watches"]["test"] == {"status": "ok", "output": "1 passed\n2 passed\n", "error": None}
        await runtime.submit(instance._accept, WatchStarted("test"))
        assert (await state(handle))["watches"]["test"] == {"status": "running", "output": "", "error": None}


async def test_a_restart_loses_what_had_not_finished() -> None:
    async with kernel() as (runtime, instance, handle, asked):
        await handle.submit("await forever()")
        await runtime.submit(instance._accept, CellRunning("cell-1"))
        await runtime.submit(instance._accept, WatchStarted("slow"))
        await handle.restart()
        assert asked[-1] == Restart() and (await state(handle))["status"] == "restarting"
        assert "已经在重启" in await refused(handle.restart)
        await runtime.submit(instance._ready, 4343)
        now = await state(handle)
        assert (now["status"], now["pid"], now["cell"]["status"], now["watches"]["slow"]["status"]) == (
            "idle",
            4343,
            "lost",
            "lost",
        )


async def test_a_dead_kernel_takes_no_cells_until_it_is_restarted() -> None:
    async with kernel() as (runtime, instance, handle, _):
        await handle.submit("import os; os._exit(3)")
        await runtime.submit(instance._died, "进程自己退出了，退出码 3")
        now = await state(handle)
        assert (now["status"], now["pid"], now["cell"]["status"]) == ("dead", None, "lost")
        assert "kernel 的进程已经退出：restart 或 recycle" in await refused(handle.submit, "1")
        await handle.restart()


async def test_recycling_is_pressed_once_and_nothing_brings_the_kernel_back() -> None:
    async with kernel() as (runtime, instance, handle, asked):
        await handle.recycle()
        assert asked[-1] == Recycle()
        assert "已经在回收" in await refused(handle.recycle)
        await runtime.submit(instance._ready, 4444)
        assert (await state(handle))["status"] == "stopping"


async def test_a_kernel_that_could_not_start_says_why() -> None:
    async with kernel(ready=False) as (runtime, instance, handle, _):
        await runtime.submit(instance._failed, "FileNotFoundError: /nowhere")
        now = await state(handle)
        assert (now["status"], now["error"]) == ("failed", "FileNotFoundError: /nowhere")
        assert "kernel 没能启动：restart 或 recycle" in await refused(handle.submit, "1")


async def test_notices_are_bounded_and_say_how_many_were_not_kept() -> None:
    async with kernel() as (runtime, instance, handle, _):
        await handle.submit("x")
        await runtime.submit(instance._accept, Notice("长" * 600))
        for number in range(NOTICES_PER_CELL + 1):
            await runtime.submit(instance._accept, Notice(f"n{number}"))
        notices = (await state(handle))["notices"]
        assert notices[0] == "长" * (NOTICE_MAX_CHARACTERS - 1) + "…"
        assert notices[1:NOTICES_PER_CELL] == [f"n{number}" for number in range(NOTICES_PER_CELL - 1)]
        assert notices[NOTICES_PER_CELL:] == ["还有 2 条没有留下"]

        await runtime.submit(instance._accept, CellFinished("cell-1", "ok", None))
        await handle.submit("y")
        await runtime.submit(instance._accept, Notice("again"))
        assert (await state(handle))["notices"] == ["again"]
