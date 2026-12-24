"""醒来那一页怎样画：第一行是元信息，产出原样，超了上界换成提示语，每个监视一段（:ref:`loommux 规格::醒来那一页`）。

见 :ref:`交付：产出原样，交到读的人眼前那一次有上界`。灯与信在 ``test_lamps.py``，图在 ``test_pictures.py``。
"""

import logging
from datetime import timedelta
from typing import Any

import pytest
from states import ROWS, T0, kernel_state, watch, words

from loommux.contract import delivery
from loommux.observer.page import Wakeup, redrawn


def test_a_page_draws_each_named_watch_after_the_cell() -> None:
    state = kernel_state(cell_status="ok") | {"output": ["registered\n"]}
    state["watches"] = {
        "test": watch("ok", output="3 passed\n"),
        "train": watch(output="".join(f"epoch {i}\n" for i in range(9))),
        "old": watch("ok", ticket="cell-0", output="stale\n"),
    }
    woke = Wakeup("reached", state, ticket="cell-1", watches=("test", "train", "old", "never"))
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
        repr(Wakeup("reached", state, ticket="cell-1", watches=("test",)))
    assert [(record.event, record.fields) for record in caplog.records] == [  # pyright: ignore[reportAttributeAccessIssue]
        ("page.omitted", {"ticket": "cell-1", "where": where, "tokens": delivery.tokens(ROWS)}) for where in ("Out[3]", "watch test")
    ]


def test_a_page_drawn_again_says_whether_it_was_omitted_and_logs_nothing(caplog: pytest.LogCaptureFixture) -> None:
    # 人翻历史时看的那一页：没有谁醒来，所以不记日志，只把有没有省略交回去。
    with caplog.at_level(logging.INFO):
        pages = [redrawn(timed("running", started=0) | {"output": ["a\n"]}, T0 + timedelta(seconds=7))]
        pages.append(redrawn(timed("ok") | {"output": [ROWS]}, T0))
    assert pages == [(["Out[3] · 7.0 s · 还在跑 · 接着等用 wait:\na"], False), (["Out[3]:\n" + delivery.omitted_cell(ROWS, 3)], True)]
    assert caplog.records == []


def test_a_watch_over_the_limit_is_delivered_as_its_prompt_unless_it_was_registered_for_full_output() -> None:
    state = kernel_state(cell_status="ok") | {"output": []}
    state["watches"] = {"test": watch("error", output=ROWS) | {"error": "RuntimeError: boom"}}
    lines = repr(Wakeup("reached", state, ticket="cell-1", watches=("test",))).splitlines()
    assert lines == [
        "cell-1",
        "watch test · RuntimeError: boom:",
        "输出已省略：3,000 行，18,000 字，17.58 KiB；超过 8,192 token 的上限。",
        *delivery.omitted_watch(ROWS, "test").splitlines()[1:],
    ]
    state["watches"]["test"]["full_output"] = True
    whole = repr(Wakeup("reached", state, ticket="cell-1", watches=("test",))).splitlines()
    assert whole[2:] == ["row 1"] * 3000


def test_a_running_cell_says_which_alarm_rang_between_its_state_and_the_next_step() -> None:
    # 元信息只在第一行；下面原样，不缩进、不加竖线。闹钟先响时说是哪一个，秒数是这一次等待的那个闹钟：下一步要调的就是它。
    overdue, quiet = (
        repr(Wakeup(reason, kernel_state(), done_within=10, longest_quiet=35)).splitlines() for reason in ("overdue", "quiet")
    )
    assert overdue == ["cell-1 · 还在跑 · 等满 10 s · 接着等用 wait:", "a", "b"]
    assert quiet == ["cell-1 · 还在跑 · 35 s 没有新输出 · 接着等用 wait:", "a", "b"]
    assert (
        repr(Wakeup("overdue", kernel_state(), done_within=0.5, longest_quiet=10)).splitlines()[0]
        == "cell-1 · 还在跑 · 等满 0.5 s · 接着等用 wait:"
    )


