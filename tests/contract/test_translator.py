"""读者的翻译：拿消息字典直接喂 Translator，核对译出的事件（:ref:`读者的翻译`、:ref:`存：一串分段`）。

证明的规格：:ref:`状态 <kernel 对象::状态>`、:ref:`旁路消息`。
"""

from datetime import UTC, datetime
from typing import Any

import pytest

from loommux.contract import sideband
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
from loommux.contract.segments import Display
from loommux.contract.translator import Translator


def message(msg_type: str, parent: str | None, **content: Any) -> dict[str, Any]:
    return {"header": {"msg_type": msg_type}, "parent_header": {} if parent is None else {"msg_id": parent}, "content": content}


def idle(parent: str) -> dict[str, Any]:
    return message("status", parent, execution_state="idle")


def reply(parent: str, status: str) -> dict[str, Any]:
    return message("execute_reply", parent, status=status)


def side(parent: str | None, payload: dict[str, Any]) -> dict[str, Any]:
    return message("display_data", parent, data={sideband.MIME: payload}, metadata={})


@pytest.fixture
def translator() -> Translator:
    translator = Translator()
    translator.expect("m1", "cell-1")
    return translator


def test_a_cell_starts_and_speaks(translator: Translator) -> None:
    assert translator.iopub(message("status", "m1", execution_state="busy")) == []
    assert translator.iopub(message("execute_input", "m1", code="print(1); 2", execution_count=1)) == [CellRunning("cell-1", 1)]
    assert translator.iopub(message("stream", "m1", name="stdout", text="1\n")) == [CellOutput("cell-1", "1\n")]
    result = message("execute_result", "m1", data={"text/plain": "2"}, metadata={}, execution_count=1)
    assert translator.iopub(result) == [CellOutput("cell-1", "2\n")]


def test_a_cell_finishes_when_the_reply_and_then_idle_arrive(translator: Translator) -> None:
    assert translator.shell(reply("m1", "ok")) == []
    assert translator.iopub(idle("m1")) == [CellFinished("cell-1", "ok", None)]


def test_a_cell_finishes_when_idle_and_then_the_reply_arrive(translator: Translator) -> None:
    assert translator.iopub(idle("m1")) == []
    assert translator.shell(reply("m1", "ok")) == [CellFinished("cell-1", "ok", None)]


def test_a_cell_the_kernel_aborted_finishes_without_having_run(translator: Translator) -> None:
    # 前一格出错时 kernel 丢掉排着的：只有回执与 idle，没有开始执行，也没有错误。
    assert translator.shell(reply("m1", "aborted")) == []
    assert translator.iopub(idle("m1")) == [CellFinished("cell-1", "aborted", None)]


def test_a_cell_finishes_once(translator: Translator) -> None:
    translator.shell(reply("m1", "ok"))
    translator.iopub(idle("m1"))
    assert translator.iopub(idle("m1")) == []
    assert translator.shell(reply("m1", "ok")) == []


def test_times_come_from_the_kernel_stamped_message_headers(translator: Translator) -> None:
    # 开始是 execute_input 头里的 date，结束取两条收尾消息里较晚的那个：输出到齐与成败都定了才算结束。
    t0, t1, t2 = (datetime(2026, 11, 28, 12, 0, second, tzinfo=UTC) for second in (0, 2, 3))
    started = message("execute_input", "m1", code="x", execution_count=4) | {"header": {"msg_type": "execute_input", "date": t0}}
    assert translator.iopub(started) == [CellRunning("cell-1", 4, t0)]
    assert translator.iopub(idle("m1") | {"header": {"msg_type": "status", "date": t2}}) == []
    assert translator.shell(reply("m1", "ok") | {"header": {"msg_type": "execute_reply", "date": t1}}) == [
        CellFinished("cell-1", "ok", None, t2)
    ]
    registered = side("m1", {"event": "registered", "name": "w", "msg_id": "w9", "full_output": False})
    stamped = {"header": {"msg_type": "display_data", "date": t1}}
    assert translator.iopub(registered | stamped) == [WatchStarted("w", "cell-1", False, t1)]
    # 动了的时刻重拨静默闹钟，监视结束的时刻是它的耗时：都取自那条消息。
    moved = {sideband.ACTIVITY_MIME: ""}
    assert translator.iopub(message("display_data", "m1", data=moved, metadata={}) | stamped) == [CellMoved("cell-1", t1)]
    assert translator.iopub(message("display_data", "w9", data=moved, metadata={}) | stamped) == [WatchMoved("w", t1)]
    done = side("w9", {"event": "done", "name": "w", "status": "ok", "error": None})
    assert translator.iopub(done | stamped) == [WatchFinished("w", "ok", None, t1)]


