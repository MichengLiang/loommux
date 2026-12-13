"""kernel 对象：守卫的原话、状态的流转、槽位的覆盖、旧一生的结论（:ref:`loommux 规格::kernel 对象`）。

在本地 Runtime 里打开一个 Kernel，没有监督：命令只改状态，监督的结论与读者的事件由测试经私有入口提交。

见 :ref:`交付：产出原样，交到读的人眼前那一次有上界`、:ref:`格子头：提交与等待写在一起`、:ref:`环境的话的上界`、:ref:`kernel 对象只放此刻`。

证明的规格：:ref:`状态 <kernel 对象::状态>`、:ref:`进程状态 <kernel 对象::进程状态>`、:ref:`命令 <kernel 对象::命令>`。
"""

import signal
import subprocess
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Literal

import anyio
import pytest
from hypermorph import CommandUnavailableError, ObjectHandle, PythonClient, Runtime, StateUpdate
from testguards.tiers import tier

from loommux.contract import delivery
from loommux.contract.events import (
    CellFinished,
    CellMoved,
    CellOutput,
    CellRunning,
    Notice,
    WatchCancelling,
    WatchFinished,
    WatchMoved,
    WatchOutput,
    WatchReminded,
    WatchStarted,
)
from loommux.contract.refusals import LetterTooLongError, OperatedSinceError
from loommux.contract.segments import Display
from loommux.keeper import kernel as kernel_module
from loommux.keeper.kernel import Kernel
from loommux.observer import conditions

# 监督在就绪时交来这一生的历史库；这些测试不翻历史，一个不存在的路径就够。
HISTORY = Path("/nonexistent/history.sqlite")


@asynccontextmanager
async def kernel(*, ready: bool = True, pid: int = 4242) -> AsyncIterator[tuple[Runtime, Kernel, ObjectHandle[Any]]]:
    async with Runtime() as runtime, runtime.object_group() as objects, PythonClient.local(runtime) as client:
        instance = objects.open("1", Kernel(identity="1", cwd="/work", description="测试"))
        if ready:
            await runtime.submit(instance._ready, 1, pid, HISTORY, ("3.13", "9.0"), None)
        yield runtime, instance, await client.get("1")


async def state(handle: ObjectHandle[Any]) -> dict[str, Any]:
    return (await handle.snapshot()).to_dict()


async def refused(command: Any, *args: Any) -> str:
    with pytest.raises(CommandUnavailableError) as raised:
        await command(*args)
    return str(raised.value)


async def test_a_starting_kernel_takes_no_cells_until_it_is_ready() -> None:
    async with kernel(ready=False) as (runtime, instance, handle):
        assert "kernel 还在启动" in await refused(handle.submit, "1")
        await runtime.submit(instance._ready, 1, 4242, HISTORY, ("3.13", "9.0"), None)
        assert (await state(handle))["status"] == "idle"
        assert (await state(handle))["pid"] == 4242


async def test_full_output_is_the_cells_own_contract_kept_on_its_slot() -> None:
    # 要不要全文是交格子的人说的：记在槽位上，任何人醒来看到这一格都照它交付。
    async with kernel() as (_, _instance, handle):
        await handle.submit("print(1)", full_output=True)
        await handle.look("progress", full_output=True)
        now = await state(handle)
    assert now["cell"]["full_output"] is True and now["glance"]["full_output"] is True


async def test_the_header_full_output_is_read_on_submit_and_look_and_the_source_stays_whole() -> None:
    # 格子头是参数的另一种写法：--full-output 哪一处说了都算；原文连同格子头交给 kernel，在那里化掉。
    async with kernel() as (runtime, instance, handle):
        source = "%%loommux --full-output --wait 900\nprint(1)"
        ticket = str(await handle.submit(source))
        await handle.look("%%loommux --full-output\nprogress")
        now = await state(handle)
        assert now["cell"]["full_output"] is True and now["cell"]["source"] == source
        assert now["glance"]["full_output"] is True
        await runtime.submit(instance._accept, 1, CellRunning(ticket, 1))
        await runtime.submit(instance._accept, 1, CellFinished(ticket, "ok", None))
        await handle.submit("print(2)")
        assert (await state(handle))["cell"]["full_output"] is False


async def test_set_description_changes_the_description_and_counts_as_an_operation() -> None:
    # 改描述是使用者发来的命令：描述换成这一句，最后操作写成此刻，号不变（:ref:`号与描述：号不变，描述可改`）。
    async with kernel() as (_, _instance, handle):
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


def _works(identity: str) -> str | None:
    return {"8": "改 store.py"}.get(identity)


@asynccontextmanager
async def mailed() -> AsyncIterator[tuple[Runtime, Kernel, ObjectHandle[Any], ObjectHandle[Any]]]:
    """1 号 kernel，与两个寄信的人手里它的句柄：8 号 kernel 的，和命令行前的小亮的。"""

    async with Runtime() as runtime, runtime.object_group() as objects:
        instance = objects.open("1", Kernel(identity="1", cwd="/work", description="测试", describe=_works))
        await runtime.submit(instance._ready, 1, 4242, HISTORY, ("3.13", "9.0"), None)
        async with PythonClient.local(runtime, caller="8") as eight, PythonClient.local(runtime, caller="小亮") as person:
            yield runtime, instance, await eight.get("1"), await person.get("1")


async def test_a_letter_lands_on_the_next_page_signed_by_the_connection() -> None:
    # 信走信箱：闲着时等下一格，跑着时落在这一格；署名取自连接，kernel 的带上它此刻的描述（:ref:`寄信：写给另一台 kernel 前面的人`）。
    async with mailed() as (runtime, instance, eight, person):
        before = (await state(eight))["touched"]
        await eight.post("改完了\n重启一下再用")
        waiting = await state(eight)
        assert waiting["mailbox"] == ["✉ 来自 kernel 8（改 store.py）：改完了\n重启一下再用"] and waiting["notices"] == []
        assert waiting["touched"] == before, "寄信不算操作过收信的那一台"

        ticket = str(await eight.submit("1"))
        await runtime.submit(instance._accept, 1, CellRunning(ticket, 1))
        await person.post("先停一下")
        now = await state(eight)
        assert now["notices"] == [*waiting["mailbox"], "✉ 来自 小亮：先停一下"] and now["mailbox"] == []


async def test_a_letter_that_does_not_fit_is_refused_and_the_earlier_ones_stay() -> None:
    # 越线换成报告是对环境里的工具说的；信的另一头有人，当场告诉他没寄出。别人的信各记各的。
    async with mailed() as (_, _instance, eight, person):
        await eight.post("第一封")
        with pytest.raises(LetterTooLongError, match="没有寄出"):
            await eight.post(" x" * delivery.LIMIT)
        await person.post("别人的照收")
        assert (await state(eight))["mailbox"] == ["✉ 来自 kernel 8（改 store.py）：第一封", "✉ 来自 小亮：别人的照收"]
        with pytest.raises(ValueError):
            await eight.post("  \n ")