def test_every_section_not_yet_settled_says_which_alarm_rang() -> None:
    queued = kernel_state(cell_status="queued")
    assert repr(Wakeup("overdue", queued, done_within=10, longest_quiet=10)) == "cell-1 · 排队，还没开始执行 · 等满 10 s · 接着等用 wait"
    glance = {"ticket": "look-1", "number": None, "source": "x", "status": "running", "error": None, "full_output": False}
    looking = kernel_state() | {"glance": glance, "glance_output": []}
    assert (
        repr(Wakeup("overdue", looking, slot="glance", ticket="look-1", done_within=10, longest_quiet=10)) == "看一眼 · 还在跑 · 等满 10 s"
    )
    starting = {"status": "starting", "cell": None, "watches": {}}
    assert repr(Wakeup("quiet", starting, done_within=60, longest_quiet=10)) == "kernel 还在启动 · 10 s 没有新输出"
    # 这一格跑完了、它登记的监视还在跑：说闹钟的只是监视那一段，跑完的那一格不像是到点了。
    state = kernel_state(cell_status="ok", watches={"train": watch(output="epoch 1\n")})
    for reason, rang in (("overdue", "等满 10 s"), ("quiet", "35 s 没有新输出")):
        assert repr(Wakeup(reason, state, ticket="cell-1", watches=("train",), done_within=10, longest_quiet=35)).splitlines() == [
            "cell-1:",
            "a",
            "b",
            f"watch train · 还在跑 · {rang}:",
            "epoch 1",
        ]


def test_a_wait_that_reached_or_ended_writes_no_alarm() -> None:
    # 等到了：等的东西就画在这一页上。对象结束了：末尾说 kernel 已被回收，不叫人接着等，那一格不会再跑完。两种都不是闹钟先响。
    assert repr(Wakeup("reached", kernel_state(), done_within=10, longest_quiet=35)).splitlines()[0] == "cell-1 · 还在跑 · 接着等用 wait:"
    assert repr(Wakeup("ended", kernel_state(), done_within=10, longest_quiet=35)).splitlines()[0] == "cell-1 · 还在跑 · kernel 已被回收:"


def test_a_watch_named_after_recycling_does_not_hide_that_the_kernel_was_recycled() -> None:
    # “已经说了回收”看状态，不在第一行的字里找：监视名是使用者起的。
    state = kernel_state(cell_status="ok", watches={"回收旧文件": watch(output="step 1\n")})
    assert repr(Wakeup("ended", state, watches=("回收旧文件",))).splitlines()[0] == "watch 回收旧文件 · 还在跑 · kernel 已被回收:"


def test_a_cell_still_holding_the_main_shell_says_to_keep_waiting_even_when_its_watch_woke_the_reader() -> None:
    # 它登记的监视先结束，等它的人醒来，它自己还没跑完：接着交下一格照样被拒。监视那一段不写，也没有闹钟可说。
    state = kernel_state(watches={"ready": watch("ok", output="up\n"), "train": watch(output="epoch 1\n")})
    woke = Wakeup("reached", state, ticket="cell-1", watches=("ready", "train"), done_within=10, longest_quiet=35)
    assert repr(woke).splitlines() == [
        "cell-1 · 还在跑 · 接着等用 wait:",
        "a",
        "b",
        "watch ready:",
        "up",
        "watch train · 还在跑:",
        "epoch 1",
    ]


def test_a_look_still_running_does_not_point_at_wait_which_cannot_wait_for_it() -> None:
    glance = {"ticket": "look-1", "number": None, "source": "x", "status": "running", "error": None, "full_output": False}
    state = kernel_state() | {"glance": glance, "glance_output": []}
    assert repr(Wakeup("overdue", state, slot="glance", ticket="look-1")) == "看一眼 · 还在跑"


def test_a_wakeup_shows_the_cell_number_once_the_kernel_gave_one() -> None:
    state = kernel_state()
    state["cell"]["number"] = 3
    assert repr(Wakeup("overdue", state)).splitlines()[0] == "Out[3] · 还在跑 · 接着等用 wait:"


def test_a_wakeup_puts_every_notice_in_an_envelope_after_the_output() -> None:
    # 还在跑的一格只给尾巴；环境的话不跟着它截，装在信封里放在最后。
    state = kernel_state() | {
        "output": ["".join(f"line {number}\n" for number in range(20))],
        "notices": words("⚠ 体征｜可用内存跌破 2G", "两行的\n一句话"),
    }
    shown = repr(Wakeup("quiet", state)).splitlines()
    assert shown[1:] == [
        *(f"line {number}" for number in range(15, 20)),
        "<notice>",
        "⚠ 体征｜可用内存跌破 2G",
        "两行的",
        "一句话",
        "</notice>",
    ]


def test_a_page_draws_only_what_no_page_has_drawn_and_reports_how_far_it_read() -> None:
    state = kernel_state(cell_status="ok") | {"notices": words("读过的", "没读过的"), "mailbox": words("信箱里的", first=3), "heard": 1}
    woke = Wakeup("reached", state)
    assert woke.notices == ["没读过的", "信箱里的"] and woke.heard == 3
    assert repr(woke).splitlines()[-4:] == ["<notice>", "没读过的", "信箱里的", "</notice>"]
    # 都读过了：没有信封，也没有要报的。
    read = Wakeup("reached", state | {"heard": 3})
    assert "<notice>" not in repr(read) and read.notices == [] and read.heard == 0


