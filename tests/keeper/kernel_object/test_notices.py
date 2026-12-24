"""环境的话在 kernel 对象上怎样收：没有格子在跑时进信箱，每个说话的人在一格里有上界（:ref:`环境的话的上界`）。

经 kernel 对象看得见的在前；末尾几条直接问 :class:`~loommux.keeper.kernel_object.notices.Correspondence`，说的是账怎样记，从状态上不容易看出来。
话从哪里来、怎样认出说话的人，在 ``tests/in_kernel/test_notices.py``；没看过就过去了的一格在 ``test_letters.py``。

证明的规格：:ref:`状态 <kernel 对象::状态>`、:ref:`环境的话的上界`。
"""

from dataclasses import replace
from functools import partial
from typing import Any, cast

import pytest
from puppets import puppet_kernel, state
from states import said

from loommux.contract import delivery
from loommux.contract.events import CellFinished, CellRunning, Notice
from loommux.keeper.kernel_object.notices import Correspondence, Crossing
from loommux.keeper.kernel_object.state import Cell


def plain(text: str) -> Notice:
    """不叫醒人的一句：平安报那样的，没人读过也随它那一格过去。"""

    return Notice(text, wakes=False)


async def test_words_said_while_no_cell_runs_wait_in_the_mailbox_for_the_next_cell() -> None:
    # 话归说出时正在跑的那一格；没有格子在跑时说的放进信箱，交下一格时整批归那一格，再交进来一格才擦掉（loommux#021）。
    async with puppet_kernel() as puppet:
        handle = puppet.handle
        await handle.submit("a")
        await puppet.hears(plain("a 跑着时说的"), CellFinished("cell-1", "ok", None), plain("两格之间说的"))
        # 信不在上一格的板上：回头读那一页的人看到的是它跑着时的样子。
        now = await state(handle)
        assert (said(now["notices"]), said(now["mailbox"])) == (["a 跑着时说的"], ["两格之间说的"])
        await handle.submit("b")
        now = await state(handle)
        assert (said(now["notices"]), said(now["mailbox"])) == (["两格之间说的"], [])
        await puppet.hears(plain("b 跑着时说的"))
        assert said((await state(handle))["notices"]) == ["两格之间说的", "b 跑着时说的"]
        await puppet.hears(CellFinished("cell-2", "ok", None))
        await handle.submit("c")
        now = await state(handle)
        assert (said(now["notices"]), said(now["mailbox"])) == ([], [])


async def test_words_from_the_mailbox_count_against_the_next_cells_budget_not_the_last_ones() -> None:
    async with puppet_kernel() as puppet:
        handle = puppet.handle
        await handle.submit("a")
        await puppet.hears(Notice(" z" * 8000, spoke=HOOK, wakes=False), CellFinished("cell-1", "ok", None))
        # 信箱另起一本账：上一格说过的不算进来。
        await puppet.hears(Notice(" a" * 8000, spoke=HOOK))
        now = await state(handle)
        assert (said(now["notices"]), said(now["mailbox"])) == ([" z" * 8000], [" a" * 8000])
        await handle.submit("b")
        # 送过来的算进这一格。
        await puppet.hears(Notice(" b" * 300, spoke=HOOK))
        (report,) = said((await state(handle))["notices"])
        assert report.startswith("⚠ 环境的话越过上界：没有登记的说话者在这一格说了 8,300 token"), report


async def test_the_mailbox_outlives_a_restart_and_goes_to_the_new_lifes_first_cell() -> None:
    async with puppet_kernel() as puppet:
        handle = puppet.handle
        await handle.submit("a")
        await puppet.hears(plain("a 跑着时说的"), CellFinished("cell-1", "ok", None), plain("重启之前、两格之间说的"))
        await handle.restart()
        await puppet.ready(2, 4343)
        now = await state(handle)
        assert (said(now["notices"]), said(now["mailbox"])) == ([], ["重启之前、两格之间说的"])
        await puppet.hears(plain("新一生就绪以后、第一格之前说的"), launch=2)
        await handle.submit("b")
        now = await state(handle)
        assert (said(now["notices"]), said(now["mailbox"])) == (["重启之前、两格之间说的", "新一生就绪以后、第一格之前说的"], [])

        # 格子跑着时按下重启：那一格说的随它丢了。
        await puppet.hears(plain("b 跑着时说的"), launch=2)
        await handle.restart()
        await puppet.ready(3, 4444)
        now = await state(handle)
        assert (said(now["notices"]), said(now["mailbox"])) == ([], [])


# 环境的话的上界。" x" 在 o200k_base 里是一个 token。
HOOK = ('File "/env/vitals.py", line 245, in _say', 'File "/env/vitals.py", line 439, in _after_cell')


async def test_a_speaker_may_say_8192_tokens_in_a_cell_and_a_long_notice_is_kept_whole() -> None:
    async with puppet_kernel() as puppet:
        handle = puppet.handle
        await handle.submit("x")
        whole = " x" * (delivery.LIMIT - 1)
        await puppet.hears(Notice(whole, spoke=HOOK), Notice(" y", spoke=HOOK))
        assert said((await state(handle))["notices"]) == [whole, " y"]