async def test_a_letter_waits_for_the_next_life_but_not_for_a_kernel_being_recycled() -> None:
    async with mailed() as (runtime, instance, eight, _person):
        await runtime.submit(instance._died, 1, "进程退出了")
        await eight.post("起来以后看")
        await eight.restart()
        await runtime.submit(instance._ready, 2, 4343, HISTORY, ("3.13", "9.0"), None)
        await eight.submit("1")
        assert (await state(eight))["notices"] == ["✉ 来自 kernel 8（改 store.py）：起来以后看"]
        await eight.recycle()
        assert "kernel 正在回收" in await refused(eight.post, "来不及了")


async def _ran(runtime: Runtime, instance: Kernel, number: int, status: Literal["ok", "error"] = "ok") -> None:
    """这一生第 ``number`` 格跑完。"""

    await runtime.submit(instance._accept, 1, CellFinished(f"cell-{number}", status, None))


async def test_the_next_cell_says_which_one_was_never_read_and_brings_what_nobody_heard() -> None:
    # loommux#040：闹钟先响，读的人走开以后信才到；他没有回来看就交了下一格（:ref:`没看过就过去了的一格`）。
    async with mailed() as (runtime, instance, eight, person):
        await eight.submit("long")
        await runtime.submit(instance._accept, 1, CellRunning("cell-1", 1))
        await person.post("走之前读到了")
        before = (await state(eight))["touched"]
        await eight.left("cell-1", 1)
        assert (await state(eight))["touched"] == before, "走了不算操作过它"
        await person.post("走之后才到")
        await _ran(runtime, instance, 1)
        await eight.post("两格之间到的")

        # 下一格也没有人看：一格接一格带下去，各自写着是哪一格。
        await eight.submit("long too")
        first = "↩ In [1] 跑完了，你还没看过：输出在 Outputs[1]。它那一页上还有这些话："
        missed = ["✉ 来自 小亮：走之后才到", "✉ 来自 kernel 8（改 store.py）：两格之间到的"]
        assert (await state(eight))["notices"] == [first, *missed]
        await runtime.submit(instance._accept, 1, CellRunning("cell-2", 2))
        await eight.left("cell-2", 0)
        await _ran(runtime, instance, 2, "error")
        await eight.submit("read")
        second = "↩ In [2] 出错了，你还没看过：输出在 Outputs[2]。它那一页上还有这些话："
        assert (await state(eight))["notices"] == [second, first, *missed]
        # 带来的照旧算在寄信的人名下，账与话仍一一对得上。
        with pytest.raises(LetterTooLongError):
            await person.post(" x" * (delivery.LIMIT - 5))
        await person.post("还装得下")
        assert (await state(eight))["notices"][-1] == "✉ 来自 小亮：还装得下"


async def test_a_cell_read_to_its_end_or_never_waited_for_is_not_brought_up() -> None:
    async with mailed() as (runtime, instance, eight, _person):
        # 没有人在等的一格（页面上交的）不欠。
        await eight.submit("a")
        await runtime.submit(instance._accept, 1, CellRunning("cell-1", 1))
        await _ran(runtime, instance, 1)
        await eight.submit("b")
        assert (await state(eight))["notices"] == []
        # 走了又回来看到跑完的样子。
        await runtime.submit(instance._accept, 1, CellRunning("cell-2", 2))
        await eight.left("cell-2", 0)
        await _ran(runtime, instance, 2)
        assert (await state(eight))["cell"]["unread"] == 0
        await eight.delivered([], cell="cell-2")
        assert (await state(eight))["cell"]["unread"] is None
        await eight.submit("c")
        assert (await state(eight))["notices"] == []
        # 说得晚了，那一格已经过去：不记到后来的这一格上。
        await eight.left("cell-2", 0)
        assert (await state(eight))["cell"]["unread"] is None