def test_a_page_draws_the_words_that_called_as_they_were_at_that_moment_then_what_came_after() -> None:
    # 他看见的那两句，别人在他回来以前读过了；之后又到一句。读过的照样画给他，一句不重。
    calls = words("↩ In [2] 跑完了", first=5) + words("叫醒他的", first=3)
    state = kernel_state() | {"notices": [*calls, *words("后来的", first=6)]}
    for heard, reported in ((0, 6), (5, 6), (6, 0)):
        woke = Wakeup("called", state | {"heard": heard}, calls=calls)
        # 照状态里的先后，不照号：前一句说的是后一句从哪里来。
        assert woke.notices == ["↩ In [2] 跑完了", "叫醒他的", *(["后来的"] if heard < 6 else [])] and woke.heard == reported
    # 没有人读过，那一秒里说话的人说超了：换成了报告，不连原话一起画。
    replaced = Wakeup("called", kernel_state() | {"notices": words("⚠ 越过上界", first=7)}, calls=calls)
    assert replaced.notices == ["⚠ 越过上界"] and replaced.heard == 7


def test_a_page_of_watches_alone_shows_the_words_that_called_and_where_to_go_back_to() -> None:
    # 原来只画监视的那一页不画环境的话：信压在信箱里，醒来的人不知道有（loommux#067）。
    state = kernel_state(status="idle", cell_status="ok", watches={"编译": watch(output="compiling\n"), "lint": watch("ok")})
    woke = Wakeup("called", state | {"mailbox": words("✉ 来自 kernel 8：接口又改了")}, watches=("编译", "lint"), done_within=300)
    assert repr(woke).splitlines() == [
        "watch 编译 · 还在跑 · 有话到了 · 接着等用 wait:",
        "compiling",
        "watch lint",
        "<notice>",
        "✉ 来自 kernel 8：接口又改了",
        "</notice>",
    ]
    assert woke.heard == 1


def test_every_section_not_yet_settled_says_that_words_came() -> None:
    assert repr(Wakeup("called", kernel_state())).splitlines()[0] == "cell-1 · 还在跑 · 有话到了 · 接着等用 wait:"
    queued = kernel_state(cell_status="queued")
    assert repr(Wakeup("called", queued)) == "cell-1 · 排队，还没开始执行 · 有话到了 · 接着等用 wait"
    assert repr(Wakeup("called", {"status": "starting", "cell": None, "watches": {}})) == "kernel 还在启动 · 有话到了"


def test_a_page_drawn_again_shows_all_the_words_of_its_cell_and_not_the_mailbox() -> None:
    # 人翻历史时看的是归这一格的全部，Agent 在先前那几页上读过的也在；信箱里的归下一格。
    state = timed("ok") | {"output": [], "notices": words("读过的", "没读过的"), "mailbox": words("下一格的", first=3), "heard": 1}
    assert redrawn(state, T0) == (["Out[3]\n<notice>\n读过的\n没读过的\n</notice>"], False)


def test_a_finished_cell_within_the_limit_is_delivered_whole() -> None:
    # 结束了的一格不再只给尾巴：8,192 token 以内整段交出。
    state = kernel_state(cell_status="ok") | {"output": ["".join(f"line {number}\n" for number in range(20))]}
    assert repr(Wakeup("reached", state)).splitlines() == ["cell-1:", *(f"line {number}" for number in range(20))]


def test_a_finished_cell_over_the_limit_is_delivered_as_a_prompt_while_its_output_stays() -> None:
    state = kernel_state(cell_status="error")
    state |= {
        "output": [ROWS],
        "cell": state["cell"] | {"number": 4, "error": "ZeroDivisionError: division by zero"},
    }
    woke = Wakeup("reached", state)
    # 输出换成提示语时回溯看不见，错误写在第一行，不随着省略。原文不动。
    assert repr(woke).splitlines() == [
        "Out[4] · ZeroDivisionError: division by zero:",
        "输出已省略：3,000 行，18,000 字，17.58 KiB；超过 8,192 token 的上限。",
        *delivery.omitted_cell(ROWS, 4).splitlines()[1:],
    ]
    assert woke.output == ROWS


def test_a_failed_cell_shown_whole_leaves_the_error_to_its_traceback() -> None:
    state = kernel_state(cell_status="error")
    traceback = "Traceback (most recent call last)\n  ...\nZeroDivisionError: division by zero\n"
    state |= {"output": [traceback], "cell": state["cell"] | {"number": 4, "error": "ZeroDivisionError: division by zero"}}
    # 回溯的最后一行就是那句错误，第一行不写第二遍。
    assert repr(Wakeup("reached", state)).splitlines() == ["Out[4]:", *traceback.splitlines()]


