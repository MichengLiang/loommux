"""kernel 对象的命令：各在什么状态按得、按不得时守卫的原话，交格子时读格子头，哪些算一次操作。

见 :ref:`格子头：提交与等待写在一起`。

证明的规格：:ref:`命令 <kernel 对象::命令>`、:ref:`进程状态 <kernel 对象::进程状态>`。
"""

import signal
import subprocess
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path

import anyio
import pytest
from puppets import Puppet, puppet_kernel, refused, state
from testguards.tiers import tier

from loommux.contract.events import CellFinished, CellOutput, CellRunning, Notice, WatchFinished, WatchOutput, WatchStarted
from loommux.contract.refusals import OperatedSinceError
from loommux.keeper.kernel_object import kernel as kernel_module


async def test_a_starting_kernel_takes_no_cells_until_it_is_ready() -> None:
    async with puppet_kernel(ready=False) as puppet:
        handle = puppet.handle
        assert "kernel 还在启动" in await refused(handle.submit, "1")
        await puppet.ready()
        assert (await state(handle))["status"] == "idle"
        assert (await state(handle))["pid"] == 4242


async def test_the_header_full_output_is_read_on_submit_and_look_and_the_source_stays_whole() -> None:
    # 格子头是参数的另一种写法：--full-output 哪一处说了都算；原文连同格子头交给 kernel，在那里化掉。
    async with puppet_kernel() as puppet:
        handle = puppet.handle
        source = "%%loommux --full-output --done-within 900\nprint(1)"
        ticket = str(await handle.submit(source))
        await handle.look("%%loommux --full-output\nprogress")
        now = await state(handle)
        assert now["cell"]["full_output"] is True and now["cell"]["source"] == source
        assert now["glance"]["full_output"] is True
        await puppet.hears(CellRunning(ticket, 1), CellFinished(ticket, "ok", None))
        await handle.submit("print(2)")
        assert (await state(handle))["cell"]["full_output"] is False


async def test_set_description_changes_the_description_and_counts_as_an_operation() -> None:
    # 改描述是使用者发来的命令：描述换成这一句，最后操作写成此刻，号不变（:ref:`号与描述：号不变，描述可改`）。
    async with puppet_kernel() as puppet:
        handle = puppet.handle
        before = (await state(handle))["touched"]
        await handle.set_description("改跑全量测试")
        now = await state(handle)
        assert now["description"] == "改跑全量测试" and now["touched"] > before
        assert handle.descriptor.object_id == "1"
        # 规矩同申请：一行、不全是空白；不合时照声明拒收，什么都不改。
        for wrong in ("", "   ", "两行\n描述"):
            with pytest.raises(ValueError):
                await handle.set_description(wrong)
        assert (await state(handle))["description"] == "改跑全量测试"


async def test_a_header_that_does_not_parse_submits_nothing() -> None:
    async with puppet_kernel() as puppet:
        handle = puppet.handle
        with pytest.raises(ValueError, match="--wai"):
            await handle.submit("%%loommux --wai 5\nprint(1)")
        with pytest.raises(ValueError, match="--watch"):
            await handle.look("%%loommux --watch test\nprogress")
        now = await state(handle)
    assert now["cell"] is None and now["glance"] is None and now["status"] == "idle"


async def test_a_header_that_names_another_kernel_submits_nothing() -> None:
    # 每扇门都经过这个对象：格子头写着交给另一台，这一格不落到这里；写的是自己照常。
    async with puppet_kernel() as puppet:
        handle = puppet.handle
        with pytest.raises(ValueError, match="--kernel 写的是 2，这一格交到的 kernel 是 1"):
            await handle.submit("%%loommux --kernel 2\nprint(1)")
        with pytest.raises(ValueError, match="--kernel 写的是 1/1，这一眼交到的 kernel 是 1"):
            await handle.look("%%loommux --kernel 1/1\nprogress")
        now = await state(handle)
        assert now["cell"] is None and now["glance"] is None
        assert await handle.submit("%%loommux --kernel 1\nprint(1)") == "cell-1"
        assert await handle.look("%%loommux --kernel 1\nprogress") == "look-1"


@pytest.fixture
@tier("integration")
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
    """中断只写下最后操作，命令里直接发信号，只发给 kernel 进程：同一个进程组里的别的进程收不到它。"""

    leader, member = group
    async with puppet_kernel(pid=leader.pid) as puppet:
        handle = puppet.handle
        await handle.submit("while True: pass")
        await puppet.hears(CellRunning("cell-1", 1))
        before = await state(handle)
        await handle.interrupt()
        assert await anyio.to_thread.run_sync(leader.wait, 5) == -signal.SIGINT
        after = await state(handle)
        assert after["touched"] > before["touched"]
        assert {key: value for key, value in after.items() if key != "touched"} == {
            key: value for key, value in before.items() if key != "touched"
        }
        assert member.poll() is None, "同组的进程也收到了中断"


class Ticking:
    """一个每读一次走一秒的墙上时钟：每次操作写下的时刻都不同，测试照它认出是哪一次写的。"""

    def __init__(self) -> None:
        self.moment = datetime(2026, 11, 28, 9, 0, tzinfo=UTC)

    def __call__(self) -> datetime:
        self.moment += timedelta(seconds=1)
        return self.moment