async def test_an_interrupted_cell_is_brought_up_only_for_what_nobody_heard(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(kernel_module, "native", SimpleNamespace(interrupt=lambda _pid: None))
    async with mailed() as (runtime, instance, eight, person):
        for number, letter in ((1, None), (2, "别跑了，用我这份")):
            await eight.submit("stuck")
            await runtime.submit(instance._accept, 1, CellRunning(f"cell-{number}", number))
            await eight.left(f"cell-{number}", 0)
            if letter is not None:
                await person.post(letter)
            await eight.interrupt()
            await _ran(runtime, instance, number, "error")
        await eight.submit("next")
        assert (await state(eight))["notices"] == [
            "↩ In [2] 被中断了，你还没看过：输出在 Outputs[2]。它那一页上还有这些话：",
            "✉ 来自 小亮：别跑了，用我这份",
        ]


async def test_what_nobody_heard_before_a_restart_waits_for_the_next_life() -> None:
    async with mailed() as (runtime, instance, eight, person):
        for launch, letter in ((1, None), (2, "先别提交")):
            await eight.submit("long")
            ticket = f"cell-{launch}"
            await runtime.submit(instance._accept, launch, CellRunning(ticket, 1))
            await eight.left(ticket, 0)
            if letter is not None:
                await person.post(letter)
            await eight.restart()
            await runtime.submit(instance._ready, launch + 1, 4242, HISTORY, ("3.13", "9.0"), None)
        assert (await state(eight))["mailbox"] == [
            "↩ In [1] 没跑完就随上一生丢了，那一页你没有看到。它那一页上还有这些话：",
            "✉ 来自 小亮：先别提交",
        ]


async def test_a_header_that_does_not_parse_submits_nothing() -> None:
    async with kernel() as (_, _instance, handle):
        with pytest.raises(ValueError, match="--wai"):
            await handle.submit("%%loommux --wai 5\nprint(1)")
        with pytest.raises(ValueError, match="--watch"):
            await handle.look("%%loommux --watch test\nprogress")
        now = await state(handle)
    assert now["cell"] is None and now["glance"] is None and now["status"] == "idle"


async def test_a_header_that_names_another_kernel_submits_nothing() -> None:
    # 每扇门都经过这个对象：格子头写着交给另一台，这一格不落到这里；写的是自己照常。
    async with kernel() as (_, _instance, handle):
        with pytest.raises(ValueError, match="--kernel 写的是 2，这一格交到的 kernel 是 1"):
            await handle.submit("%%loommux --kernel 2\nprint(1)")
        with pytest.raises(ValueError, match="--kernel 写的是 1/1，这一眼交到的 kernel 是 1"):
            await handle.look("%%loommux --kernel 1/1\nprogress")
        now = await state(handle)
        assert now["cell"] is None and now["glance"] is None
        assert await handle.submit("%%loommux --kernel 1\nprint(1)") == "cell-1"
        assert await handle.look("%%loommux --kernel 1\nprogress") == "look-1"


async def test_a_cell_takes_the_slot_and_the_kernel_refuses_the_next_until_it_ends() -> None:
    async with kernel() as (runtime, instance, handle):
        assert await handle.submit("print(1)") == "cell-1"
        now = await state(handle)
        assert now["status"] == "busy" and now["cell"]["status"] == "queued"
        assert now["cell"]["source"] == "print(1)"
        assert "正在执行 cell-1，等它结束再交" in await refused(handle.submit, "2")
        assert "cell-1 还没开始执行" in await refused(handle.interrupt)

        await runtime.submit(instance._accept, 1, CellRunning("cell-1", 1))
        await runtime.submit(instance._accept, 1, CellOutput("cell-1", "1\n"))
        await runtime.submit(instance._accept, 1, CellFinished("cell-1", "error", "KeyboardInterrupt: "))
        now = await state(handle)
        assert now["status"] == "idle" and now["output"] == ["1\n"]
        assert now["cell"] == {
            "ticket": "cell-1",
            "number": 1,
            "source": "print(1)",
            "status": "error",
            "error": "KeyboardInterrupt: ",
            "full_output": False,
            "started": None,
            "finished": None,
            "unread": None,
            "moved": None,
        }
        assert "没有正在执行的格子" in await refused(handle.interrupt)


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
    async with kernel(pid=leader.pid) as (runtime, instance, handle):
        await handle.submit("while True: pass")
        await runtime.submit(instance._accept, 1, CellRunning("cell-1", 1))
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
    async with kernel() as (runtime, instance, handle):
        assert started <= (await state(handle))["touched"] <= datetime.now().astimezone()
        monkeypatch.setattr(kernel_module, "wall_clock", clock)

        await handle.submit("print(1)")
        assert (await state(handle))["touched"] == clock.moment
        for event in (
            CellRunning("cell-1", 1),
            CellOutput("cell-1", "1\n"),
            WatchStarted("test", "cell-1", False),
            WatchOutput("test", "ok\n"),
            Notice("这一格跑了 1.2 秒"),
            CellFinished("cell-1", "ok", None),
            WatchFinished("test", "ok", None),
        ):
            await runtime.submit(instance._accept, 1, event)
        assert await handle.history() == []
        assert (await state(handle))["touched"] == clock.moment

        for operate in (lambda: handle.look("progress"), handle.restart, handle.recycle):
            await operate()
            assert (await state(handle))["touched"] == clock.moment
            await runtime.submit(instance._ready, (await state(handle))["launch"], 4242, HISTORY, ("3.13", "9.0"), None)


async def test_recycling_with_what_the_caller_saw_refuses_once_someone_operated_since() -> None:
    """回收带上看到的最后操作：那以后又有人操作过就拒绝，什么都不改；对得上才收。"""

    async with kernel() as (runtime, instance, handle):
        seen = (await state(handle))["touched"]
        ticket = str(await handle.submit("print(1)"))
        await runtime.submit(instance._accept, 1, CellFinished(ticket, "ok", None))
        before = await state(handle)
        with pytest.raises(OperatedSinceError, match=r"这个 kernel 在你看到以后又被操作过（最后操作 \d\d:\d\d:\d\d），没有回收"):
            await handle.recycle(seen=seen)
        assert await state(handle) == before
        await handle.recycle(seen=before["touched"])
        assert (await state(handle))["status"] == "stopping"


async def test_a_new_cell_clears_the_slot_and_late_words_of_the_old_one_are_dropped() -> None:
    async with kernel() as (runtime, instance, handle):
        await handle.submit("a")
        await runtime.submit(instance._accept, 1, Notice("这一格跑了 1.2 秒"))
        await runtime.submit(instance._accept, 1, CellFinished("cell-1", "ok", None))
        assert (await state(handle))["notices"] == ["这一格跑了 1.2 秒"]
        await handle.submit("b")
        await runtime.submit(instance._accept, 1, CellOutput("cell-1", "late\n"))
        now = await state(handle)
        assert (now["cell"]["ticket"], now["output"], now["notices"]) == ("cell-2", [], [])


async def test_words_said_while_no_cell_runs_wait_in_the_mailbox_for_the_next_cell() -> None:
    # 话归说出时正在跑的那一格；没有格子在跑时说的放进信箱，交下一格时整批送进那一格，再交进来一格才擦掉（loommux#021）。
    async with kernel() as (runtime, instance, handle):
        await handle.submit("a")
        await runtime.submit(instance._accept, 1, Notice("a 跑着时说的"))
        await runtime.submit(instance._accept, 1, CellFinished("cell-1", "ok", None))
        await runtime.submit(instance._accept, 1, Notice("两格之间说的"))
        # 信不在上一格的板上：回头读那一页的人看到的是它跑着时的样子。
        now = await state(handle)
        assert (now["notices"], now["mailbox"]) == (["a 跑着时说的"], ["两格之间说的"])
        await handle.submit("b")
        now = await state(handle)
        assert (now["notices"], now["mailbox"]) == (["两格之间说的"], [])
        await runtime.submit(instance._accept, 1, Notice("b 跑着时说的"))
        assert (await state(handle))["notices"] == ["两格之间说的", "b 跑着时说的"]
        await runtime.submit(instance._accept, 1, CellFinished("cell-2", "ok", None))
        await handle.submit("c")
        now = await state(handle)
        assert (now["notices"], now["mailbox"]) == ([], [])


async def test_words_from_the_mailbox_count_against_the_next_cells_budget_not_the_last_ones() -> None:
    async with kernel() as (runtime, instance, handle):
        await handle.submit("a")
        await runtime.submit(instance._accept, 1, Notice(" z" * 8000, spoke=HOOK))
        await runtime.submit(instance._accept, 1, CellFinished("cell-1", "ok", None))
        # 信箱另起一本账：上一格说过的不算进来。
        await runtime.submit(instance._accept, 1, Notice(" a" * 8000, spoke=HOOK))
        now = await state(handle)
        assert (now["notices"], now["mailbox"]) == ([" z" * 8000], [" a" * 8000])
        await handle.submit("b")
        # 送过来的算进这一格。
        await runtime.submit(instance._accept, 1, Notice(" b" * 300, spoke=HOOK))
        (report,) = (await state(handle))["notices"]
        assert report.startswith("⚠ 环境的话越过上界：没有登记的说话者在这一格说了 8,300 token"), report


async def test_the_mailbox_outlives_a_restart_and_goes_to_the_new_lifes_first_cell() -> None:
    async with kernel() as (runtime, instance, handle):
        await handle.submit("a")
        await runtime.submit(instance._accept, 1, Notice("a 跑着时说的"))
        await runtime.submit(instance._accept, 1, CellFinished("cell-1", "ok", None))
        await runtime.submit(instance._accept, 1, Notice("重启之前、两格之间说的"))
        await handle.restart()
        await runtime.submit(instance._ready, 2, 4343, HISTORY, ("3.13", "9.0"), None)
        now = await state(handle)
        assert (now["notices"], now["mailbox"]) == ([], ["重启之前、两格之间说的"])
        await runtime.submit(instance._accept, 2, Notice("新一生就绪以后、第一格之前说的"))
        await handle.submit("b")
        now = await state(handle)
        assert (now["notices"], now["mailbox"]) == (["重启之前、两格之间说的", "新一生就绪以后、第一格之前说的"], [])

        # 格子跑着时按下重启：那一格说的随它丢了。
        await runtime.submit(instance._accept, 2, Notice("b 跑着时说的"))
        await handle.restart()
        await runtime.submit(instance._ready, 3, 4444, HISTORY, ("3.13", "9.0"), None)
        now = await state(handle)
        assert (now["notices"], now["mailbox"]) == ([], [])


async def test_watches_stream_into_their_slots_and_a_new_watch_replaces_the_old() -> None:
    async with kernel() as (runtime, instance, handle):
        for event in (WatchStarted("test", "cell-1", True), WatchOutput("test", "1 passed\n"), WatchOutput("test", "2 passed\n")):
            await runtime.submit(instance._accept, 1, event)
        await runtime.submit(instance._accept, 1, WatchFinished("test", "ok", None))
        assert (await state(handle))["watches"]["test"] == {
            "status": "ok",
            "output": ["1 passed\n2 passed\n"],
            "error": None,
            "ticket": "cell-1",
            "full_output": True,
            "started": None,
            "finished": None,
            "kind": "plain",
            "remind": None,
            "belongs": None,
            "delivered": False,
            "reminded_by": None,
            "cancelling": False,
            "moved": None,
        }
        # 新登记的同名监视换掉旧的：登记它的格子与它的约定都是新的。
        await runtime.submit(instance._accept, 1, WatchStarted("test", None, False))
        assert (await state(handle))["watches"]["test"] == {
            "status": "running",
            "output": [],
            "error": None,
            "ticket": None,
            "full_output": False,
            "started": None,
            "finished": None,
            "kind": "plain",
            "remind": None,
            "belongs": None,
            "delivered": False,
            "reminded_by": None,
            "cancelling": False,
            "moved": None,
        }


async def test_a_watch_that_ends_while_a_cell_runs_leaves_when_the_next_cell_comes_in() -> None:
    # 结局归它结束时正在跑的那一格；结局送到了，那一格过去、再交进来一格时退场（:ref:`kernel 对象只放此刻`）。
    async with kernel() as (runtime, instance, handle):
        await handle.submit("a")
        await runtime.submit(instance._accept, 1, WatchStarted("quick", "cell-1", False))
        await runtime.submit(instance._accept, 1, WatchStarted("slow", "cell-1", False))
        await runtime.submit(instance._accept, 1, WatchFinished("quick", "ok", None))
        await runtime.submit(instance._accept, 1, CellFinished("cell-1", "ok", None))
        assert sorted((await state(handle))["watches"]) == ["quick", "slow"]
        await handle.delivered(["quick"])
        await handle.submit("b")
        # 还在跑的照旧留着。
        assert sorted((await state(handle))["watches"]) == ["slow"]


async def test_an_ending_not_yet_delivered_stays_and_belongs_to_the_next_cell_until_a_page_brings_it() -> None:
    # 读的人没等到第 1 格的最后一页就交了第 2 格：没送到的信不随监视退场，归第 2 格；被取消的不是信，照常退场
    # （:ref:`约定与安灯：活过了等待的监视`）。
    async with kernel() as (runtime, instance, handle):
        await handle.submit("a")
        await runtime.submit(instance._accept, 1, WatchStarted("short", "cell-1", False, remind=100))
        await runtime.submit(instance._accept, 1, WatchStarted("gone", "cell-1", False, remind=100))
        await runtime.submit(instance._accept, 1, WatchFinished("short", "ok", None))
        await runtime.submit(instance._accept, 1, WatchFinished("gone", "cancelled", None))
        await runtime.submit(instance._accept, 1, CellFinished("cell-1", "ok", None))
        await handle.submit("b")
        watches = (await state(handle))["watches"]
        assert sorted(watches) == ["short"] and watches["short"]["belongs"] == "cell-2"
        await runtime.submit(instance._accept, 1, CellFinished("cell-2", "ok", None))
        await handle.submit("c")
        assert (await state(handle))["watches"]["short"]["belongs"] == "cell-3"
        await handle.delivered(["short"])
        await runtime.submit(instance._accept, 1, CellFinished("cell-3", "ok", None))
        await handle.submit("d")
        assert (await state(handle))["watches"] == {}


async def test_a_watch_that_ends_between_cells_stays_for_the_next_cell_and_leaves_after_it() -> None:
    async with kernel() as (runtime, instance, handle):
        await handle.submit("a")
        await runtime.submit(instance._accept, 1, WatchStarted("late", "cell-1", False))
        await runtime.submit(instance._accept, 1, CellFinished("cell-1", "ok", None))
        await runtime.submit(instance._accept, 1, WatchFinished("late", "ok", None))
        await handle.submit("b")
        assert (await state(handle))["watches"]["late"]["status"] == "ok"
        # 第 2 格的那一页以信送了它。
        await handle.delivered(["late"])
        await runtime.submit(instance._accept, 1, CellFinished("cell-2", "ok", None))
        await handle.submit("c")
        assert (await state(handle))["watches"] == {}

        # 同名的新监视在两格之间结束过的那个名字下登记、在格子里结束：它归这一格，下一格就退场。
        await runtime.submit(instance._accept, 1, WatchStarted("late", "cell-3", False))
        await runtime.submit(instance._accept, 1, CellFinished("cell-3", "ok", None))
        await runtime.submit(instance._accept, 1, WatchFinished("late", "ok", None))
        await handle.submit("d")
        await runtime.submit(instance._accept, 1, WatchStarted("late", "cell-4", False))
        await runtime.submit(instance._accept, 1, WatchFinished("late", "ok", None))
        await runtime.submit(instance._accept, 1, CellFinished("cell-4", "ok", None))
        await handle.delivered(["late"])
        await handle.submit("e")
        assert (await state(handle))["watches"] == {}


async def test_a_watch_lost_to_a_restart_stays_for_the_new_lifes_first_cell() -> None:
    # 重启时还在跑的记为丢了：那时没有格子在跑，同样过了下一格才退场，点名等它的人在那之前读得到它随上一生丢了。
    async with kernel() as (runtime, instance, handle):
        await handle.submit("a")
        await runtime.submit(instance._accept, 1, WatchStarted("slow", "cell-1", False))
        await handle.restart()
        await runtime.submit(instance._ready, 2, 4343, HISTORY, ("3.13", "9.0"), None)
        assert (await state(handle))["watches"]["slow"]["status"] == "lost"
        await handle.submit("b")
        assert (await state(handle))["watches"]["slow"]["status"] == "lost"
        await runtime.submit(instance._accept, 2, CellFinished("cell-2", "ok", None))
        await handle.submit("c")
        assert (await state(handle))["watches"] == {}


async def test_a_restart_loses_what_had_not_finished_at_once_and_the_new_life_starts_with_no_cell() -> None:
    # 重启与回收一样是使用者结束这一生的决定：按下的那一刻没跑完的就丢了，等它们的人随即醒来。新一生就绪时“最近一格”
    # 与“最近一眼”清空：这一生还没交过格子（loommux#011）。监视按名字留着，状态是 lost，点名等它的人读得到它丢了。
    async with kernel() as (runtime, instance, handle):
        await handle.submit("await forever()")
        await runtime.submit(instance._accept, 1, CellRunning("cell-1", 1))
        await runtime.submit(instance._accept, 1, CellOutput("cell-1", "half\n"))
        await runtime.submit(instance._accept, 1, WatchStarted("slow", None, False))
        await handle.look("progress")
        await handle.restart()
        now = await state(handle)
        assert (now["status"], now["launch"]) == ("restarting", 2)
        assert (now["cell"]["status"], now["glance"]["status"], now["watches"]["slow"]["status"]) == ("lost", "lost", "lost")
        # 丢了没有消息可取时刻：结束记的是按下重启的那一刻。
        assert now["cell"]["finished"] is not None and now["watches"]["slow"]["finished"] is not None
        assert "已经在重启" in await refused(handle.restart)
        await runtime.submit(instance._ready, 2, 4343, HISTORY, ("3.13", "9.0"), None)
        now = await state(handle)
        assert (now["status"], now["pid"], now["cell"], now["output"], now["glance"], now["glance_output"], now["notices"]) == (
            "idle",
            4343,
            None,
            [],
            None,
            [],
            [],
        )
        assert now["watches"]["slow"]["status"] == "lost"


async def test_the_slots_keep_the_kernel_stamped_times() -> None:
    t0, t1, t2 = (datetime(2026, 11, 28, 12, 0, second, tzinfo=UTC) for second in (0, 1, 4))
    async with kernel() as (runtime, instance, handle):
        await handle.submit("x")
        await runtime.submit(instance._accept, 1, CellRunning("cell-1", 1, t0))
        await runtime.submit(instance._accept, 1, WatchStarted("w", "cell-1", False, t0))
        await runtime.submit(instance._accept, 1, CellFinished("cell-1", "ok", None, t1))
        await runtime.submit(instance._accept, 1, WatchFinished("w", "ok", None, t2))
        now = await state(handle)
        assert (now["cell"]["started"], now["cell"]["finished"]) == (t0, t1)
        assert (now["watches"]["w"]["started"], now["watches"]["w"]["finished"]) == (t0, t2)


async def test_a_watch_records_whether_it_is_waited_for_now_kept_for_later_or_a_service() -> None:
    # :ref:`约定与安灯：活过了等待的监视`：普通的此刻就等，它的约定时刻是登记它的那一格结束的时刻；带约定的约在登记时刻
    # 加上秒数；服务没有约定。
    t0 = datetime(2026, 12, 3, 12, 0, 0, tzinfo=UTC)
    t1 = t0 + timedelta(seconds=2)
    async with kernel() as (runtime, instance, handle):
        await handle.submit("a")
        await runtime.submit(instance._accept, 1, WatchStarted("plain", "cell-1", False, t0))
        await runtime.submit(instance._accept, 1, WatchStarted("later", "cell-1", False, t0, remind=90))
        await runtime.submit(instance._accept, 1, WatchStarted("web", "cell-1", False, t0, service=True))
        watches = (await state(handle))["watches"]
        assert [(watches[name]["kind"], watches[name]["remind"]) for name in ("plain", "later", "web")] == [
            ("plain", None),
            ("appointment", t0 + timedelta(seconds=90)),
            ("service", None),
        ]
        await runtime.submit(instance._accept, 1, CellFinished("cell-1", "ok", None, t1))
        watches = (await state(handle))["watches"]
        assert [watches[name]["remind"] for name in ("plain", "later", "web")] == [t1, t0 + timedelta(seconds=90), None]


async def test_a_new_appointment_moves_the_time_and_leaves_services_and_ended_watches_alone() -> None:
    t0 = datetime(2026, 12, 3, 12, 0, 0, tzinfo=UTC)
    t5 = t0 + timedelta(seconds=5)
    async with kernel() as (runtime, instance, handle):
        await handle.submit("a")
        for event in (
            WatchStarted("plain", "cell-1", False, t0),
            WatchStarted("web", "cell-1", False, t0, service=True),
            WatchStarted("done", "cell-1", False, t0),
            WatchFinished("done", "ok", None, t0),
        ):
            await runtime.submit(instance._accept, 1, event)
        for name in ("plain", "web", "done"):
            await runtime.submit(instance._accept, 1, WatchReminded(name, 60, t5))
        watches = (await state(handle))["watches"]
        # 普通的改约以后就是带约定的：它不再拖住格子，到点才亮。
        assert (watches["plain"]["kind"], watches["plain"]["remind"]) == ("appointment", t5 + timedelta(seconds=60))
        assert (watches["web"]["kind"], watches["web"]["remind"]) == ("service", None)
        assert (watches["done"]["kind"], watches["done"]["remind"]) == ("plain", None)


async def test_a_new_appointment_remembers_its_cell_and_a_cancel_request_marks_a_running_watch_handled() -> None:
    # :ref:`约定与安灯：活过了等待的监视`：改约它的那一格的那一页上不亮；取消从请求那一刻起就算处理过，不等它落地。
    t0 = datetime(2026, 12, 3, 12, 0, 0, tzinfo=UTC)
    async with kernel() as (runtime, instance, handle):
        await handle.submit("a")
        for event in (
            WatchStarted("train", "cell-1", False, t0),
            WatchStarted("done", "cell-1", False, t0),
            WatchFinished("done", "ok", None, t0),
        ):
            await runtime.submit(instance._accept, 1, event)
        await runtime.submit(instance._accept, 1, WatchReminded("train", 0, t0, "cell-1"))
        assert (await state(handle))["watches"]["train"]["reminded_by"] == "cell-1"
        for name in ("train", "done"):
            await runtime.submit(instance._accept, 1, WatchCancelling(name, t0))
        watches = (await state(handle))["watches"]
        assert (watches["train"]["cancelling"], watches["done"]["cancelling"]) == (True, False)


async def test_the_ending_of_a_watch_belongs_to_the_cell_it_ended_in_or_else_to_the_next_cell() -> None:
    # 结束的信送到哪一页，与结局归哪一格是同一条规矩（:ref:`kernel 对象只放此刻`）。
    async with kernel() as (runtime, instance, handle):
        await handle.submit("a")
        await runtime.submit(instance._accept, 1, WatchStarted("quick", "cell-1", False))
        await runtime.submit(instance._accept, 1, WatchStarted("late", "cell-1", False, remind=30))
        await runtime.submit(instance._accept, 1, WatchFinished("quick", "ok", None))
        await runtime.submit(instance._accept, 1, CellFinished("cell-1", "ok", None))
        await runtime.submit(instance._accept, 1, WatchFinished("late", "error", "boom"))
        watches = (await state(handle))["watches"]
        assert (watches["quick"]["belongs"], watches["late"]["belongs"]) == ("cell-1", None)
        await handle.submit("b")
        assert (await state(handle))["watches"]["late"]["belongs"] == "cell-2"


async def test_a_page_that_drew_an_ending_says_so_and_only_endings_are_marked() -> None:
    # 等它的那次调用已经把结局画在读的人眼前：信不再送第二次（:ref:`约定与安灯：活过了等待的监视`）。
    async with kernel() as (runtime, instance, handle):
        await handle.submit("a")
        await runtime.submit(instance._accept, 1, WatchStarted("done", "cell-1", False))
        await runtime.submit(instance._accept, 1, WatchStarted("busy", "cell-1", False))
        await runtime.submit(instance._accept, 1, WatchFinished("done", "ok", None))
        touched = (await state(handle))["touched"]
        await handle.delivered(["done", "busy", "never"])
        now = await state(handle)
        assert (now["watches"]["done"]["delivered"], now["watches"]["busy"]["delivered"]) == (True, False)
        # 读的人看了一页，不是对 kernel 做了什么。
        assert now["touched"] == touched


async def test_conclusions_and_events_of_an_earlier_launch_are_dropped() -> None:
    """重启以后旧一生迟到的结论与事件不改写新的一生；连按两次重启，第二次也认得出来。"""

    async with kernel() as (runtime, instance, handle):
        await handle.submit("x")
        await handle.restart()
        await runtime.submit(instance._ready, 1, 1111, HISTORY, ("3.13", "9.0"), None)
        await runtime.submit(instance._died, 1, "旧进程退出了")
        await runtime.submit(instance._accept, 1, CellOutput("cell-1", "old\n"))
        now = await state(handle)
        assert (now["status"], now["launch"], now["pid"], now["output"], now["error"]) == ("restarting", 2, 4242, [], None)

        await runtime.submit(instance._ready, 2, 2222, HISTORY, ("3.13", "9.0"), None)
        await handle.restart()
        await runtime.submit(instance._failed, 2, "旧的那次没能启动")
        now = await state(handle)
        assert (now["status"], now["launch"], now["error"]) == ("restarting", 3, None)
        await runtime.submit(instance._ready, 3, 3333, HISTORY, ("3.13", "9.0"), None)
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
        await runtime.submit(instance._ready, 1, 4444, HISTORY, ("3.13", "9.0"), None)
        assert (await state(handle))["status"] == "stopping"


async def test_recycling_loses_what_had_not_finished_at_once() -> None:
    async with kernel() as (runtime, instance, handle):
        await handle.submit("await forever()")
        await runtime.submit(instance._accept, 1, CellRunning("cell-1", 1))
        await runtime.submit(instance._accept, 1, WatchStarted("slow", None, False))
        await handle.recycle()
        now = await state(handle)
        assert (now["status"], now["cell"]["status"], now["watches"]["slow"]["status"]) == ("stopping", "lost", "lost")
        assert now["cell"]["finished"] is not None


async def test_a_process_that_exits_while_the_kernel_is_recycled_leaves_it_recycling() -> None:
    # 回收已经提交、监督还没撤下退出的监听时，进程恰好自己退出：它仍在回收，不退回 dead 让守卫重新放行。
    async with kernel() as (runtime, instance, handle):
        await handle.recycle()
        await runtime.submit(instance._died, 1, "进程退出了，退出码 0")
        now = await state(handle)
        assert (now["status"], now["pid"]) == ("stopping", None)
        assert "已经在回收" in await refused(handle.recycle)


async def test_a_kernel_that_could_not_start_says_why() -> None:
    async with kernel(ready=False) as (runtime, instance, handle):
        await runtime.submit(instance._failed, 1, "FileNotFoundError: /nowhere")
        now = await state(handle)
        assert (now["status"], now["error"]) == ("failed", "FileNotFoundError: /nowhere")
        assert "kernel 没能启动：restart 或 recycle" in await refused(handle.submit, "1")


# 环境的话的上界。" x" 在 o200k_base 里是一个 token。
HOOK = ('File "/env/vitals.py", line 245, in _say', 'File "/env/vitals.py", line 439, in _after_cell')


async def test_a_speaker_may_say_8192_tokens_in_a_cell_and_a_long_notice_is_kept_whole() -> None:
    async with kernel() as (runtime, instance, handle):
        await handle.submit("x")
        whole = " x" * (delivery.LIMIT - 1)
        await runtime.submit(instance._accept, 1, Notice(whole, spoke=HOOK))
        await runtime.submit(instance._accept, 1, Notice(" y", spoke=HOOK))
        assert (await state(handle))["notices"] == [whole, " y"]


async def test_crossing_the_budget_turns_that_speakers_words_into_a_report_in_place_of_its_first() -> None:
    async with kernel() as (runtime, instance, handle):
        await handle.submit("x")
        await runtime.submit(instance._accept, 1, Notice("别人先说", spoke=('File "/env/other.py", line 1, in other',)))
        await runtime.submit(instance._accept, 1, Notice(" a" * 8000, spoke=HOOK))
        await runtime.submit(instance._accept, 1, Notice("别人后说", spoke=('File "/env/other.py", line 1, in other',)))
        # 同一个钩子换一行说话仍是它：按文件与函数认。
        moved = (HOOK[0], 'File "/env/vitals.py", line 450, in _after_cell')
        await runtime.submit(instance._accept, 1, Notice(" b" * 300, spoke=moved))
        notices = (await state(handle))["notices"]
        assert notices[0] == "别人先说" and notices[2] == "别人后说" and len(notices) == 3, notices
        assert notices[1] == "\n".join(
            [
                "⚠ 环境的话越过上界：没有登记的说话者在这一格说了 8,300 token，上界 8,192（默认）；它在这一格说的话没有留下。",
                "说话的地方：",
                f"  {moved[0]}",
                f"  {moved[1]}",
            ]
        )
        # 之后再说的不留，报告里的数跟着长。
        await runtime.submit(instance._accept, 1, Notice(" c" * 10, spoke=HOOK))
        notices = (await state(handle))["notices"]
        assert len(notices) == 3 and "说了 8,310 token" in notices[1], notices

        # 交新的一格，账清零。
        await runtime.submit(instance._accept, 1, CellFinished("cell-1", "ok", None))
        await handle.submit("y")
        await runtime.submit(instance._accept, 1, Notice(" d", spoke=HOOK))
        assert (await state(handle))["notices"] == [" d"]


async def test_a_registered_speaker_is_known_by_name_with_its_own_budget_and_where_it_registered() -> None:
    registered = ('File "/work/train.py", line 12, in <module>',)
    async with kernel() as (runtime, instance, handle):
        await handle.submit("x")
        say = {"speaker": "训练进度", "budget": 20_000, "registered": registered}
        await runtime.submit(instance._accept, 1, Notice(" a" * 15_000, spoke=HOOK, **say))
        # 同一个地方说话、却没登记的，是另一个说话者，各算各的账。
        await runtime.submit(instance._accept, 1, Notice(" b" * 100, spoke=HOOK))
        assert len((await state(handle))["notices"]) == 2
        await runtime.submit(instance._accept, 1, Notice(" c" * 6_000, spoke=('File "/work/train.py", line 40, in step',), **say))
        notices = (await state(handle))["notices"]
        assert notices[1] == " b" * 100
        assert notices[0].splitlines() == [
            "⚠ 环境的话越过上界：「训练进度」在这一格说了 21,000 token，上界 20,000（登记时给的）；它在这一格说的话没有留下。",
            "说话的地方：",
            '  File "/work/train.py", line 40, in step',
            "登记的地方：",
            '  File "/work/train.py", line 12, in <module>',
        ]


async def test_a_speaker_nobody_can_place_is_reported_as_not_known() -> None:
    async with kernel() as (runtime, instance, handle):
        await handle.submit("x")
        await runtime.submit(instance._accept, 1, Notice(" a" * 9000))
        assert (await state(handle))["notices"][0].splitlines()[1] == "说话的地方：不知道"


# 输出不裁：一格、一个监视没结束，它打印的都是此刻，整段在状态里；声明了追加，
# 观察者每次只收新长出来的一截：第一截新起一段，之后接在那一段末尾。每截六万字，三截越过旧日的十万字上界。

PIECES = [f"{number}" * 60_000 + "\n" for number in range(3)]


def _appends(path: tuple[str, ...]) -> list[tuple[str, tuple[str, ...], str]]:
    return [("append", path if index == 0 else (*path, "0"), piece) for index, piece in enumerate(PIECES)]


async def test_a_long_cell_output_stays_whole_and_each_piece_is_one_append() -> None:
    async with kernel() as (runtime, instance, handle):
        await handle.submit("x")
        await runtime.submit(instance._accept, 1, CellRunning("cell-1", 1))
        async with handle.observe_frames() as frames:
            await anext(frames)
            for piece, expected in zip(PIECES, _appends(("output",)), strict=True):
                await runtime.submit(instance._accept, 1, CellOutput("cell-1", piece))
                frame = await anext(frames)
                assert isinstance(frame, StateUpdate)
                assert [(op.kind, op.path, op.value) for op in frame.operations] == [expected]
        assert (await state(handle))["output"] == ["".join(PIECES)]


async def test_a_long_watch_output_stays_whole_and_each_piece_is_one_append() -> None:
    async with kernel() as (runtime, instance, handle):
        await runtime.submit(instance._accept, 1, WatchStarted("train", None, False))
        async with handle.observe_frames() as frames:
            await anext(frames)
            for piece, expected in zip(PIECES, _appends(("watches", "train", "output")), strict=True):
                await runtime.submit(instance._accept, 1, WatchOutput("train", piece))
                frame = await anext(frames)
                assert isinstance(frame, StateUpdate)
                assert [(op.kind, op.path, op.value) for op in frame.operations] == [expected]
        assert (await state(handle))["watches"]["train"]["output"] == ["".join(PIECES)]


async def test_a_picture_is_its_own_segment_and_the_words_after_it_start_the_next() -> None:
    # 一串分段：字接在末段上，一张图新起一段，图后的字又新起一段（:ref:`存：一串分段`）。
    figure = Display(data={"image/png": "iVBOR", "text/plain": "<Figure size 640x480 with 1 Axes>"})
    async with kernel() as (runtime, instance, handle):
        await handle.submit("x")
        await runtime.submit(instance._accept, 1, CellRunning("cell-1", 1))
        async with handle.observe_frames() as frames:
            await anext(frames)
            operations = []
            for piece in ("epoch 1\n", figure, "done", "\n"):
                await runtime.submit(instance._accept, 1, CellOutput("cell-1", piece))
                frame = await anext(frames)
                assert isinstance(frame, StateUpdate)
                operations += [(op.kind, op.path) for op in frame.operations]
        assert operations == [("append", ("output",)), ("append", ("output",)), ("append", ("output",)), ("append", ("output", "2"))]
        assert (await state(handle))["output"] == ["epoch 1\n", figure, "done\n"]


async def test_movement_redials_the_silence_of_the_one_it_belongs_to_and_adds_no_output() -> None:
    # 静默看的就是 cell_part 与 watch_part（:ref:`等待属于观察者`）：等着的事动了，只有它所属的那一部分变。
    at = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)
    async with kernel() as (runtime, instance, handle):
        await handle.submit("wait()")
        await handle.look("wait()")
        await runtime.submit(instance._accept, 1, WatchStarted("w", "cell-1", False))

        async def parts() -> tuple[object, ...]:
            now = await state(handle)
            assert now["output"] == now["glance_output"] == now["watches"]["w"]["output"] == []
            return conditions.cell_part(now), conditions.glance_part(now), conditions.watch_part("w")(now)

        before = await parts()
        for which, event in enumerate((CellMoved("cell-1", at), CellMoved("look-1", at), WatchMoved("w", at))):
            await runtime.submit(instance._accept, 1, event)
            after = await parts()
            assert [old != new for old, new in zip(before, after, strict=True)] == [place == which for place in range(3)]
            before = after

        # 结束以后迟到的不记：没有人在等它了。
        await runtime.submit(instance._accept, 1, CellFinished("cell-1", "ok", None))
        await runtime.submit(instance._accept, 1, WatchFinished("w", "ok", None))
        before = await parts()
        for event in (CellMoved("cell-1"), WatchMoved("w"), CellMoved("cell-0"), WatchMoved("nobody")):
            await runtime.submit(instance._accept, 1, event)
        assert await parts() == before