def test_a_cell_submitted_with_full_output_is_delivered_whole_over_the_limit() -> None:
    state = kernel_state(cell_status="ok", full_output=True) | {"output": [ROWS]}
    assert repr(Wakeup("reached", state)).splitlines()[1:] == ["row 1"] * 3000


def test_a_failed_cell_delivered_whole_by_request_leaves_the_error_to_its_traceback() -> None:
    # 说了 --full-output 的一格再长也整段交出，回溯看得见，第一行就不写第二遍。
    state = kernel_state(cell_status="error", full_output=True)
    state |= {"output": [ROWS], "cell": state["cell"] | {"number": 4, "error": "ZeroDivisionError: division by zero"}}
    assert repr(Wakeup("reached", state)).splitlines()[0] == "Out[4]:"


def test_a_running_cell_over_the_limit_still_shows_its_last_lines() -> None:
    # 还在跑的那一格没有产出可交：最后几行是进度，不换成提示语。
    state = kernel_state() | {"output": [ROWS]}
    assert repr(Wakeup("overdue", state)).splitlines()[1:] == ["row 1"] * 5


def test_each_line_of_progress_is_cut_at_two_hundred_letters() -> None:
    state = kernel_state() | {"output": ["长" * 200 + "\n" + "长" * 201 + "\n"]}
    assert repr(Wakeup("overdue", state)).splitlines()[1:] == ["长" * 200] * 2


def test_the_limit_counts_the_letters_a_reader_sees() -> None:
    # 进度条一遍遍重写同一行：原样远超上界，看得见的只有最后一行。
    bar = "".join(f"\r\x1b[32m训练 {i:4d}/2000 |{'█' * (i // 100)}| loss {1 / (i + 1):.4f}\x1b[0m" for i in range(2000))
    state = kernel_state(cell_status="ok") | {"output": [bar + "\n"]}
    assert repr(Wakeup("reached", state)).splitlines()[1:] == ["训练 1999/2000 |███████████████████| loss 0.0005"]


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
    woke = Wakeup("reached", kernel_state() | {"output": [output]})
    assert repr(woke).splitlines()[1:] == [
        "collected 3 items",
        "E   assert 200 == 150",
        "E   where 200 = water()",
        "kept",
        "FAILED test_shelf.py::test_water",
    ]
    assert woke.output == output


def test_a_look_page_shows_the_look_and_its_output_without_the_notices() -> None:
    state = kernel_state() | {
        "glance": {"ticket": "look-1", "number": None, "source": "x", "status": "ok", "error": None, "full_output": False},
        "glance_output": ["'epoch 3/10'\n"],
        "notices": words("⚠ 体征｜可用内存跌破 2G"),
    }
    woke = Wakeup("reached", state, slot="glance")
    assert woke.notices == [] and woke.heard == 0
    assert woke.output == "'epoch 3/10'\n"
    assert repr(woke).splitlines() == ["看一眼:", "'epoch 3/10'"]


def test_a_look_over_the_limit_points_at_its_own_output() -> None:
    state = kernel_state() | {
        "glance": {"ticket": "look-1", "number": None, "source": "x", "status": "ok", "error": None, "full_output": False},
        "glance_output": [ROWS],
    }
    assert repr(Wakeup("reached", state, slot="glance")).splitlines()[1:] == [
        "输出已省略：3,000 行，18,000 字，17.58 KiB；超过 8,192 token 的上限。",
        "如果要完整读：再看一眼，第一行写 %%loommux --full-output。",
        "如果不确定要不要全读：在这一眼的代码里只取需要的那一段，切片、搜索用 Python。",
    ]


def recalled(output: list[Any] | None, **cell: Any) -> dict[str, Any]:
    """从历史里取回的 In [3]（keeper/kernel_object/state.py 的 Entry），跑了 2 秒。"""

    ran = {"status": "ok", "error": None, "full_output": False, "started": T0, "finished": T0 + timedelta(seconds=2), "notices": []}
    return {"number": 3, "ticket": "cell-7", "source": "x", "output": output} | ran | cell


def test_a_page_overtaken_by_a_later_cell_draws_its_own_cell_from_the_history() -> None:
    state = kernel_state(ticket="cell-8") | {"notices": words("属于 cell-8 的话", first=9)}
    woke = Wakeup("reached", state, ticket="cell-7", entry=recalled(["mine\n"]))
    assert woke.output == "mine\n"
    # 状态里的环境的话属于后来那一格，不画。
    assert repr(woke).splitlines() == ["Out[3] · 2.0 s · 之后 cell-8 已交进来:", "mine"]
    state["cell"]["number"] = 4
    assert repr(woke).splitlines()[0] == "Out[3] · 2.0 s · 之后 In [4] 已交进来:"
    # 因为有话先回来的不同：叫醒他的那一句就在那里，画出来他才知道为什么；那一秒里等的事做完了，也一样。
    for reason in ("called", "reached"):
        called = Wakeup(
            reason, state, ticket="cell-7", entry=recalled([], notices=words("自己的")), calls=words("属于 cell-8 的话", first=9)
        )
        assert called.notices == ["自己的", "属于 cell-8 的话"] and called.heard == 9


