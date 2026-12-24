"""有话到了就先回来：等着的那台 kernel 上来了没读过的、叫人的话，等待就醒。

话在那一页上，画过的不再画，也不再叫（:ref:`有话到了：第三个先回来的条件`）。
守护者记着读到第几句，观察者照它判断叫没叫、画哪几句，画完再报回去：三步在两边，靠同一份状态的形状对上。

证明的规格：:ref:`loommux 规格::观察者的等`、:ref:`醒来那一页 <loommux 规格::醒来那一页>`。
"""

from collections.abc import Awaitable, Callable
from typing import Any

import anyio
import hypermorph
import pytest
from becoming import becomes, waits_then
from hypermorph import ObjectHandle, PythonClient, Runtime
from puppets import Puppet, place, puppet_kernel, state
from states import said

from loommux.contract.events import CellFinished, CellRunning, Notice, WatchFinished, WatchStarted
from loommux.observer import waiting
from loommux.observer.page import Wakeup

LETTER = Notice("✉ 来自 kernel 8（改 store.py）：编译别等了，接口又改了")
PLAIN = Notice("· 体征｜平静", wakes=False)

type Wait = Callable[[ObjectHandle[Any]], Awaitable[Wakeup]]


@pytest.fixture(autouse=True)
def _settle_quickly(monkeypatch: pytest.MonkeyPatch) -> None:
    # 来话以后再给的那一秒：这里等的事都不会在里面做完，不真的等一秒。要它做完的那几条自己放长。
    monkeypatch.setattr(waiting, "_SETTLE_SECONDS", 0.02)


async def _running(puppet: Puppet) -> None:
    """第 1 格在跑，登记了监视 build。"""

    await puppet.handle.submit("build()")
    await puppet.hears(CellRunning("cell-1", 1), WatchStarted("build", "cell-1", False))


async def _handed_over(puppet: Puppet) -> None:
    """第 1 格跑完了，它登记的 build 还在跑：主壳空着。"""

    await _running(puppet)
    await puppet.hears(CellFinished("cell-1", "ok", None))


@pytest.mark.parametrize(
    ("before", "wait"),
    [
        (_running, lambda handle: waiting.wait(handle, done_within=60, longest_quiet=60)),
        (_handed_over, lambda handle: waiting.wait(handle, done_within=60, longest_quiet=60)),
        (_handed_over, lambda handle: waiting.wait(handle, watches=["build"], done_within=60, longest_quiet=60)),
        (_running, lambda handle: waiting.wait(handle, lambda _state: False, done_within=60, longest_quiet=60)),
    ],
    ids=["the-cell-on-the-main-shell", "what-the-last-page-left-running", "a-named-watch", "a-condition"],
)
async def test_a_word_that_calls_ends_the_wait_with_the_word_on_the_page(before: Callable[[Puppet], Awaitable[None]], wait: Wait) -> None:
    async with puppet_kernel() as puppet:
        await before(puppet)
        woke = await waits_then(lambda: wait(puppet.handle), lambda: puppet.hears(LETTER))
        # 原因说得出是它，不冒充等到了；等的事照跑。
        assert woke.reason == "called" and woke.state["watches"]["build"]["status"] == "running"
        page = repr(woke).splitlines()
        assert page[-3:] == ["<notice>", LETTER.text, "</notice>"] and "有话到了" in repr(woke), page

        # 读过了：接着等，不再被同一句叫回来，等得到结果，那一页上也不再画它。
        async def finish() -> None:
            await puppet.hears(WatchFinished("build", "ok", None), CellFinished("cell-1", "ok", None))

        done = lambda now: now["watches"]["build"]["status"] == "ok" and now["status"] == "idle"  # noqa: E731
        again = await waits_then(lambda: waiting.wait(puppet.handle, done, done_within=60, longest_quiet=60), finish)
        assert again.reason == "reached" and LETTER.text not in repr(again), again


