"""唤醒的条件：什么算等到了，哪一部分算动静。都是状态的纯函数（:ref:`loommux 规格::观察者的等`）。

见 :ref:`等待属于观察者`。
"""

from datetime import UTC, datetime, timedelta

import pytest
from states import kernel_state, watch, words

from loommux.contract import segments
from loommux.observer import conditions


def test_a_condition_reads_the_output_as_the_terminal_shows_it() -> None:
    figure = segments.Display(data={"image/png": "iVBOR", "text/plain": "<Figure>"})
    parts: list[segments.Segment] = ["epoch 1\n", figure, "done\n"]
    assert conditions.as_text(parts) == segments.terminal(parts) == "epoch 1\n<Figure>\ndone\n"


def test_is_idle() -> None:
    assert conditions.is_idle(kernel_state(status="idle"))
    assert not conditions.is_idle(kernel_state(status="busy"))


def test_cell_finished_when_it_ends_or_a_later_cell_took_the_slot() -> None:
    finished = conditions.cell_finished("cell-1")
    assert not finished(kernel_state(cell_status="queued"))
    assert not finished(kernel_state(cell_status="running"))
    assert finished(kernel_state(cell_status="error"))
    assert finished(kernel_state(cell_status="lost"))
    assert finished(kernel_state(ticket="cell-2", cell_status="running"))


def test_watch_finished_once_registered_and_no_longer_running() -> None:
    finished = conditions.watch_finished("test")
    assert not finished(kernel_state())
    assert not finished(kernel_state(watches={"test": {"status": "running", "output": [], "error": None}}))
    assert finished(kernel_state(watches={"test": {"status": "cancelled", "output": [], "error": None}}))


def test_cell_settled_without_naming_waits_for_the_watches_the_cell_registered() -> None:
    settled = conditions.cell_settled("cell-1")
    assert not settled(kernel_state(cell_status="running"))
    assert settled(kernel_state(cell_status="ok"))
    assert settled(kernel_state(ticket="cell-2", cell_status="running"))
    # 不写 --watch：这一格登记的，就是它要等的。
    assert not settled(kernel_state(cell_status="ok", watches={"test": watch()}))
    assert settled(kernel_state(cell_status="ok", watches={"test": watch("ok")}))
    assert settled(kernel_state(cell_status="ok", watches={"a": watch(), "b": watch("cancelled")}))
    assert not settled(kernel_state(ticket="cell-2", watches={"test": watch()}))
    # 别的格子登记的不算：还在跑的不拖住这一格，早已结束的不一提交就把人叫醒。
    assert settled(kernel_state(cell_status="ok", watches={"other": watch(ticket="cell-0")}))
    assert not settled(kernel_state(cell_status="running", watches={"old": watch("ok", ticket="cell-0")}))


def test_cell_settled_waits_for_a_watch_the_cell_registered() -> None:
    settled = conditions.cell_settled("cell-1", ("test",))
    assert not settled(kernel_state(cell_status="running"))
    # 这一格登记完就结束了：它登记的监视还在跑，接着等。
    assert not settled(kernel_state(cell_status="ok", watches={"test": watch()}))
    assert settled(kernel_state(cell_status="ok", watches={"test": watch("ok")}))
    # 监视先于这一格结束也醒：wait -n。
    assert settled(kernel_state(cell_status="running", watches={"test": watch("error")}))


def test_cell_settled_wakes_when_the_cell_failed_or_did_not_register_the_watch() -> None:
    settled = conditions.cell_settled("cell-1", ("test",))
    assert settled(kernel_state(cell_status="error"))
    assert settled(kernel_state(cell_status="ok"))
    # 名字下是别的格子登记的旧监视：它早已结束，不能一提交就把人叫醒；这一格结束而没有登记新的，醒。
    old = {"test": watch("ok", ticket="cell-0")}
    assert not settled(kernel_state(cell_status="running", watches=old))
    assert settled(kernel_state(cell_status="ok", watches=old))


@pytest.mark.parametrize("ended", ["error", "aborted", "lost"])
def test_cell_settled_wakes_when_the_cell_failed_though_a_watch_it_registered_is_still_running(ended: str) -> None:
    # 出错的一格当场要有人看：它登记好的监视也许还要跑很久，不陪着等。
    running = {"test": watch()}
    assert not conditions.cell_settled("cell-1")(kernel_state(cell_status="ok", watches=running))
    assert conditions.cell_settled("cell-1")(kernel_state(cell_status=ended, watches=running))
    assert conditions.cell_settled("cell-1", ("test",))(kernel_state(cell_status=ended, watches=running))