def test_a_recalled_cell_is_delivered_as_its_submitter_said() -> None:
    # 槽位上的 full_output 是后来那一格的；取回的那一格照交它时说的交付。
    state = kernel_state(ticket="cell-8", full_output=True)
    limited = repr(Wakeup("reached", state, ticket="cell-7", entry=recalled([ROWS]))).splitlines()
    assert limited[1].startswith("输出已省略：3,000 行") and "Out[3]" in limited[2]
    whole = repr(Wakeup("reached", state, ticket="cell-7", entry=recalled([ROWS], full_output=True))).splitlines()
    assert whole[1:] == ["row 1"] * 3000


def test_a_recalled_cell_says_how_it_went_and_what_it_was_told() -> None:
    # 回溯随输出一起换成了提示语：第一行不写，读的人就看不出它失败了。
    state = kernel_state(ticket="cell-8")
    entry = recalled([ROWS], status="error", error="ZeroDivisionError: division by zero", notices=words("内存紧"))
    page = repr(Wakeup("reached", state, ticket="cell-7", entry=entry)).splitlines()
    assert page[0] == "Out[3] · 2.0 s · ZeroDivisionError: division by zero · 之后 cell-8 已交进来:"
    assert page[-3:] == ["<notice>", "内存紧", "</notice>"]


def test_a_page_overtaken_says_when_the_output_is_not_written_yet_or_gone() -> None:
    state = kernel_state(ticket="cell-8")
    assert repr(Wakeup("reached", state, ticket="cell-7", entry=recalled(None))).splitlines() == [
        "Out[3] · 2.0 s · 输出还没写进历史 · 之后 cell-8 已交进来"
    ]
    assert repr(Wakeup("reached", state, ticket="cell-7")).splitlines() == ["cell-7 · 已被 cell-8 覆盖，不在这一生的历史里，取不回"]


def test_a_page_whose_cell_is_still_in_the_slot_is_drawn_from_the_slot() -> None:
    woke = Wakeup("reached", kernel_state(cell_status="ok"), ticket="cell-1")
    assert woke.overtaken_by is None
    assert repr(woke).splitlines()[0] == "cell-1:"


def timed(cell_status: str, **times: float) -> dict[str, Any]:
    """一格 In [3]，开始与结束（或醒来）的时刻以 T0 后的秒数给出。"""

    state = kernel_state(cell_status=cell_status)
    state["cell"] |= {"number": 3} | {name: T0 + timedelta(seconds=seconds) for name, seconds in times.items()}
    return state


def test_the_first_line_carries_how_long_it_took() -> None:
    # 写法同 loommux 0.4：不到一秒写毫秒，一秒以上一位小数的秒，不换算成分钟。
    assert repr(Wakeup("reached", timed("ok", started=0, finished=1.234))).splitlines()[0] == "Out[3] · 1.2 s:"
    assert repr(Wakeup("reached", timed("ok", started=0, finished=0.012))).splitlines()[0] == "Out[3] · 12 ms:"
    assert repr(Wakeup("reached", timed("ok", started=0, finished=600))).splitlines()[0] == "Out[3] · 600.0 s:"
    # 还在跑的从醒来那一刻算：这一页画的是醒来时的样子。
    running = Wakeup("quiet", timed("running", started=0), done_within=60, longest_quiet=35, at=T0 + timedelta(seconds=47.3))
    assert repr(running).splitlines()[0] == "Out[3] · 47.3 s · 还在跑 · 35 s 没有新输出 · 接着等用 wait:"
    # 隔着 HTTP 的快照里，时刻是 ISO 8601 的文字。
    remote = timed("ok")
    remote["cell"] |= {"started": T0.isoformat(), "finished": (T0 + timedelta(seconds=2)).isoformat()}
    assert repr(Wakeup("reached", remote)).splitlines()[0] == "Out[3] · 2.0 s:"