def test_an_error_puts_its_traceback_as_it_is_in_the_output_and_its_name_in_the_finish(translator: Translator) -> None:
    # 回溯原样，连同 IPython 上的颜色：检查器照它画，Wakeup 的显示自己剥。
    traceback = ["\x1b[31mTraceback (most recent call last)\x1b[0m", "ZeroDivisionError: division by zero"]
    error = message("error", "m1", ename="ZeroDivisionError", evalue="division by zero", traceback=traceback)
    assert translator.iopub(error) == [
        CellOutput("cell-1", "\x1b[31mTraceback (most recent call last)\x1b[0m\nZeroDivisionError: division by zero\n")
    ]
    translator.iopub(idle("m1"))
    assert translator.shell(reply("m1", "error")) == [CellFinished("cell-1", "error", "ZeroDivisionError: division by zero")]


def test_output_printed_after_the_cell_finished_still_belongs_to_it(translator: Translator) -> None:
    translator.shell(reply("m1", "ok"))
    translator.iopub(idle("m1"))
    assert translator.iopub(message("stream", "m1", name="stdout", text="late\n")) == [CellOutput("cell-1", "late\n")]


def test_a_watch_registers_speaks_and_finishes(translator: Translator) -> None:
    # 登记发在登记它的那一格的父消息头下：对上 cell-1，就是 cell-1 登记的。
    registered = side("m1", {"event": "registered", "name": "test", "msg_id": "w1", "full_output": True})
    assert translator.iopub(registered) == [WatchStarted("test", "cell-1", True)]
    assert translator.iopub(message("stream", "w1", name="stdout", text="3 passed\n")) == [WatchOutput("test", "3 passed\n")]
    assert translator.iopub(message("display_data", "w1", data={"text/plain": "'done'"}, metadata={})) == [WatchOutput("test", "'done'\n")]
    done = side("w1", {"event": "done", "name": "test", "status": "error", "error": "RuntimeError: boom"})
    assert translator.iopub(done) == [WatchFinished("test", "error", "RuntimeError: boom")]
    cancelled = side("w1", {"event": "done", "name": "test", "status": "cancelled", "error": None})
    assert translator.iopub(cancelled) == [WatchFinished("test", "cancelled", None)]
    # 认不得的控制话什么都不出：kernel 里的 loommux 可能比守护者新。
    assert translator.iopub(side("w1", {"event": "paused", "name": "test"})) == []


def test_an_error_shown_by_a_cell_that_went_on_is_not_how_it_ended(translator: Translator) -> None:
    # 自己接住异常、调 showtraceback 的一格：回溯是它的输出，成败照回执。
    translator.iopub(message("error", "m1", ename="ValueError", evalue="x", traceback=["ValueError: x"]))
    translator.iopub(idle("m1"))
    assert translator.shell(reply("m1", "ok")) == [CellFinished("cell-1", "ok", None)]