def test_cell_settled_on_several_watches_wakes_on_the_first_to_end() -> None:
    settled = conditions.cell_settled("cell-1", ("a", "b"))
    assert not settled(kernel_state(cell_status="ok", watches={"a": watch(), "b": watch()}))
    assert settled(kernel_state(cell_status="ok", watches={"a": watch(), "b": watch("cancelled")}))
    assert settled(kernel_state(cell_status="ok", watches={"a": watch()}))


def test_cell_settled_after_being_overtaken_looks_at_the_watches() -> None:
    settled = conditions.cell_settled("cell-1", ("test",))
    assert not settled(kernel_state(ticket="cell-2", watches={"test": watch()}))
    assert settled(kernel_state(ticket="cell-2", watches={"test": watch("ok")}))
    assert settled(kernel_state(ticket="cell-2"))


def test_a_cell_does_not_wait_for_the_appointments_and_services_it_registered() -> None:
    # 登记它们就是说此刻不等（:ref:`约定与安灯：活过了等待的监视`）。
    settled = conditions.cell_settled("cell-1")
    kept = {"later": watch() | {"kind": "appointment"}, "web": watch() | {"kind": "service"}}
    assert settled(kernel_state(cell_status="ok", watches=kept))
    assert not settled(kernel_state(cell_status="ok", watches=kept | {"test": watch() | {"kind": "plain"}}))
    assert conditions.registered_by("cell-1", kernel_state(watches=kept | {"test": watch() | {"kind": "plain"}})) == ("test",)


def test_the_cell_part_is_the_slot_and_its_output_without_the_notices() -> None:
    state = kernel_state()
    talking = state | {
        "notices": words("⚠ 体征｜可用内存跌破 2G"),
        "watches": {"w": {"status": "running", "output": ["x"], "error": None}},
    }
    assert conditions.cell_part(talking) == conditions.cell_part(state)
    assert conditions.cell_part(state | {"output": ["a\nb\nc\n"]}) != conditions.cell_part(state)
    assert conditions.cell_part(kernel_state(cell_status="ok")) != conditions.cell_part(state)


def test_what_nobody_heard_calls_unless_it_said_it_does_not() -> None:
    # 归最近一格的与还在信箱里的都算；读到第几句以前的不算。
    state = kernel_state() | {
        "notices": words("读过的", "没读过、不叫", wakes=False),
        "mailbox": words("没读过、叫", first=3),
        "heard": 1,
    }
    assert [word["text"] for word in conditions.unheard(state)] == ["没读过、不叫", "没读过、叫"]
    assert conditions.calling(state)
    assert not conditions.calling(state | {"mailbox": []})
    assert not conditions.calling(state | {"heard": 3})
    # 还在启动、重启时先回来，格子也交不进去：不叫。话还没读过，等到它的那一页照样画。
    for starting in ("starting", "restarting"):
        assert not conditions.calling(state | {"status": starting}) and conditions.unheard(state | {"status": starting})


@pytest.mark.parametrize("notices", [{"节拍器": {"pid": 7}}, [{"id": "notice-1"}]])
def test_another_objects_notices_are_not_words(notices: object) -> None:
    # wait 等得了任何 Hypermorph 对象，别家的状态里也有叫 notices 的字段。
    assert conditions.unheard({"notices": notices}) == [] and not conditions.calling({"notices": notices})


def test_the_watch_part_is_that_watch_alone() -> None:
    part = conditions.watch_part("test")
    running = {"status": "running", "output": [], "error": None}
    assert part(kernel_state()) is None
    assert part(kernel_state(watches={"test": running})) == running
    other = kernel_state(watches={"test": running, "other": running | {"output": ["chatter"]}})
    assert part(other) == part(kernel_state(watches={"test": running}))