def test_the_time_a_computer_slept_is_not_time_worked() -> None:
    # 照这个数估下一次：睡着的 90 分钟不是活。睡过这件事不写，它不改变读的人的下一步（:ref:`醒来那一页：一行元信息，下面原样`）。
    state = timed("ok", started=0, finished=5528.3)
    state["cell"]["asleep"] = 5401.6
    assert repr(Wakeup("reached", state)).splitlines()[0] == "Out[3] · 126.7 s:"
    state = timed("running", started=0)
    state["cell"]["asleep"] = 5401.6
    running = Wakeup("overdue", state, done_within=190, written=WRITTEN, at=T0 + timedelta(seconds=5591.6))
    assert repr(running).splitlines()[0] == "Out[3] · 190.0 s · 还在跑 · 过了预计的 190 s · 接着等用 wait:"
    # 估得离不离谱，也拿干活的时间去比。
    state = timed("ok", started=0, finished=5406.6)
    state["cell"]["asleep"] = 5401.6
    woke = Wakeup("reached", state, done_within=320, written=WRITTEN, since=T0)
    assert repr(woke).splitlines()[0] == "Out[3] · 5.0 s · 预计 320 s · 估大了 64 倍:"


@pytest.mark.parametrize(("seconds", "written"), [(0.999, "999 ms"), (0.9996, "1.0 s"), (1.0, "1.0 s")])
def test_milliseconds_are_written_until_they_round_to_a_whole_second(seconds: float, written: str) -> None:
    assert repr(Wakeup("reached", timed("ok", started=0, finished=seconds))).splitlines()[0] == f"Out[3] · {written}:"


def test_a_cell_that_did_not_run_says_why_under_its_ticket() -> None:
    assert repr(Wakeup("overdue", kernel_state(cell_status="queued"))) == "cell-1 · 排队，还没开始执行 · 接着等用 wait"
    assert repr(Wakeup("reached", kernel_state(cell_status="aborted"))) == "cell-1 · 没有执行，kernel 中止了它"


def test_a_lost_cell_says_why() -> None:
    dead = timed("lost") | {"status": "dead", "error": "进程自己退出了，退出码 3"}
    assert repr(Wakeup("reached", dead)).splitlines() == ["Out[3] · 丢了：进程自己退出了，退出码 3:", "a", "b"]
    assert repr(Wakeup("reached", timed("lost") | {"status": "idle"})).splitlines()[0] == "Out[3] · 丢了：kernel 重启了:"
    recycled = timed("lost") | {"status": "stopping"}
    assert repr(Wakeup("reached", recycled)).splitlines()[0] == "Out[3] · 丢了：kernel 被回收:"
    # 没能启动时丢的，也写 kernel 的 error；别的状态下 error 是别的事，不当作原因。
    failed = timed("lost") | {"status": "failed", "error": "systemd-run: boom"}
    assert repr(Wakeup("reached", failed)).splitlines()[0] == "Out[3] · 丢了：systemd-run: boom:"
    stopping = recycled | {"error": "进程自己退出了，退出码 3"}
    assert repr(Wakeup("reached", stopping)).splitlines()[0] == "Out[3] · 丢了：kernel 被回收:"
    # 等的期间被回收：对象结束了，第一行已经说了回收，不再加一遍。
    assert repr(Wakeup("ended", recycled)).splitlines()[0] == "Out[3] · 丢了：kernel 被回收:"


def test_a_recycled_kernel_is_said_on_the_first_line() -> None:
    shown = repr(Wakeup("ended", timed("ok", started=0, finished=1) | {"status": "stopping"})).splitlines()
    assert shown[0] == "Out[3] · 1.0 s · kernel 已被回收:"
    assert repr(Wakeup("ended", {"status": "stopping", "cell": None, "watches": {}})) == "kernel 正在回收"


def test_a_main_shell_without_a_cell_says_what_the_kernel_is_doing() -> None:
    def page(status: str, error: str | None = None) -> str:
        return repr(Wakeup("reached", {"status": status, "error": error, "cell": None, "watches": {}}))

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
    assert repr(Wakeup("reached", state, ticket="cell-1", watches=("w", "e"))).splitlines() == [
        "cell-1",
        "watch w · 3.0 s · 被取消",
        "watch e:",
        "Traceback",
    ]


def test_a_cell_or_glance_whose_slot_a_restart_emptied_says_it_was_lost() -> None:
    # 重启按下时没跑完的记为 lost，新一生就绪时槽位清空；读得慢的人可能跳过 lost 那一版，直接读到空槽位。按票号等的那一格
    # 或那一眼不在、槽位又是空的，只能是重启清掉的。
    emptied = {"status": "idle", "cell": None, "output": [], "glance": None, "glance_output": [], "watches": {}}
    assert repr(Wakeup("reached", emptied, ticket="cell-3")) == "cell-3 · 丢了：kernel 重启了"
    assert repr(Wakeup("reached", emptied, slot="glance", ticket="look-2")) == "look-2 · 丢了：kernel 重启了"