async def test_a_word_that_calls_ends_the_wait_of_the_cell_just_submitted() -> None:
    async with puppet_kernel() as puppet:
        woke = await waits_then(
            lambda: waiting.cell(puppet.handle, "build()", done_within=60, longest_quiet=60),
            lambda: puppet.hears(CellRunning("cell-1", 1), LETTER),
        )
        assert woke.reason == "called"
        assert repr(woke).splitlines() == ["Out[1] · 还在跑 · 有话到了 · 接着等用 wait", "<notice>", LETTER.text, "</notice>"]
        # 人先走了，欠着一页：之后没有回来看，下一格替它说。
        assert (await state(puppet.handle))["cell"]["owed"]


async def test_a_plain_word_waits_for_the_next_page_and_does_not_count_as_movement() -> None:
    # 不叫醒人的话一直在说：不结束等待，也不重拨静默的闹钟。
    async with puppet_kernel() as puppet, anyio.create_task_group() as tasks:
        await puppet.handle.submit("build()")
        # 等以前先说一句：第一次数 token 要加载分词表，同步的，机器忙时比下面 0.2 秒的闹钟还久，闹钟会抢在第一句落下以前响。
        await puppet.hears(CellRunning("cell-1", 1), PLAIN)

        async def chat() -> None:
            while True:
                await puppet.hears(PLAIN)
                await anyio.sleep(0.02)

        tasks.start_soon(chat)
        with anyio.fail_after(5):
            woke = await waiting.wait(puppet.handle, done_within=60, longest_quiet=0.2)
        tasks.cancel_scope.cancel()
        assert woke.reason == "quiet" and PLAIN.text in woke.notices


async def test_what_finishes_right_after_the_word_comes_with_it_on_one_page(monkeypatch: pytest.MonkeyPatch) -> None:
    # 闲着时来了一封信，随手交一格快的：一到就醒，拿回来的是“排队，还没开始执行”，还得再等一次。
    monkeypatch.setattr(waiting, "_SETTLE_SECONDS", 60)
    async with puppet_kernel() as puppet:
        await puppet.hears(LETTER)

        async def run() -> None:
            await puppet.hears(CellRunning("cell-1", 1), Notice("又来一句"), CellFinished("cell-1", "ok", None))

        woke = await waits_then(lambda: waiting.cell(puppet.handle, "1 + 1", done_within=60, longest_quiet=60), run)
        assert woke.reason == "reached" and woke.notices == [LETTER.text, "又来一句"]


async def test_the_second_after_a_word_never_outlasts_what_was_expected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(waiting, "_SETTLE_SECONDS", 60)
    async with puppet_kernel() as puppet:
        await puppet.hears(LETTER)
        with anyio.fail_after(5):
            woke = await waiting.cell(puppet.handle, "build()", done_within=0.2, longest_quiet=60)
        assert woke.reason == "called"