def test_the_parts_of_several_named_watches_move_when_any_of_them_does() -> None:
    # 点名等它们时，静默的闹钟看的是这几个：哪一个有了新输出都重拨，没点名的不算。
    parts = conditions.watch_parts(("a", "b"))
    before = kernel_state(watches={"a": watch(), "b": watch(), "c": watch()})
    for name, moved in (("a", True), ("b", True), ("c", False)):
        after = before | {"watches": before["watches"] | {name: watch(output="more\n")}}
        assert (parts(after) != parts(before)) is moved, name


def test_glance_finished_once_the_look_is_done_or_replaced() -> None:
    finished = conditions.glance_finished("look-2")
    look = {"ticket": "look-2", "number": None, "source": "x", "status": "running", "error": None, "full_output": False}
    assert not finished({"glance": look | {"status": "queued"}})
    assert not finished({"glance": look})
    assert finished({"glance": look | {"status": "ok"}})
    assert finished({"glance": look | {"ticket": "look-3"}})


def test_having_slept_is_not_a_movement() -> None:
    # 睡醒时守护者把睡了多久记到还在跑的几样上；它们自己一个字没说，安静照旧从上一次动静数起。
    state = kernel_state(cell_status="running", watches={"test": watch()}) | {
        "glance": {"ticket": "look-1", "asleep": 0.0},
        "glance_output": [],
    }
    slept = state | {name: state[name] | {"asleep": 5401.6} for name in ("cell", "glance")}
    slept["watches"] = {"test": state["watches"]["test"] | {"asleep": 5401.6}}
    for part in (conditions.cell_part, conditions.glance_part, conditions.watch_part("test")):
        assert part(slept) == part(state)


def test_the_glance_part_is_the_look_and_its_output() -> None:
    state = kernel_state() | {
        "glance": {"ticket": "look-1", "number": None, "source": "x", "status": "running", "error": None, "full_output": False},
        "glance_output": [],
    }
    assert conditions.glance_part(state | {"output": ["more\n"], "notices": words("n")}) == conditions.glance_part(state)
    assert conditions.glance_part(state | {"glance_output": ["42\n"]}) != conditions.glance_part(state)


def test_wait_on_the_main_shell_counts_a_cell_overtaken_as_finished() -> None:
    settled = conditions.main_shell_settled()
    assert not settled(kernel_state(cell_status="running"))
    # 记下的是第一帧上的那一格：槽位被后来的格子占了，它必然已经结束。
    assert settled(kernel_state(ticket="cell-2", cell_status="running"))
    assert conditions.main_shell_settled()(kernel_state(cell_status="ok"))
    assert conditions.main_shell_settled()({"status": "idle", "cell": None, "output": [], "watches": {}})


def test_wait_on_the_main_shell_waits_out_starting_and_restarting() -> None:
    for starting in ("starting", "restarting"):
        settled = conditions.main_shell_settled()
        assert not settled({"status": starting, "cell": None, "output": [], "watches": {}})
        assert settled({"status": "idle", "cell": None, "output": [], "watches": {}})
    # 没能启动、死掉也是离开了启动：没有可等的。
    assert conditions.main_shell_settled()({"status": "failed", "cell": None, "output": [], "watches": {}})


def test_wait_on_named_watches_wakes_on_the_first_to_end_or_when_there_is_nothing_to_wait_for() -> None:
    settled = conditions.watches_settled(("test", "lint"))
    assert not settled(kernel_state(cell_status="ok", watches={"test": watch(ticket="cell-0"), "lint": watch()}))
    # 不认登记它的格子：名字下的那一个结束就醒。
    assert settled(kernel_state(cell_status="ok", watches={"test": watch("ok", ticket="cell-0"), "lint": watch()}))
    # 名字下还没有监视：主壳上的格子还没开始或还在跑，它也许正要登记；主壳空了就没有可等的。
    assert not settled(kernel_state(cell_status="queued", watches={"test": watch()}))
    assert not settled(kernel_state(cell_status="running", watches={"test": watch()}))
    assert settled(kernel_state(cell_status="ok", watches={"test": watch()}))


T0 = datetime(2026, 12, 18, 12, tzinfo=UTC)
LATER = {"kind": "appointment", "remind": T0 + timedelta(seconds=60)}


def test_a_bare_wait_with_a_cell_running_waits_for_that_cell_as_before() -> None:
    continuing = conditions.Continuing(now=lambda: T0)
    assert not continuing.settled(kernel_state(cell_status="running", watches={"%3": watch(ticket="cell-0") | LATER}))
    assert continuing.watches == ()
    assert continuing.settled(kernel_state(cell_status="ok"))