def test_a_page_of_a_plain_wait_draws_the_watch_under_the_name_whichever_cell_registered_it() -> None:
    state = kernel_state(cell_status="ok", watches={"test": watch("ok", ticket="cell-0", output="done\n")})
    woke = Wakeup("reached", state, watches=("test", "never"))
    assert repr(woke).splitlines() == ["watch test:", "done", "watch never · 没有这个监视：还没有登记，或已经退场"]


def test_a_bare_wait_draws_the_watches_it_picked_and_names_those_it_left_out() -> None:
    # 被排除的不是悄悄丢掉的：还在跑、这一次没等的写成一行，连同点名的写法。服务不写，它不会自己结束。
    state = kernel_state(
        status="idle",
        cell_status="ok",
        watches={
            "%3": watch(output="tick 1\n"),
            "train": watch(ticket="cell-0", output="epoch 1\n"),
            "web": watch(ticket="cell-0") | {"kind": "service"},
        },
    )
    woke = Wakeup("quiet", state, watches=("%3",), picked=True, done_within=20, longest_quiet=5)
    assert repr(woke).splitlines() == [
        "watch %3 · 还在跑 · 5 s 没有新输出:",
        "tick 1",
        "还在跑、这一次没等：train · 要等它们就点名（--watch）",
    ]
    # 点名等的那一页不写这一行：等哪几个是读的人自己说的。
    assert "还在跑、这一次没等" not in repr(Wakeup("quiet", state, watches=("%3",), done_within=20, longest_quiet=5))


WRITTEN = frozenset({"done_within", "longest_quiet"})


def test_a_written_expectation_that_rings_says_it_was_overrun() -> None:
    # 写了的才是预估：超过它是“过了预计”；没写的是默认的 10 秒，照旧说等满（:ref:`预估写成对工作的断言`）。
    overdue, quiet = (
        repr(Wakeup(reason, kernel_state(), done_within=31, longest_quiet=6, written=WRITTEN)).splitlines()[0]
        for reason in ("overdue", "quiet")
    )
    assert overdue == "cell-1 · 还在跑 · 过了预计的 31 s · 接着等用 wait:"
    assert quiet == "cell-1 · 还在跑 · 安静过了预计的 6 s · 接着等用 wait:"
    # 只写了 done_within、被没写的安静叫回来：点出它的名字，下一步要写的就是它。
    only = Wakeup("quiet", kernel_state(), done_within=31, longest_quiet=10, written=frozenset({"done_within"}))
    assert repr(only).splitlines()[0] == "cell-1 · 还在跑 · 10 s 没有新输出 · longest_quiet 没写 · 接着等用 wait:"
    # 两个都没写时没有谁说过要多久，照旧；只写了安静、到点的是默认的那一个，也照旧。
    neither = Wakeup("quiet", kernel_state(), done_within=10, longest_quiet=10)
    assert repr(neither).splitlines()[0] == "cell-1 · 还在跑 · 10 s 没有新输出 · 接着等用 wait:"
    quiet_only = Wakeup("overdue", kernel_state(), done_within=10, longest_quiet=30, written=frozenset({"longest_quiet"}))
    assert repr(quiet_only).splitlines()[0] == "cell-1 · 还在跑 · 等满 10 s · 接着等用 wait:"


def test_an_omitted_output_still_shows_the_last_lines_while_what_it_handed_over_runs() -> None:
    # 话多的作业没跑完就交还：输出整段换成提示语，作业号与“待处理”都在末尾几行里，跟着没了（shellwork#005）。
    said = ROWS + "→ %1 待处理：接着等用 wait\n"
    state = kernel_state(status="idle", cell_status="ok", watches={"%1": watch()}) | {"output": [said]}
    state["cell"]["number"] = 3
    tail = ["它交出去的还在跑，最后几行是进度：", *["row 1"] * 4, "→ %1 待处理：接着等用 wait"]
    assert repr(Wakeup("reached", state, ticket="cell-1")).splitlines() == [
        "Out[3]:",
        *delivery.omitted_cell(said.rstrip("\n") + "\n", 3).splitlines(),
        *tail,
    ]
    # 交出去的也结束了，或交出去的是服务：输出就是全部产出，照旧只有提示语。
    for done in (watch("ok"), watch() | {"kind": "service"}):
        assert tail[0] not in repr(Wakeup("reached", state | {"watches": {"%1": done}}, ticket="cell-1"))