async def test_a_look_takes_its_own_slot_while_the_foreground_cell_runs() -> None:
    async with kernel() as (runtime, instance, handle):
        assert await handle.submit("train()") == "cell-1"
        assert await handle.look("progress") == "look-1"
        now = await state(handle)
        assert now["status"] == "busy" and now["cell"]["ticket"] == "cell-1"
        assert now["glance"] == {
            "ticket": "look-1",
            "number": None,
            "source": "progress",
            "status": "queued",
            "error": None,
            "full_output": False,
            "started": None,
            "finished": None,
            "unread": None,
            "moved": None,
        }
        assert "正在看 look-1，等它看完再看" in await refused(handle.look, "x")

        await runtime.submit(instance._accept, 1, CellRunning("look-1", 1))
        await runtime.submit(instance._accept, 1, CellOutput("look-1", "'epoch 3/10'\n"))
        await runtime.submit(instance._accept, 1, CellOutput("cell-1", "loss 0.4\n"))
        await runtime.submit(instance._accept, 1, CellFinished("look-1", "ok", None))
        now = await state(handle)
        assert now["glance"]["status"] == "ok" and now["glance_output"] == ["'epoch 3/10'\n"]
        assert now["output"] == ["loss 0.4\n"]
        # 一眼看完不动 status：前台这一格还在执行。
        assert now["status"] == "busy" and now["cell"]["status"] == "queued"

        assert await handle.look("x") == "look-2"
        now = await state(handle)
        assert now["glance"]["ticket"] == "look-2" and now["glance_output"] == []
        # 被覆盖的那一眼迟到的话放下。
        await runtime.submit(instance._accept, 1, CellOutput("look-1", "late\n"))
        assert (await state(handle))["glance_output"] == []


