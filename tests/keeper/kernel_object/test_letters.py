"""寄给一台 kernel 的信，与没人读过就过去的一格：下一格那一页替它们说。

信署寄信的连接的名字，落在下一页；一格跑完以后没有人等过它，下一格的那一页说出是哪一格、带上它没人听见的话。

证明的规格：:ref:`命令 <kernel 对象::命令>`、:ref:`状态 <kernel 对象::状态>`。
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from types import SimpleNamespace
from typing import Any, Literal

import pytest
from hypermorph import ObjectHandle, PythonClient
from puppets import Puppet, puppet_kernel, refused, state
from states import said

from loommux.contract import delivery
from loommux.contract.events import CellFinished, CellRunning, Notice
from loommux.contract.refusals import LetterTooLongError
from loommux.keeper.kernel_object import kernel as kernel_module


def _works(identity: str) -> str | None:
    return {"8": "改 store.py"}.get(identity)


@asynccontextmanager
async def mailed() -> AsyncIterator[tuple[Puppet, ObjectHandle[Any], ObjectHandle[Any]]]:
    """1 号 kernel，与两个寄信的人手里它的句柄：8 号 kernel 的，和命令行前的小亮的。"""

    async with (
        puppet_kernel(describe=_works) as puppet,
        PythonClient.local(puppet.runtime, caller="8") as eight,
        PythonClient.local(puppet.runtime, caller="小亮") as person,
    ):
        yield puppet, await eight.get("1"), await person.get("1")


async def test_a_letter_lands_on_the_next_page_signed_by_the_connection() -> None:
    # 信走信箱：闲着时等下一格，跑着时落在这一格；署名取自连接，kernel 的带上它此刻的描述（:ref:`寄信：写给另一台 kernel 前面的人`）。
    async with mailed() as (puppet, eight, person):
        before = (await state(eight))["touched"]
        await eight.post("改完了\n重启一下再用")
        waiting = await state(eight)
        assert said(waiting["mailbox"]) == ["✉ 来自 kernel 8（改 store.py）：改完了\n重启一下再用"] and waiting["notices"] == []
        assert waiting["touched"] == before, "寄信不算操作过收信的那一台"

        ticket = str(await eight.submit("1"))
        await puppet.hears(CellRunning(ticket, 1))
        await person.post("先停一下")
        now = await state(eight)
        assert said(now["notices"]) == [*said(waiting["mailbox"]), "✉ 来自 小亮：先停一下"] and now["mailbox"] == []


async def test_a_letter_that_does_not_fit_is_refused_and_the_earlier_ones_stay() -> None:
    # 越线换成报告是对环境里的工具说的；信的另一头有人，当场告诉他没寄出。别人的信各记各的。
    async with mailed() as (_, eight, person):
        await eight.post("第一封")
        with pytest.raises(LetterTooLongError, match="没有寄出"):
            await eight.post(" x" * delivery.LIMIT)
        await person.post("别人的照收")
        assert said((await state(eight))["mailbox"]) == ["✉ 来自 kernel 8（改 store.py）：第一封", "✉ 来自 小亮：别人的照收"]
        with pytest.raises(ValueError):
            await eight.post("  \n ")


async def test_a_letter_waits_for_the_next_life_but_not_for_a_kernel_being_recycled() -> None:
    async with mailed() as (puppet, eight, _person):
        await puppet.died("进程退出了")
        await eight.post("起来以后看")
        await eight.restart()
        await puppet.ready(2, 4343)
        await eight.submit("1")
        assert said((await state(eight))["notices"]) == ["✉ 来自 kernel 8（改 store.py）：起来以后看"]
        await eight.recycle()
        assert "kernel 正在回收" in await refused(eight.post, "来不及了")


async def _ran(puppet: Puppet, number: int, status: Literal["ok", "error"] = "ok") -> None:
    """这一生第 ``number`` 格跑完。"""

    await puppet.hears(CellFinished(f"cell-{number}", status, None))


async def test_the_next_cell_says_which_one_was_never_read_and_brings_what_nobody_heard() -> None:
    # loommux#040：闹钟先响，读的人走开以后信才到；他没有回来看就交了下一格（:ref:`没看过就过去了的一格`）。
    async with mailed() as (puppet, eight, person):
        await eight.submit("long")
        await puppet.hears(CellRunning("cell-1", 1))
        await person.post("走之前读到了")
        before = (await state(eight))["touched"]
        await eight.left("cell-1", (await state(eight))["notices"][-1]["number"])
        assert (await state(eight))["touched"] == before, "走了不算操作过它"
        await person.post("走之后才到")
        await _ran(puppet, 1)
        await eight.post("两格之间到的")

        # 下一格也没有人看：一格接一格带下去，各自写着是哪一格。
        await eight.submit("long too")
        first = "↩ In [1] 跑完了，你还没看过：输出在 Out[1]。它那一页上还有这些话："
        missed = ["✉ 来自 小亮：走之后才到", "✉ 来自 kernel 8（改 store.py）：两格之间到的"]
        assert said((await state(eight))["notices"]) == [first, *missed]
        await puppet.hears(CellRunning("cell-2", 2))
        await eight.left("cell-2", 0)
        await _ran(puppet, 2, "error")
        await eight.submit("read")
        second = "↩ In [2] 出错了，你还没看过：输出在 Out[2]。它那一页上还有这些话："
        assert said((await state(eight))["notices"]) == [second, first, *missed]
        # 带来的照旧算在寄信的人名下，账与话仍一一对得上。
        with pytest.raises(LetterTooLongError):
            await person.post(" x" * (delivery.LIMIT - 5))
        await person.post("还装得下")
        assert said((await state(eight))["notices"])[-1] == "✉ 来自 小亮：还装得下"


async def test_a_speaker_folded_into_a_report_after_the_reader_left_hides_nobody_elses_words() -> None:
    # 说得太多的那一位，先前的几句拿掉、换成一条报告（:ref:`环境的话的上界`）：别人没读到的还是没读到，读到过的也不再说一遍。报告是一句新的话。
    def chatter(text: str) -> Notice:
        return Notice(text, "进度", budget=5)

    async with mailed() as (puppet, eight, person):
        await eight.submit("long")
        await puppet.hears(CellRunning("cell-1", 1), chatter("1"), chatter("2"))
        await person.post("走之前读到了")
        await eight.left("cell-1", 3)
        await person.post("走之后才到")
        await puppet.hears(chatter("多得装不下的一句" * 5))
        await _ran(puppet, 1)
        await eight.submit("read")
        opening, report, *letters = said((await state(eight))["notices"])
        assert opening.endswith("它那一页上还有这些话：") and report.startswith("⚠ 环境的话越过上界：「进度」")
        assert letters == ["✉ 来自 小亮：走之后才到"]


async def test_a_cell_read_to_its_end_or_never_waited_for_is_not_brought_up() -> None:
    async with mailed() as (puppet, eight, _person):
        # 没有人在等的一格（页面上交的）不欠。
        await eight.submit("a")
        await puppet.hears(CellRunning("cell-1", 1))
        await _ran(puppet, 1)
        await eight.submit("b")
        assert said((await state(eight))["notices"]) == []
        # 走了又回来看到跑完的样子。
        await puppet.hears(CellRunning("cell-2", 2))
        await eight.left("cell-2", 0)
        await _ran(puppet, 2)
        assert (await state(eight))["cell"]["owed"]
        await eight.delivered([], cell="cell-2")
        assert not (await state(eight))["cell"]["owed"]
        await eight.submit("c")
        assert said((await state(eight))["notices"]) == []
        # 说得晚了，那一格已经过去：不记到后来的这一格上。
        await eight.left("cell-2", 0)
        assert not (await state(eight))["cell"]["owed"]


async def test_a_word_that_calls_follows_until_somebody_heard_it_and_a_plain_one_goes_with_its_cell() -> None:
    # 没有人在等的一格不欠一页（页面上交的）：叫醒人的话没人读过，跟到下一格；平安报随它过去（:ref:`有话到了：第三个先回来的条件`）。
    async with mailed() as (puppet, eight, person):
        await eight.submit("a")
        await puppet.hears(CellRunning("cell-1", 1), Notice("· 体征｜平静", wakes=False))
        await person.post("先别提交")
        await _ran(puppet, 1)
        for number in (2, 3):
            await eight.submit("next")
            carried = (await state(eight))["notices"]
            assert (said(carried), carried[0]["wakes"]) == (["✉ 来自 小亮：先别提交"], True)
            await _ran(puppet, number)
        await eight.delivered([], heard=carried[0]["number"])
        await eight.submit("read")
        assert said((await state(eight))["notices"]) == []


async def test_what_was_heard_only_grows_and_never_past_what_was_said() -> None:
    # 两位读者一先一后地报：晚到的小号不把读过的变回没读过。报得比说过的还大，后来的话也不会一出口就算读过。
    async with mailed() as (puppet, eight, person):
        for text in ("一", "二", "三"):
            await person.post(text)
        numbers = [word["number"] for word in (await state(eight))["mailbox"]]
        assert numbers == sorted(set(numbers))
        await eight.delivered([], heard=numbers[1])
        await eight.delivered([], heard=numbers[0])
        assert (await state(eight))["heard"] == numbers[1]
        await eight.submit("long")
        await puppet.hears(CellRunning("cell-1", 1))
        await eight.left("cell-1", 10_000)
        await person.post("四")
        now = await state(eight)
        assert now["heard"] == numbers[2] < now["notices"][-1]["number"]


async def test_numbers_go_on_counting_across_a_restart() -> None:
    async with mailed() as (puppet, eight, person):
        await person.post("上一生的")
        before = (await state(eight))["mailbox"][0]["number"]
        await eight.delivered([], heard=before)
        await eight.restart()
        await puppet.ready(2)
        await person.post("这一生的")
        now = await state(eight)
        assert now["mailbox"][-1]["number"] > now["heard"] == before


async def test_the_words_about_an_unread_cell_do_not_call() -> None:
    # 先走的是读的人自己：不为这一句把他从下一格叫回来。
    async with mailed() as (puppet, eight, _person):
        await eight.submit("long")
        await puppet.hears(CellRunning("cell-1", 1))
        await eight.left("cell-1", 0)
        await _ran(puppet, 1)
        await eight.submit("next")
        assert [word["wakes"] for word in (await state(eight))["notices"]] == [False]


async def test_an_interrupted_cell_is_brought_up_only_for_what_nobody_heard(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(kernel_module, "native", SimpleNamespace(interrupt=lambda _pid: None))
    async with mailed() as (puppet, eight, person):
        for number, letter in ((1, None), (2, "别跑了，用我这份")):
            await eight.submit("stuck")
            await puppet.hears(CellRunning(f"cell-{number}", number))
            await eight.left(f"cell-{number}", 0)
            if letter is not None:
                await person.post(letter)
            await eight.interrupt()
            await _ran(puppet, number, "error")
        await eight.submit("next")
        assert said((await state(eight))["notices"]) == [
            "↩ In [2] 被中断了，你还没看过：输出在 Out[2]。它那一页上还有这些话：",
            "✉ 来自 小亮：别跑了，用我这份",
        ]


async def test_a_cell_the_kernel_aborted_unread_is_brought_up_by_its_ticket() -> None:
    # 没有执行就没有格子号，也没有输出可回看：说票号，不指到 Out（:ref:`没看过就过去了的一格`）。
    async with mailed() as (puppet, eight, _person):
        await eight.submit("queued")
        await eight.left("cell-1", 0)
        await puppet.hears(CellFinished("cell-1", "aborted", None))
        await eight.submit("next")
        assert said((await state(eight))["notices"]) == ["↩ cell-1 没有执行，kernel 中止了它，那一页你没有看到"]


async def test_what_nobody_heard_before_a_restart_waits_for_the_next_life() -> None:
    async with mailed() as (puppet, eight, person):
        for launch, letter in ((1, None), (2, "先别提交")):
            await eight.submit("long")
            ticket = f"cell-{launch}"
            await puppet.hears(CellRunning(ticket, 1), launch=launch)
            await eight.left(ticket, 0)
            if letter is not None:
                await person.post(letter)
            await eight.restart()
            await puppet.ready(launch + 1)
        assert said((await state(eight))["mailbox"]) == [
            "↩ In [1] 没跑完就随上一生丢了，那一页你没有看到。它那一页上还有这些话：",
            "✉ 来自 小亮：先别提交",
        ]