def test_a_far_overestimate_is_written_beside_how_long_it_took() -> None:
    # 估长了平时看不出：一结束就醒。不到三分之一、又差出 10 秒以上，第一行并排写出预计与估大了几倍（倍数取整）。
    far = Wakeup(
        "reached", timed("ok", started=0, finished=25.6), done_within=320, longest_quiet=10, written=frozenset({"done_within"}), since=T0
    )
    assert repr(far).splitlines()[0] == "Out[3] · 25.6 s · 预计 320 s · 估大了 12 倍:"
    # 差得不多、差不出 10 秒、没写（默认的 10 秒）、还在跑：都不写，那不改变下一步。
    for done_within, finished, written in ((70, 25.6, WRITTEN), (9, 0.5, WRITTEN), (320, 25.6, frozenset())):
        quiet = Wakeup(
            "reached", timed("ok", started=0, finished=finished), done_within=done_within, longest_quiet=10, written=written, since=T0
        )
        assert "预计" not in repr(quiet).splitlines()[0], quiet
    running = Wakeup("overdue", timed("running", started=0), done_within=320, written=WRITTEN, since=T0, at=T0 + timedelta(seconds=40))
    assert repr(running).splitlines()[0] == "Out[3] · 40.0 s · 还在跑 · 过了预计的 320 s · 接着等用 wait:"


def test_the_overestimate_lands_on_what_was_waited_for() -> None:
    # 格子等着它登记的监视时，预估说的是整件事：对账落在监视那一段，几毫秒就跑完的那一格不算估大了。
    ran = {"started": T0, "finished": T0 + timedelta(seconds=25)}
    state = timed("ok", started=0, finished=0.02)
    state["watches"] = {"test": watch("ok", ticket="cell-1", output="done\n") | ran}
    page = repr(Wakeup("reached", state, ticket="cell-1", watches=("test",), done_within=300, written=WRITTEN, since=T0)).splitlines()
    assert page[0] == "Out[3] · 20 ms:"
    assert page[3] == "watch test · 25.0 s · 预计 300 s · 估大了 12 倍:"


def test_no_overestimate_while_what_the_cell_handed_off_is_still_running() -> None:
    # 验收照出的：格子写 --done-within 60，run("sleep 30") 在预估之前交还、作业转待处理，那一格 4.5 秒结束；工作还没做完，
    # 不能写“估大了 13 倍”。它交出去的监视（ticket 是它、还在跑、不是服务）还在跑时不对账；服务不算，它不会自己结束。
    state = timed("ok", started=0, finished=4.5)
    state["cell"]["ticket"] = "cell-1"
    state["watches"] = {"%1": watch("running", ticket="cell-1") | {"kind": "appointment"}}
    handed = Wakeup("reached", state, done_within=60, longest_quiet=5, written=WRITTEN, since=T0)
    assert repr(handed).splitlines()[0] == "Out[3] · 4.5 s:"
    state["watches"] = {"web": watch("running", ticket="cell-1") | {"kind": "service"}, "%1": watch("ok", ticket="cell-1")}
    served = Wakeup("reached", state, done_within=60, longest_quiet=5, written=WRITTEN, since=T0)
    assert repr(served).splitlines()[0] == "Out[3] · 4.5 s · 预计 60 s · 估大了 13 倍:"


def test_no_overestimate_for_what_ended_before_this_wait_began() -> None:
    # 主壳空着时 wait(done_within=60) 当场醒，画的是早已结束的上一格：这一次什么也没等，写下的预估说的不是它
    # （2026-12-18 在新守护者上复现：“Out[44] · 28 ms · 预计 60 s · 估大了 2146 倍”）。
    before = Wakeup("reached", timed("ok", started=0, finished=0.028), done_within=60, written=WRITTEN, since=T0 + timedelta(seconds=9))
    assert repr(before).splitlines()[0] == "Out[3] · 28 ms:"
    # 点名一个早已结束的监视也一样。
    state = kernel_state(cell_status="ok")
    state["watches"] = {"test": watch("ok", output="done\n") | {"started": T0, "finished": T0 + timedelta(seconds=2)}}
    named = Wakeup("reached", state, watches=("test",), done_within=60, written=WRITTEN, since=T0 + timedelta(seconds=9))
    assert repr(named).splitlines()[0] == "watch test · 2.0 s:"


def test_no_overestimate_for_what_failed() -> None:
    # 23 毫秒就 SyntaxError 的一格，工作根本没做（2026-12-18 复现：“Out[45] · 23 ms · 预计 48 s · 估大了 2119 倍”）：
    # 只有做成了的才拿来与预估比。
    failed = timed("error", started=0, finished=0.023)
    failed["cell"]["error"] = "SyntaxError: invalid syntax"
    woke = Wakeup("reached", failed | {"output": ["SyntaxError: invalid syntax\n"]}, done_within=48, written=WRITTEN, since=T0)
    assert "预计" not in repr(woke).splitlines()[0], repr(woke)