@pytest.mark.parametrize("parent", [None, "m1"])
def test_a_notice_is_heard_whoever_sent_it_and_its_plain_line_is_no_output(translator: Translator, parent: str | None) -> None:
    said = {sideband.NOTICE_MIME: "可用内存 1.9G", "text/plain": "可用内存 1.9G"}
    assert translator.iopub(message("display_data", parent, data=said, metadata={})) == [Notice("可用内存 1.9G")]


def test_movement_belongs_to_whoever_is_waiting_and_is_no_output(translator: Translator) -> None:
    translator.iopub(side("m1", {"event": "registered", "name": "test", "msg_id": "w1", "full_output": False}))
    moved = {sideband.ACTIVITY_MIME: "", "text/plain": "别的前端看的"}
    assert translator.iopub(message("display_data", "m1", data=moved, metadata={})) == [CellMoved("cell-1")]
    assert translator.iopub(message("display_data", "w1", data=moved, metadata={})) == [WatchMoved("test")]
    assert translator.iopub(message("display_data", "nobody", data=moved, metadata={})) == []


def test_a_notice_carries_the_conventional_fields_and_ignores_what_breaks_the_convention(translator: Translator) -> None:
    said = {sideband.NOTICE_MIME: "epoch 3", "text/plain": "epoch 3"}
    fields = {"speaker": "训练进度", "budget": 50_000, "registered": ['File "t.py", line 1, in <module>'], "spoke": ["s"]}
    heard = translator.iopub(message("display_data", None, data=said, metadata={sideband.NOTICE_MIME: fields}))
    assert heard == [Notice("epoch 3", "训练进度", 50_000, ('File "t.py", line 1, in <module>',), ("s",))]
    # 说话的一方不一定是 loommux：不合约定的一样当作没说。
    junk = {"speaker": 7, "budget": True, "registered": "not a list", "spoke": [1]}
    heard = translator.iopub(message("display_data", None, data=said, metadata={sideband.NOTICE_MIME: junk}))
    assert heard == [Notice("epoch 3")]
    # 上界是正数：一个 token 也算一个上界，零不算。
    for budget, kept in ((1, 1), (0, None)):
        fields = {sideband.NOTICE_MIME: {"budget": budget}}
        assert translator.iopub(message("display_data", None, data=said, metadata=fields)) == [Notice("epoch 3", budget=kept)]


@pytest.mark.parametrize(("wakes", "heard"), [(False, False), (True, True), (0, True), ("no", True), (None, True)])
def test_a_notice_calls_unless_it_plainly_says_it_does_not(translator: Translator, wakes: object, heard: bool) -> None:
    # 写坏了的当没说，也就是叫：话埋了没有人知道，多叫一次当场看得见（:ref:`有话到了：第三个先回来的条件`）。
    said = {sideband.NOTICE_MIME: "epoch 3"}
    fields = {sideband.NOTICE_MIME: {"wakes": wakes}}
    assert translator.iopub(message("display_data", None, data=said, metadata=fields)) == [Notice("epoch 3", wakes=heard)]


def test_a_watch_registered_outside_any_cell_has_no_ticket(translator: Translator) -> None:
    # 开机文件里登记的，父消息对不上任何格子。
    registered = side("startup", {"event": "registered", "name": "pulse", "msg_id": "w2", "full_output": False})
    assert translator.iopub(registered) == [WatchStarted("pulse", None, False)]


def test_a_watch_says_at_registration_whether_it_is_kept_for_later_or_a_service_and_may_be_kept_again(translator: Translator) -> None:
    later = side("m1", {"event": "registered", "name": "check", "msg_id": "w3", "full_output": False, "remind": 90, "service": False})
    assert translator.iopub(later) == [WatchStarted("check", "cell-1", False, remind=90)]
    web = side("m1", {"event": "registered", "name": "web", "msg_id": "w4", "full_output": False, "remind": None, "service": True})
    assert translator.iopub(web) == [WatchStarted("web", "cell-1", False, service=True)]
    followed = side("m1", {"event": "registered", "name": "%3", "msg_id": "w5", "full_output": False, "remind": 0, "elapsed": 7.5})
    assert translator.iopub(followed) == [WatchStarted("%3", "cell-1", False, remind=0, elapsed=7.5)]
    t1 = datetime(2026, 12, 3, 12, 0, 1, tzinfo=UTC)
    again = side("look-1", {"event": "remind", "name": "check", "seconds": 60})
    assert translator.iopub(again | {"header": {"msg_type": "display_data", "date": t1}}) == [WatchReminded("check", 60, t1)]