async def test_crossing_the_budget_turns_that_speakers_words_into_a_report_in_place_of_its_first() -> None:
    async with puppet_kernel() as puppet:
        handle = puppet.handle
        await handle.submit("x")
        await puppet.hears(
            Notice("别人先说", spoke=('File "/env/other.py", line 1, in other',)),
            Notice(" a" * 8000, spoke=HOOK),
            Notice("别人后说", spoke=('File "/env/other.py", line 1, in other',)),
        )
        # 同一个钩子换一行说话仍是它：按文件与函数认。
        moved = (HOOK[0], 'File "/env/vitals.py", line 450, in _after_cell')
        await puppet.hears(Notice(" b" * 300, spoke=moved))
        notices = said((await state(handle))["notices"])
        assert notices[0] == "别人先说" and notices[2] == "别人后说" and len(notices) == 3, notices
        assert notices[1] == "\n".join(
            [
                "⚠ 环境的话越过上界：没有登记的说话者在这一格说了 8,300 token 叫醒人的话，上界 8,192（默认）；这些话没有留下。",
                "说话的地方：",
                f"  {moved[0]}",
                f"  {moved[1]}",
            ]
        )
        # 之后再说的不留，报告里的数跟着长。
        await puppet.hears(Notice(" c" * 10, spoke=HOOK))
        notices = said((await state(handle))["notices"])
        assert len(notices) == 3 and "说了 8,310 token" in notices[1], notices

        # 交新的一格，账清零；报告没人读过，它替的话里有叫醒人的，跟到这一格来，也算在它名下。读过了就不跟。
        await handle.delivered([], heard=(await state(handle))["notices"][1]["number"])
        await puppet.hears(CellFinished("cell-1", "ok", None))
        await handle.submit("y")
        await puppet.hears(Notice(" d", spoke=HOOK))
        assert said((await state(handle))["notices"]) == [" d"]


async def test_a_report_is_a_new_word_that_calls_for_the_ones_it_replaced_once() -> None:
    # 报告替拿掉的话叫醒人；读过它以后，这个说话者再怎么说，数跟着长，不再叫第二次。
    say = {"spoke": HOOK, "budget": 5}
    async with puppet_kernel() as puppet:
        handle = puppet.handle
        await handle.submit("x")
        await puppet.hears(CellRunning("cell-1", 1), Notice(" a", **say))
        read = (await state(handle))["notices"][-1]["number"]
        await handle.delivered([], heard=read)
        await puppet.hears(Notice(" b" * 9, **say))
        (report,) = (await state(handle))["notices"]
        assert report["number"] > read and report["wakes"]
        await handle.delivered([], heard=report["number"])
        await puppet.hears(Notice(" c" * 9, **say))
        now = await state(handle)
        assert [(word["number"], "说了 19 token" in word["text"]) for word in now["notices"]] == [(report["number"], True)]
        assert now["heard"] == report["number"]


@pytest.mark.parametrize(
    ("say", "who"),
    [({"speaker": "训练进度"}, "「训练进度」"), ({"spoke": HOOK}, "没有登记的说话者"), ({}, "没有登记的说话者")],
    ids=["registered", "known-by-its-place", "unplaced"],
)
async def test_a_word_that_calls_is_kept_though_the_same_speakers_plain_words_ran_over(say: dict[str, Any], who: str) -> None:
    # 平时一行行报进度的，说超了；“loss 变成 NaN 了”那一句照样留着、照样叫。合在一本账上，它只是报告里多出来的几个 token（loommux#067）。
    say = say | {"budget": 5}
    async with puppet_kernel() as puppet:
        await puppet.handle.submit("train()")
        await puppet.hears(CellRunning("cell-1", 1), Notice(" a" * 9, wakes=False, **say), Notice(" b", wakes=False, **say))
        await puppet.hears(Notice("NaN", **say))
        report, word = (await state(puppet.handle))["notices"]
        assert report["text"].startswith(f"⚠ 环境的话越过上界：{who}在这一格说了 10 token 不叫醒人的话，上界 5") and not report["wakes"]
        assert (word["text"], word["wakes"]) == ("NaN", True) and word["number"] > report["number"]


async def test_a_registered_speaker_is_known_by_name_with_its_own_budget_and_where_it_registered() -> None:
    registered = ('File "/work/train.py", line 12, in <module>',)
    async with puppet_kernel() as puppet:
        handle = puppet.handle
        await handle.submit("x")
        say = {"speaker": "训练进度", "budget": 20_000, "registered": registered}
        await puppet.hears(Notice(" a" * 15_000, spoke=HOOK, **say))
        # 同一个地方说话、却没登记的，是另一个说话者，各算各的账。
        await puppet.hears(Notice(" b" * 100, spoke=HOOK))
        assert len((await state(handle))["notices"]) == 2
        await puppet.hears(Notice(" c" * 6_000, spoke=('File "/work/train.py", line 40, in step',), **say))
        notices = said((await state(handle))["notices"])
        assert notices[1] == " b" * 100
        assert notices[0].splitlines() == [
            "⚠ 环境的话越过上界：「训练进度」在这一格说了 21,000 token 叫醒人的话，上界 20,000（登记时给的）；这些话没有留下。",
            "说话的地方：",
            '  File "/work/train.py", line 40, in step',
            "登记的地方：",
            '  File "/work/train.py", line 12, in <module>',
        ]


