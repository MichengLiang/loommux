"""中断只打前台（:ref:`中断只打前台`）：起真实的守护者与 kernel。

证明的规格：:ref:`命令 <kernel 对象::命令>`、:ref:`收束与所有权`。
"""

import os
import signal
from contextlib import suppress
from pathlib import Path
from typing import Any

import anyio
from hypermorph import ObjectHandle

import kernel_wait


async def _running(build: ObjectHandle[Any], source: str) -> str:
    ticket = str(await build.submit(source))
    running = await kernel_wait.wait(build, lambda state: state["cell"]["status"] == "running", timeout=10)
    assert running.reason == "reached", running
    return ticket


def _untouched_by_sigint(pid: int) -> bool:
    """进程还活着（不是僵尸），也没有一个待处理的 SIGINT。

    信号一发出，就记在目标进程的待处理集合里，直到它被调度到、按默认动作退出。中断已经办完（前台那一格以 error 结束）
    以后看这一眼，若整组都挨了 SIGINT，子进程要么已经退出，要么 SIGINT 还在待处理：不用再等一段时间看它死不死。
    """

    status = dict(line.split(":", 1) for line in Path(f"/proc/{pid}/status").read_text().splitlines() if ":" in line)
    pending = int(status["SigPnd"], 16) | int(status["ShdPnd"], 16)
    return not status["State"].strip().startswith("Z") and not pending & (1 << (signal.SIGINT - 1))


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


async def test_an_interrupt_ends_the_foreground_cell_and_spares_what_a_watch_started(idle_kernel) -> None:
    child: int | None = None
    try:
        async with idle_kernel() as build:
            assert (await kernel_wait.cell(build, _WATCH_SPAWNS_DURING_THE_CELL)).state["cell"]["status"] == "ok"
            ticket = await _running(
                build,
                "spawn_now.set()\nwhile not spawned:\n    await anyio.sleep(0.01)\nprint(spawned[0])\nawait anyio.sleep_forever()",
            )
            started = await kernel_wait.wait(build, lambda state: kernel_wait.as_text(state["output"]).strip().isdigit(), timeout=10)
            assert started.reason == "reached", started
            child = int(started.output)
            await build.interrupt()
            woke = await kernel_wait.wait(build, kernel_wait.cell_finished(ticket), timeout=10)
            assert woke.reason == "reached" and woke.state["cell"]["status"] == "error", woke
            assert _untouched_by_sigint(child), "监视起的子进程收到了中断"
            assert (await build.snapshot()).to_dict()["watches"]["helper"]["status"] == "running"
    finally:
        if child is not None:
            with suppress(ProcessLookupError):
                os.kill(child, signal.SIGKILL)


async def test_an_interrupt_ends_an_awaiting_cell_with_nothing_else_waking_the_loop(idle_kernel) -> None:
    """kernel 里没有任何别的动静：没有登记唤醒时，信号叫不醒事件循环，中断一直生效不了。

    见 :ref:`判据只取决于被测的树`。
    """

    async with idle_kernel() as build:
        ticket = await _running(build, "import anyio\nprint('parked', flush=True)\nawait anyio.sleep_forever()")
        parked = await kernel_wait.wait(build, lambda state: "parked" in kernel_wait.as_text(state["output"]), timeout=10)
        assert parked.reason == "reached", parked
        # 让事件循环安静一会儿再中断：格子刚打印完，循环还有事在办，没有唤醒也照样很快生效，缺陷现不了形（2026-12-01 实测：
        # 去掉唤醒扩展，打印完立刻中断 0.15 s 生效，安静 0.5 s 后卡满时限）。这段窗口是被测的条件，不是在等别的任务。
        await anyio.sleep(0.5)
        await build.interrupt()
        # 时限只防挂住：正确的实现约 0.15 s。
        woke = await kernel_wait.wait(build, kernel_wait.cell_finished(ticket), timeout=10, silence=10)
        assert woke.reason == "reached", woke
        assert "CancelledError" in (woke.state["cell"]["error"] or ""), woke