def test_a_new_appointment_says_which_cell_made_it_and_a_cancel_request_is_heard_at_once(translator: Translator) -> None:
    # :ref:`约定与安灯：活过了等待的监视`：改约它的那一格的那一页上不亮；取消从请求那一刻起就算处理过。
    t1 = datetime(2026, 12, 3, 12, 0, 1, tzinfo=UTC)
    stamped = {"header": {"msg_type": "display_data", "date": t1}}
    moved = side("m1", {"event": "remind", "name": "check", "seconds": 0})
    assert translator.iopub(moved | stamped) == [WatchReminded("check", 0, t1, "cell-1")]
    cancel = side("look-1", {"event": "cancelling", "name": "check"})
    assert translator.iopub(cancel | stamped) == [WatchCancelling("check", t1)]


def test_messages_of_unknown_parents_are_dropped(translator: Translator) -> None:
    assert translator.iopub(message("stream", "kernel-info", name="stdout", text="x")) == []
    assert translator.iopub(message("status", "kernel-info", execution_state="idle")) == []
    assert translator.shell(message("kernel_info_reply", "kernel-info", status="ok")) == []


def test_a_display_with_a_bitmap_is_a_picture_carrying_its_whole_bundle(translator: Translator) -> None:
    # plt 的图：PNG 加 text/plain；PIL 的图同时给 PNG 与 JPEG。挑哪一种是读的那一方的事，这里整个留下，metadata 不留。
    figure = {"image/png": "iVBOR", "text/plain": "<Figure size 640x480 with 1 Axes>"}
    assert translator.iopub(message("display_data", "m1", data=figure, metadata={"detail": "low"})) == [
        CellOutput("cell-1", Display(data=figure))
    ]
    pil = {"image/png": "iVBOR", "image/jpeg": "/9j/", "text/plain": "<PIL.Image.Image image mode=RGB size=8x8>"}
    assert translator.iopub(message("execute_result", "m1", data=pil, metadata={}, execution_count=1)) == [
        CellOutput("cell-1", Display(data=pil))
    ]


def test_a_bitmap_without_text_is_still_a_picture(translator: Translator) -> None:
    # display({"image/png": …}, raw=True) 没有 text/plain：图照样成段，占位符由读的那一方写。
    assert translator.iopub(message("display_data", "m1", data={"image/png": "iVBOR"}, metadata={})) == [
        CellOutput("cell-1", Display(data={"image/png": "iVBOR"}))
    ]


def test_a_display_without_a_bitmap_is_its_text(translator: Translator) -> None:
    # rich 的日志、DataFrame、SVG：带着 HTML 或 XML，没有位图，与原来一样只取 text/plain；没有 text/plain 的什么都不留。
    rich = {"text/html": "<pre>line 0</pre>", "text/plain": "line 0"}
    assert translator.iopub(message("display_data", "m1", data=rich, metadata={})) == [CellOutput("cell-1", "line 0\n")]
    svg = {"image/svg+xml": "<svg/>", "text/plain": "<Figure size 640x480 with 1 Axes>"}
    assert translator.iopub(message("display_data", "m1", data=svg, metadata={})) == [
        CellOutput("cell-1", "<Figure size 640x480 with 1 Axes>\n")
    ]
    assert translator.iopub(message("display_data", "m1", data={"text/html": "<img src='x'>"}, metadata={})) == []