async def test_a_look_is_refused_for_the_same_reasons_a_cell_is_when_the_process_cannot_take_code() -> None:
    async with kernel(ready=False) as (runtime, instance, handle):
        assert "kernel 还在启动" in await refused(handle.look, "1")
        await runtime.submit(instance._ready, 1, 4242, HISTORY, ("3.13", "9.0"), None)
        await runtime.submit(instance._died, 1, "进程自己退出了，退出码 3")
        assert "kernel 的进程已经退出：restart 或 recycle" in await refused(handle.look, "1")


async def test_a_cell_keeps_the_number_the_kernel_gave_it_and_a_look_has_none() -> None:
    """格子号取自源头（execute_input）；一眼带的号是下一格的，不记。"""

    async with kernel() as (runtime, instance, handle):
        await handle.submit("train()")
        await runtime.submit(instance._accept, 1, CellRunning("cell-1", 7))
        await handle.look("progress")
        await runtime.submit(instance._accept, 1, CellRunning("look-1", 8))
        now = await state(handle)
        assert (now["cell"]["number"], now["glance"]["number"]) == (7, None)


async def test_a_restart_loses_a_look_that_had_not_finished() -> None:
    async with kernel() as (runtime, instance, handle):
        await handle.look("time.sleep(60)")
        await runtime.submit(instance._accept, 1, CellRunning("look-1", 1))
        await handle.restart()
        assert (await state(handle))["glance"]["status"] == "lost"
        await runtime.submit(instance._ready, 2, 4343, HISTORY, ("3.13", "9.0"), None)
        now = await state(handle)
        assert now["glance"] is None and now["status"] == "idle"
        # 票号重启不归零。
        assert await handle.look("1") == "look-2"