async def test_a_kernel_recycled_right_after_a_word_ends_the_wait(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(waiting, "_SETTLE_SECONDS", 60)
    async with puppet_kernel() as puppet:
        await _running(puppet)

        async def recycled() -> None:
            await puppet.hears(LETTER)
            await puppet.handle.recycle()

        # 回收把没跑完的记为丢了：等的那一格有了着落。
        woke = await waits_then(lambda: waiting.wait(puppet.handle, done_within=60, longest_quiet=60), recycled)
        assert woke.reason == "reached" and woke.state["cell"]["status"] == "lost"


@pytest.mark.parametrize("finishes", [False, True], ids=["still-running", "done-within-the-second"])
async def test_everyone_waiting_on_the_kernel_finds_the_word_on_their_own_page(monkeypatch: pytest.MonkeyPatch, finishes: bool) -> None:
    # 先回来的一位报了读到几号，后一位的那一秒还没过完：照后来的样子画，他那一页写着“有话到了”，却没有话（loommux#067）。
    monkeypatch.setattr(waiting, "_SETTLE_SECONDS", 60 if finishes else 0.3)
    first: list[Wakeup] = []
    async with puppet_kernel() as puppet:
        await _running(puppet)

        async def watching() -> None:
            first.append(await waiting.wait(puppet.handle, watches=["build"], done_within=60, longest_quiet=60))

        async def second() -> Wakeup:
            async with anyio.create_task_group() as tasks:
                tasks.start_soon(watching)
                return await waiting.wait(puppet.handle, done_within=60, longest_quiet=60)

        async def happens() -> None:
            # 先回来的那一位等的监视，在那一秒里做完了；他读过以后，后一位等的格子才做完，或者没有做完。
            await puppet.hears(LETTER, WatchFinished("build", "ok", None))
            await becomes(puppet.handle, lambda now: now["heard"] > 0)
            if finishes:
                await puppet.hears(CellFinished("cell-1", "ok", None))

        later = await waits_then(second, happens)
        assert [(woke.reason, woke.notices) for woke in (*first, later)] == [
            ("reached", [LETTER.text]),
            ("reached" if finishes else "called", [LETTER.text]),
        ]


async def test_a_kernel_gone_between_the_word_and_the_second_after_it_still_hands_over_the_word(monkeypatch: pytest.MonkeyPatch) -> None:
    async with Runtime() as runtime, runtime.object_group() as objects, PythonClient.local(runtime) as client:
        puppet = await place(runtime, objects, client, "1")
        await puppet.ready()
        await _running(puppet)
        await puppet.hears(LETTER)
        observe, seen = hypermorph.wait, 0

        async def gone_before_the_second(*args: Any, **kwargs: Any) -> Any:
            nonlocal seen
            seen += 1
            if seen == 2:
                await objects.close("1")
            return await observe(*args, **kwargs)

        monkeypatch.setattr(hypermorph, "wait", gone_before_the_second)
        woke = await waiting.wait(puppet.handle, done_within=60, longest_quiet=60)
        assert (seen, woke.reason, woke.notices) == (2, "ended", [LETTER.text])


async def test_a_word_does_not_call_until_the_kernel_is_up_again() -> None:
    # 重启时先回来，格子也交不进去，页上还看不出它没起来（loommux#067）。话在等到它的那一页上。
    async with puppet_kernel() as puppet:
        await puppet.hears(LETTER)
        await puppet.handle.restart()
        woke = await waits_then(lambda: waiting.wait(puppet.handle, done_within=60, longest_quiet=60), lambda: puppet.ready(2))
        assert (woke.reason, woke.state["status"], woke.notices) == ("reached", "idle", [LETTER.text])


async def test_a_look_neither_wakes_for_a_word_nor_takes_it() -> None:
    # 看的常是别人的 kernel：读走的会是写给别人的信。
    async with puppet_kernel() as puppet:
        await _running(puppet)
        await puppet.hears(LETTER)
        looked = await waiting.look(puppet.handle, "progress", done_within=0.2, longest_quiet=60)
        assert looked.reason == "overdue" and looked.notices == [] and LETTER.text not in repr(looked)
        assert (await state(puppet.handle))["heard"] == 0
        with anyio.fail_after(5):
            assert (await waiting.wait(puppet.handle, done_within=60, longest_quiet=60)).reason == "called"


async def test_a_word_nobody_read_still_calls_after_a_restart() -> None:
    async with puppet_kernel() as puppet:
        await _running(puppet)
        await puppet.hears(LETTER)
        await puppet.handle.restart()
        await puppet.ready(2)
        assert said((await state(puppet.handle))["mailbox"]) == [LETTER.text]
        with anyio.fail_after(5):
            woke = await waiting.cell(puppet.handle, "again()", done_within=60, longest_quiet=60)
        assert woke.reason == "called" and woke.notices == [LETTER.text]


async def test_a_word_said_while_a_later_cell_holds_the_slot_is_still_shown() -> None:
    # 自己那一格早已结束，还在等它登记的监视；槽位已经是后来的格子的，话归在那一格名下。那一页画的是取回的这一格，叫醒他的那一句也要在上面。
    async with puppet_kernel() as puppet:

        async def overtaken() -> None:
            await puppet.hears(CellRunning("cell-1", 1), WatchStarted("build", "cell-1", False), CellFinished("cell-1", "ok", None))
            await puppet.handle.submit("somebody else's")
            await puppet.hears(CellRunning("cell-2", 2), LETTER)

        woke = await waits_then(lambda: waiting.cell(puppet.handle, "build()", done_within=60, longest_quiet=60), overtaken)
        assert (woke.reason, woke.overtaken_by, woke.notices) == ("called", "cell-2", [LETTER.text])