async def test_a_speaker_nobody_can_place_is_reported_as_not_known() -> None:
    async with puppet_kernel() as puppet:
        handle = puppet.handle
        await handle.submit("x")
        await puppet.hears(Notice(" a" * 9000))
        assert said((await state(handle))["notices"])[0].splitlines()[1] == "说话的地方：不知道"


def passing(number: int = 1, *, owed: bool = True) -> Cell:
    """就要过去的那一格，跑完了；``owed`` 说它欠不欠一页。"""

    return cast("Cell", {"ticket": f"cell-{number}", "number": number, "status": "ok", "owed": owed})


def test_what_a_speaker_already_said_leaves_it_less_room_there_and_nowhere_else() -> None:
    # 寄信的人当场被告知装不下，凭的就是这个数。" x" 是一个 token。
    post, letter = Correspondence(), Notice(" x" * 10, "来信·8", budget=100)
    assert post.room(letter, running=True) == post.room(letter, running=False) == 90
    post.hear(letter, [], [], running=True)
    assert (post.room(letter, running=True), post.room(letter, running=False)) == (80, 90)
    # 别的人寄的、同一个人不叫醒的，各是各的账。
    assert post.room(replace(letter, speaker="来信·9"), running=True) == 90
    assert post.room(replace(letter, wakes=False), running=True) == 90


@pytest.mark.parametrize(
    ("first", "second", "same"),
    [
        ('File "/env/a.py", line 1, in say', 'File "/env/a.py", line 9, in say', True),
        ('File "/env/a.py", line 1, in say', 'File "/env/b.py", line 1, in say', False),
        ('File "/env/a.py", line 1, in say', 'File "/env/a.py", line 1, in tell', False),
        ("不成样子的一行", "不成样子的一行", True),
        ("不成样子的一行", "另一行", False),
    ],
    ids=["another-line", "another-file", "another-function", "the-same-unreadable-frame", "another-unreadable-frame"],
)
def test_an_unregistered_speaker_is_known_by_the_file_and_function_it_speaks_from(first: str, second: str, same: bool) -> None:
    post = Correspondence()
    post.hear(Notice(" x" * 10, spoke=("外面的一帧", first), budget=100), [], [], running=True)
    assert post.room(Notice(" x" * 10, spoke=("别的一帧", second), budget=100), running=True) == (80 if same else 90)


def test_words_carried_over_two_cells_stay_on_their_speakers_account() -> None:
    # 连着两格没有人看：带来的话仍算在说它的人名下，他在新的一格里越线时，带来的一起换成报告；说明不是谁说的，不算。
    post, progress = Correspondence(), partial(Notice, speaker="进度", budget=10)
    notices, mailbox, _ = post.hear(progress(" a" * 4), [], [], running=True)
    notices, mailbox, _ = post.hear(progress(" b" * 4), notices, mailbox, running=True)
    for number in (1, 2):
        notices, mailbox = post.next_cell(passing(number), notices, mailbox, heard=0, interrupted=False)
    second, first, *carried = said(notices)
    assert second.startswith("↩ In [2] ") and first.startswith("↩ In [1] ") and carried == [" a" * 4, " b" * 4]
    # 读到第几句只记一个号：替那两格说的也各有自己的号，不与别的撞。
    assert len({word["number"] for word in notices}) == 4

    notices, mailbox, crossing = post.hear(progress(" c" * 3), notices, mailbox, running=True)
    assert said(notices)[:2] == [second, first] and len(notices) == 3 and "说了 11 token" in notices[2]["text"]
    assert crossing == Crossing("进度", 11, 10) and mailbox == []


def test_a_report_that_grows_leaves_everyone_elses_words_alone_and_is_told_of_once() -> None:
    post, progress = Correspondence(), partial(Notice, speaker="进度", budget=5)
    notices, mailbox, _ = post.hear(Notice("别人的"), [], [], running=True)
    notices, mailbox, crossing = post.hear(progress(" a" * 9), notices, mailbox, running=True)
    assert crossing is not None
    grown, _, again = post.hear(progress(" b" * 9), notices, mailbox, running=True)
    assert grown[0] == notices[0] and "说了 18 token" in grown[1]["text"]
    assert again is None, "日志只记越线的那一刻"


def test_an_interrupted_cell_with_nothing_missed_is_not_brought_up_after_a_restart_either() -> None:
    post = Correspondence()
    assert post.next_life(passing(), [], [], heard=0, interrupted=True) == ([], [])
    _, mailbox = post.next_life(passing(), [], [], heard=0, interrupted=False)
    assert said(mailbox) == ["↩ In [1] 跑完了，你还没看过：输出在 Out[1]"]
