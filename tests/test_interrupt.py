"""中断只打前台（docs/explanation/design.rst 的“中断只打前台”）：起真实的守护者与 kernel。"""

import os
import signal
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from typing import Any

import anyio
import pytest
from hypermorph import ObjectHandle, PythonClient, Runtime

import kernel_wait

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


def nobody_stops() -> None:
    pass


@asynccontextmanager
async def _kernel(tmp_path: Path) -> AsyncIterator[ObjectHandle[Any]]:
    async with Runtime() as runtime, kernel_wait.daemon(runtime, nobody_stops) as keeper, PythonClient.local(runtime) as client:
        await runtime.submit(keeper.create, "build", str(tmp_path))
        build = await client.get("build")
        assert (await kernel_wait.wait(build, kernel_wait.is_idle, timeout=30)).reason == "reached"
        yield build


async def _running(build: ObjectHandle[Any], source: str) -> str:
    ticket = str(await build.submit(source))
    running = await kernel_wait.wait(build, lambda state: state["cell"]["status"] == "running", timeout=10)
    assert running.reason == "reached", running
    return ticket


# 监视等前台那一格开始执行才起子进程：执行格子时 kernel 换上的是 Python 处理函数，子进程 exec 以后复位为默认，
# 收到 SIGINT 就退出。两格之间起的子进程继承了“忽略”，整组的 SIGINT 也打不死它，测不出区别。
_WATCH_SPAWNS_DURING_THE_CELL = """
import anyio
spawn_now, spawned = anyio.Event(), []
async def helper():
    await spawn_now.wait()
    async with await anyio.open_process(['sleep', '600']) as process:
        spawned.append(process.pid)
        return await process.wait()
watches.start('helper', helper())
"""


async def test_an_interrupt_ends_the_foreground_cell_and_spares_what_a_watch_started(tmp_path: Path) -> None:
    child: int | None = None
    try:
        async with _kernel(tmp_path) as build:
            assert (await kernel_wait.cell(build, _WATCH_SPAWNS_DURING_THE_CELL)).state["cell"]["status"] == "ok"
            ticket = await _running(
                build,
                "spawn_now.set()\nwhile not spawned:\n    await anyio.sleep(0.01)\nprint(spawned[0])\nawait anyio.sleep(30)",
            )
            started = await kernel_wait.wait(build, lambda state: state["output"].strip().isdigit(), timeout=10)
            assert started.reason == "reached", started
            child = int(started.output)
            await build.interrupt()
            woke = await kernel_wait.wait(build, kernel_wait.cell_finished(ticket), timeout=5)
            assert woke.reason == "reached" and woke.state["cell"]["status"] == "error", woke
            await anyio.sleep(0.5)
            assert await anyio.Path(f"/proc/{child}").exists(), "监视起的子进程收到了中断"
            assert (await build.snapshot()).to_dict()["watches"]["helper"]["status"] == "running"
    finally:
        if child is not None:
            with suppress(ProcessLookupError):
                os.kill(child, signal.SIGKILL)


async def test_an_interrupt_ends_an_awaiting_cell_with_nothing_else_waking_the_loop(tmp_path: Path) -> None:
    """kernel 里没有任何别的动静：没有登记唤醒时，中断要等这 30 秒睡完。"""

    async with _kernel(tmp_path) as build:
        ticket = await _running(build, "import anyio\nawait anyio.sleep(30)")
        await anyio.sleep(0.5)
        await build.interrupt()
        woke = await kernel_wait.wait(build, kernel_wait.cell_finished(ticket), timeout=2, silence=2)
        assert woke.reason == "reached", woke
        assert "CancelledError" in (woke.state["cell"]["error"] or ""), woke