async def test_every_operation_moves_the_last_operation_and_watching_does_not(monkeypatch: pytest.MonkeyPatch) -> None:
    """申请、交一格、看一眼、重启、回收写下最后操作；kernel 自己的动静、监视、环境的话与翻历史都不写（中断见上一条）。"""

    clock = Ticking()
    started = datetime.now().astimezone()
    async with puppet_kernel() as puppet:
        handle = puppet.handle
        assert started <= (await state(handle))["touched"] <= datetime.now().astimezone()
        monkeypatch.setattr(kernel_module, "wall_clock", clock)

        await handle.submit("print(1)")
        assert (await state(handle))["touched"] == clock.moment
        await puppet.hears(
            CellRunning("cell-1", 1),
            CellOutput("cell-1", "1\n"),
            WatchStarted("test", "cell-1", False),
            WatchOutput("test", "ok\n"),
            Notice("这一格跑了 1.2 秒"),
            CellFinished("cell-1", "ok", None),
            WatchFinished("test", "ok", None),
        )
        assert await handle.history() == []
        assert (await state(handle))["touched"] == clock.moment

        for operate in (lambda: handle.look("progress"), handle.restart, handle.recycle):
            await operate()
            assert (await state(handle))["touched"] == clock.moment
            await puppet.ready((await state(handle))["launch"])


async def test_recycling_with_what_the_caller_saw_refuses_once_someone_operated_since() -> None:
    """回收带上看到的最后操作：那以后又有人操作过就拒绝，什么都不改；对得上才收。"""

    async with puppet_kernel() as puppet:
        handle = puppet.handle
        seen = (await state(handle))["touched"]
        ticket = str(await handle.submit("print(1)"))
        await puppet.hears(CellFinished(ticket, "ok", None))
        before = await state(handle)
        with pytest.raises(OperatedSinceError, match=r"这个 kernel 在你看到以后又被操作过（最后操作 \d\d:\d\d:\d\d），没有回收"):
            await handle.recycle(seen=seen)
        assert await state(handle) == before
        await handle.recycle(seen=before["touched"])
        assert (await state(handle))["status"] == "stopping"


async def test_recycling_is_pressed_once_and_nothing_brings_the_kernel_back() -> None:
    async with puppet_kernel() as puppet:
        handle = puppet.handle
        await handle.recycle()
        assert (await state(handle))["status"] == "stopping"
        assert "已经在回收" in await refused(handle.recycle)
        await puppet.ready(1, 4444)
        assert (await state(handle))["status"] == "stopping"


async def test_a_look_is_refused_for_the_same_reasons_a_cell_is_when_the_process_cannot_take_code() -> None:
    async with puppet_kernel(ready=False) as puppet:
        handle = puppet.handle
        assert "kernel 还在启动" in await refused(handle.look, "1")
        await puppet.ready()
        await puppet.died("进程自己退出了，退出码 3")
        assert "kernel 的进程已经退出：restart 或 recycle" in await refused(handle.look, "1")


@asynccontextmanager
async def kernel_in(status: str) -> AsyncIterator[Puppet]:
    """一个停在 status 的 kernel：没有监督，结论由测试说出。"""

    async with puppet_kernel(ready=status not in ("starting", "failed")) as puppet:
        handle = puppet.handle
        match status:
            case "restarting":
                await handle.restart()
            case "stopping":
                await handle.recycle()
            case "dead":
                await puppet.died("进程退出了，退出码 3")
            case "failed":
                await puppet.failed("FileNotFoundError: /nowhere")
        assert (await state(handle))["status"] == status
        yield puppet


# 规格“进程状态”那张表的最后一列（history 另有测试），与“命令”一节里守卫的原话。
PRESSABLE = {
    "starting": {"recycle"},
    "restarting": {"recycle"},
    "stopping": set(),
    "dead": {"restart", "recycle"},
    "failed": {"restart", "recycle"},
}
UNREACHABLE = {
    "starting": "kernel 还在启动",
    "restarting": "kernel 正在重启",
    "stopping": "kernel 正在回收",
    "dead": "kernel 的进程已经退出：restart 或 recycle",
    "failed": "kernel 没能启动：restart 或 recycle",
}
REFUSALS = {
    "submit": UNREACHABLE,
    "look": UNREACHABLE,
    "restart": {"starting": "kernel 还在启动", "restarting": "已经在重启", "stopping": "kernel 正在回收"},
    "recycle": {"stopping": "已经在回收"},
    "interrupt": dict.fromkeys(UNREACHABLE, "没有正在执行的格子"),
}


@pytest.mark.parametrize("command", list(REFUSALS))
@pytest.mark.parametrize("status", list(PRESSABLE))
async def test_each_state_takes_only_the_commands_the_spec_lists(status: str, command: str) -> None:
    """按得了的照常生效；按不了的以守卫的原话拒绝，最后操作不变（自动回收与 seen 的核对都靠它准）。"""

    arguments = ("1",) if command in ("submit", "look") else ()
    async with kernel_in(status) as puppet:
        handle = puppet.handle
        before = (await state(handle))["touched"]
        if command in PRESSABLE[status]:
            await getattr(handle, command)(*arguments)
        else:
            assert REFUSALS[command][status] in await refused(getattr(handle, command), *arguments)
            assert (await state(handle))["touched"] == before


def _no_such_pid() -> int:
    return int(Path("/proc/sys/kernel/pid_max").read_text()) + 1


async def test_an_interrupt_after_the_process_is_gone_does_nothing() -> None:
    # 进程恰好已经退出、退出的结论还没交回：信号没有人收，命令照常写下最后操作，不报错。进程号取比 pid_max 还大的，
    # 一定不存在；不用“起一个进程再等它退出”：那个号可能马上被别的进程复用，SIGINT 就落到它身上。
    async with puppet_kernel(pid=_no_such_pid()) as puppet:
        handle = puppet.handle
        await handle.submit("while True: pass")
        await puppet.hears(CellRunning("cell-1", 1))
        before = (await state(handle))["touched"]
        await handle.interrupt()
        now = await state(handle)
        assert (now["status"], now["touched"] > before) == ("busy", True)