@asynccontextmanager
async def kernel_in(status: str) -> AsyncIterator[tuple[Runtime, Kernel, ObjectHandle[Any]]]:
    """一个停在 status 的 kernel：没有监督，结论由测试经私有入口提交。"""

    async with kernel(ready=status not in ("starting", "failed")) as (runtime, instance, handle):
        match status:
            case "restarting":
                await handle.restart()
            case "stopping":
                await handle.recycle()
            case "dead":
                await runtime.submit(instance._died, 1, "进程退出了，退出码 3")
            case "failed":
                await runtime.submit(instance._failed, 1, "FileNotFoundError: /nowhere")
        assert (await state(handle))["status"] == status
        yield runtime, instance, handle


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
    async with kernel_in(status) as (_runtime, _instance, handle):
        before = (await state(handle))["touched"]
        if command in PRESSABLE[status]:
            await getattr(handle, command)(*arguments)
        else:
            assert REFUSALS[command][status] in await refused(getattr(handle, command), *arguments)
            assert (await state(handle))["touched"] == before


async def test_a_restart_whose_process_cannot_start_fails_and_can_be_restarted_again() -> None:
    async with kernel() as (runtime, instance, handle):
        await handle.restart()
        await runtime.submit(instance._failed, 2, "RuntimeError: systemd-run 开不了 scope")
        now = await state(handle)
        assert (now["status"], now["launch"], now["error"]) == ("failed", 2, "RuntimeError: systemd-run 开不了 scope")
        await handle.restart()
        now = await state(handle)
        assert (now["status"], now["launch"]) == ("restarting", 3)


def _no_such_pid() -> int:
    return int(Path("/proc/sys/kernel/pid_max").read_text()) + 1


async def test_an_interrupt_after_the_process_is_gone_does_nothing() -> None:
    # 进程恰好已经退出、退出的结论还没交回：信号没有人收，命令照常写下最后操作，不报错。进程号取比 pid_max 还大的，
    # 一定不存在；不用“起一个进程再等它退出”：那个号可能马上被别的进程复用，SIGINT 就落到它身上。
    async with kernel(pid=_no_such_pid()) as (runtime, instance, handle):
        await handle.submit("while True: pass")
        await runtime.submit(instance._accept, 1, CellRunning("cell-1", 1))
        before = (await state(handle))["touched"]
        await handle.interrupt()
        now = await state(handle)
        assert (now["status"], now["touched"] > before) == ("busy", True)