def test_a_bare_wait_on_an_idle_main_shell_waits_for_what_the_last_page_left_running() -> None:
    # loommux#053：上一格放到后台的作业，不点名的 wait 原来一个都不等，当场醒来交回上一页。
    state = kernel_state(
        status="idle",
        cell_status="ok",
        watches={
            "%2": watch() | LATER,
            "train": watch(ticket="cell-0") | {"kind": "appointment", "remind": T0 + timedelta(hours=3)},
            "web": watch() | {"kind": "service"},
            "dropped": watch() | {"cancelling": True},
        },
    )
    continuing = conditions.Continuing(now=lambda: T0)
    assert not continuing.settled(state)
    # 早先约在三小时以后的训练不在里面：它一直打印，会把这一个卡住不出声盖住；服务与请求过取消的也不算。
    assert continuing.watches == ("%2",)
    assert continuing.settled(state | {"watches": state["watches"] | {"%2": watch("ok") | LATER}})


def test_a_bare_wait_also_takes_what_is_lit_from_earlier_cells() -> None:
    # 前一格前台没等完交出去的作业约在登记那一刻（remind=0），此刻亮着 ⏰：上一页上它就在。
    state = kernel_state(
        status="idle",
        cell_status="ok",
        watches={"%1": watch(ticket="cell-0") | {"kind": "appointment", "remind": T0}, "%2": watch() | LATER},
    )
    assert conditions.left_waiting(state, T0) == ("%1", "%2")


def test_a_bare_wait_takes_what_ended_before_anyone_heard_of_it() -> None:
    # 上一页写着它还在跑，它在两次调用之间结束了：结局还没画在哪一页上，就还没有着落（loommux#055）。
    unheard = {"belongs": None, "delivered": False}
    watches = {
        "heard": watch("ok") | unheard | {"delivered": True},
        "dropped": watch("cancelled") | unheard,
        "%1": watch("ok") | unheard,
        "boom": watch("error", ticket="cell-0") | unheard,
        "%2": watch() | LATER,
    }
    continuing = conditions.Continuing(now=lambda: T0)
    # 有一个已经结束，当场醒；还在跑的照旧算在里面，那一页一起画。
    assert continuing.settled(kernel_state(status="idle", cell_status="ok", watches=watches))
    assert continuing.watches == ("%1", "boom", "%2")


def test_a_bare_wait_falls_back_to_everything_still_running_when_the_last_page_left_nothing() -> None:
    # 放后台以后中间插了一格别的：最近一格什么也没登记，也没有亮着的；退回全部还在跑、不是服务的。
    state = kernel_state(
        status="idle",
        cell_status="ok",
        ticket="cell-2",
        watches={"%1": watch(ticket="cell-1") | LATER, "web": watch(ticket="cell-0") | {"kind": "service"}},
    )
    assert conditions.left_waiting(state, T0) == ("%1",)


def test_a_bare_wait_with_nothing_to_wait_for_wakes_at_once() -> None:
    continuing = conditions.Continuing(now=lambda: T0)
    assert continuing.settled(kernel_state(status="idle", cell_status="ok", watches={"web": watch() | {"kind": "service"}}))
    assert (continuing.ticket, continuing.watches) == (None, ())


def test_a_bare_wait_decides_once_the_kernel_is_up_and_then_listens_only_to_what_it_picked() -> None:
    continuing = conditions.Continuing(now=lambda: T0)
    assert not continuing.settled({"status": "starting", "cell": None, "output": [], "watches": {}})
    assert not continuing.decided
    state = kernel_state(
        status="idle", cell_status="ok", watches={"%2": watch() | LATER, "train": watch(ticket="cell-0", output="epoch 1\n") | LATER}
    )
    continuing.settled(state)
    assert continuing.watches == ("%2",)
    # 别的监视在打印不算动静：静默看的只是选进来的那几个。
    louder = state | {"watches": state["watches"] | {"train": watch(ticket="cell-0", output="epoch 2\n") | LATER}}
    assert continuing.part(louder) == continuing.part(state)
    assert continuing.part(state | {"watches": state["watches"] | {"%2": watch(output="tick\n") | LATER}}) != continuing.part(state)
