"""醒来那一页替监视亮的灯、送的信：过了约定还在跑的亮 ``⏰``，自己结束的以 ``📬`` 送一次。

见 :ref:`约定与安灯：活过了等待的监视`。

证明的规格：:ref:`醒来那一页 <loommux 规格::醒来那一页>`。
"""

import copy
import re
from datetime import timedelta
from types import SimpleNamespace
from typing import Any, cast

from hypermorph import ObjectHandle
from states import ROWS, T0, kernel_state, watch, words

from loommux.contract import delivery
from loommux.observer import waiting
from loommux.observer.page import Wakeup


def andon(number: int = 2, **watches: dict[str, Any]) -> dict[str, Any]:
    """第 ``number`` 格刚跑完、没有输出的那一页的状态，带着这些监视。"""

    state = kernel_state(cell_status="ok", ticket=f"cell-{number}") | {"output": []}
    state["cell"]["number"] = number
    state["watches"] = watches
    return state


def page(state: dict[str, Any], seconds: float, **said: Any) -> list[str]:  # noqa: ANN401
    return repr(Wakeup("reached", state, at=T0 + timedelta(seconds=seconds), **said)).splitlines()


EPOCHS = "".join(f"epoch {i}\n" for i in range(9))


def test_a_watch_past_its_time_lights_on_every_page_until_someone_handles_it() -> None:
    pending = watch(ticket="cell-1", output=EPOCHS) | {"kind": "plain", "remind": T0, "started": T0}
    assert page(andon(train=pending), 30, ticket="cell-2") == [
        "Out[2]",
        "<notice>",
        "⏰ watch train · 30.0 s · 待处理:",
        *(f"epoch {i}" for i in range(4, 9)),
        "</notice>",
    ]
    # wait 等来的那一页（只画点名的监视）也亮：画页面的人顺带看一眼本子。
    state = andon(train=pending, test=watch("ok", ticket="cell-2", output="3 passed\n"))
    drawn = page(state, 30, watches=("test",))
    assert "⏰ watch train · 30.0 s · 待处理:" in drawn and drawn[-1] == "</notice>", drawn


def test_a_watch_does_not_light_before_its_time_nor_where_it_is_already_drawn_nor_on_the_page_of_its_cell() -> None:
    later = watch(ticket="cell-1", output=EPOCHS) | {"kind": "appointment", "remind": T0 + timedelta(seconds=90), "started": T0}
    assert page(andon(later=later), 30, ticket="cell-2") == ["Out[2]"]
    due = later | {"remind": T0}
    # 点名等它的那一页本来就画它；登记它的那一格的那一页刚把它交出去。
    assert "⏰" not in "\n".join(page(andon(later=due), 30, watches=("later",)))
    assert page(andon(1, later=due), 30, ticket="cell-1") == ["Out[1]"]
    # 服务不会成为待处理，已经结束的也不会：它的结局由信来说。
    assert page(andon(web=due | {"kind": "service"}), 30, ticket="cell-2") == ["Out[2]"]
    assert page(andon(done=due | {"status": "cancelled"}), 30, ticket="cell-2") == ["Out[2]"]


def test_a_watch_lights_from_the_very_moment_it_was_kept_for_and_each_one_has_its_own_lamp() -> None:
    due = watch(ticket="cell-1") | {"kind": "appointment", "remind": T0 + timedelta(seconds=30), "started": T0}
    state = andon(a=due, b=due)
    assert page(state, 29.9, ticket="cell-2") == ["Out[2]"]
    assert page(state, 30, ticket="cell-2") == [
        "Out[2]",
        "<notice>",
        "⏰ watch a · 30.0 s · 待处理",
        "⏰ watch b · 30.0 s · 待处理",
        "</notice>",
    ]


def test_a_watch_does_not_light_on_the_page_of_the_cell_that_moved_it_nor_once_its_cancel_was_asked_for() -> None:
    # 那一格刚把它交代过：改约它的那一页不亮，下一页照常亮；取消从请求那一刻起就算处理过（2026-12-03 走一遍实测）。
    due = watch(ticket="cell-1", output=EPOCHS) | {"kind": "appointment", "remind": T0, "started": T0, "reminded_by": "cell-2"}
    assert page(andon(train=due), 30, ticket="cell-2") == ["Out[2]"]
    assert "⏰ watch train" in "\n".join(page(andon(3, train=due), 30, ticket="cell-3"))
    asked = due | {"reminded_by": None, "cancelling": True}
    assert page(andon(3, train=asked), 30, ticket="cell-3") == ["Out[3]"]


def test_a_watch_that_ended_by_itself_is_delivered_once_as_a_letter_on_the_page_of_its_cell() -> None:
    ended = {"started": T0, "finished": T0 + timedelta(seconds=70), "kind": "appointment"}
    state = andon(
        check=watch("ok", ticket="cell-1", output="FAILED test_a\n1 failed\n") | ended | {"belongs": "cell-2"},
        boom=watch("error", ticket="cell-1", output="Traceback\n") | ended | {"belongs": "cell-2", "error": "RuntimeError: x"},
        gone=watch("cancelled", ticket="cell-1") | ended | {"belongs": "cell-2"},
        old=watch("ok", ticket="cell-1", output="stale\n") | ended | {"belongs": "cell-1"},
    )
    state["notices"] = words("· 体征｜平静")
    assert page(state, 80, ticket="cell-2") == [
        "Out[2]",
        "<notice>",
        "· 体征｜平静",
        "📬 watch check · 70.0 s:",
        "FAILED test_a",
        "1 failed",
        "📬 watch boom · 70.0 s:",
        "Traceback",
        "</notice>",
    ]
    # 这一页已经画了它（这一格登记、点名等它）：信不再送一次。
    drawn = page(state | {"watches": {"check": state["watches"]["check"] | {"ticket": "cell-2"}}}, 80, ticket="cell-2", watches=("check",))
    assert "📬" not in "\n".join(drawn)
    # 等它的那次调用已经画过它（守护者记着送到了）：同样不送。
    seen = state | {"watches": {"check": state["watches"]["check"] | {"delivered": True}}}
    assert "📬" not in "\n".join(page(seen, 80, ticket="cell-2"))


def test_a_letter_over_the_limit_is_delivered_as_the_prompt_of_its_watch() -> None:
    ended = {"started": T0, "finished": T0 + timedelta(seconds=5), "kind": "appointment", "belongs": "cell-2"}
    state = andon(check=watch("ok", ticket="cell-1", output=ROWS) | ended)
    assert page(state, 80, ticket="cell-2")[2:-1] == ["📬 watch check · 5.0 s:", *delivery.omitted_watch(ROWS, "check").splitlines()]


def _drawn_twice() -> dict[str, Any]:
    """第 2 格登记了 test、点名等它；它跑着时 short 自己结束了，结局归它。"""

    ended = {"started": T0, "finished": T0 + timedelta(seconds=1), "kind": "appointment"}
    return andon(
        short=watch("ok", ticket="cell-2", output="done\n") | ended | {"belongs": "cell-2"},
        test=watch("ok", ticket="cell-2", output="3 passed\n") | ended,
    )


def test_a_page_names_the_endings_it_drew_named_or_as_letters() -> None:
    state = _drawn_twice()
    assert Wakeup("reached", state, ticket="cell-2", watches=("test",)).endings == ["test", "short"]
    # 守护者已经记着送到了的不再报。
    seen = state | {"watches": {name: w | {"delivered": True} for name, w in state["watches"].items()}}
    assert Wakeup("reached", seen, ticket="cell-2", watches=("test",)).endings == []
    # 只画监视的那一页（wait 点名）、一眼的那一页、画取回的那一格的那一页上没有信。
    assert Wakeup("reached", state, watches=("test",)).endings == ["test"]
    assert Wakeup("reached", state, slot="glance").endings == []
    assert Wakeup("reached", state, ticket="cell-1").endings == []


def test_a_named_watch_the_cell_did_not_register_is_not_drawn_so_its_letter_and_lamp_stay() -> None:
    # 格子头点名了别的格子登记的监视：那一页只写一行“这一格没有登记它”，没画它的那一段，信与 ⏰ 照旧。改之前按“点名了”
    # 算画过：信被压掉、也不报，再交一格它就随监视退场了（2026-12-12 审读）。
    ended = {"started": T0, "finished": T0 + timedelta(seconds=5), "kind": "plain"}
    state = andon(
        x=watch("ok", ticket="cell-1", output="done\n") | ended | {"belongs": "cell-2"},
        train=watch(ticket="cell-1", output="epoch 1\n") | {"kind": "appointment", "remind": T0, "started": T0},
    )
    woke = Wakeup("reached", state, ticket="cell-2", watches=("x", "train"), at=T0 + timedelta(seconds=30))
    lines = repr(woke).splitlines()
    assert "watch x · 这一格没有登记它" in lines and "📬 watch x · 5.0 s:" in lines
    assert "⏰ watch train · 30.0 s · 待处理:" in lines
    assert woke.endings == ["x"]


_HEAD = re.compile(r"^(?:📬 )?watch (\S+?)(?::| ·)")


def test_the_endings_a_page_reports_are_exactly_the_endings_it_drew() -> None:
    # 报送到的与画出来的是同一件事：每一种页面上，endings 等于这一页画成一段、结局是 ok 或 error、还没送到的那些监视。
    ended = {"started": T0, "finished": T0 + timedelta(seconds=1), "kind": "appointment"}
    state = andon(
        test=watch("ok", ticket="cell-2", output="3 passed\n") | ended,
        short=watch("ok", ticket="cell-2", output="done\n") | ended | {"belongs": "cell-2"},
        x=watch("error", ticket="cell-1", output="Traceback\n") | ended | {"belongs": "cell-2"},
        seen=watch("ok", ticket="cell-2", output="old\n") | ended | {"belongs": "cell-2", "delivered": True},
        gone=watch("cancelled", ticket="cell-2") | ended | {"belongs": "cell-2"},
        busy=watch(ticket="cell-2", output="epoch 1\n") | {"kind": "plain", "started": T0},
    )
    pages = [
        Wakeup("reached", state, ticket="cell-2", watches=("test", "x", "busy")),
        Wakeup("overdue", state, ticket="cell-2"),
        Wakeup("reached", state, watches=("test", "gone", "seen")),
        Wakeup("reached", state, slot="glance"),
        Wakeup("reached", state, ticket="cell-1", watches=("test",)),
        Wakeup("ended", state, ticket="cell-2", watches=("test",)),
    ]
    for woke in pages:
        lines = repr(woke).splitlines()
        heads = [match[1] for line in lines if "这一格没有登记它" not in line and (match := _HEAD.match(line))]
        drawn = [
            name for name in heads if state["watches"][name]["status"] in ("ok", "error") and not state["watches"][name].get("delivered")
        ]
        assert sorted(woke.endings) == sorted(drawn), (woke, lines)


async def test_a_letter_reported_once_is_not_sent_again_when_its_cell_wakes_again() -> None:
    # 同一格先闹钟醒、再 wait 到跑完：改之前两页都送同一封信（2026-12-11 实测）。第一页画完报给守护者，第二页不再送。
    # 守护者那一份状态；每一页拿的是醒来那一刻的快照。
    kept = _drawn_twice()
    reported: list[list[str]] = []

    async def delivered(names: list[str], heard: int) -> None:
        assert heard == 0
        reported.append(names)
        for name in names:
            kept["watches"][name]["delivered"] = True

    handle = cast(ObjectHandle[Any], SimpleNamespace(delivered=delivered))
    first = await waiting._delivered(handle, Wakeup("overdue", copy.deepcopy(kept), ticket="cell-2"))
    assert "📬 watch short" in repr(first)
    assert reported == [["short"]]
    second = await waiting._delivered(handle, Wakeup("reached", copy.deepcopy(kept), ticket="cell-2"))
    assert "📬" not in repr(second) and reported == [["short"]]


def test_every_twentieth_cell_lists_the_services_still_running() -> None:
    services = {
        "web": watch(ticket="cell-3") | {"kind": "service", "started": T0},
        "api": watch(ticket="cell-4") | {"kind": "service", "started": T0 + timedelta(seconds=600)},
        "dead": watch("error", ticket="cell-4") | {"kind": "service", "started": T0, "belongs": "cell-9"},
    }
    assert page(andon(20, **services), 7200, ticket="cell-20")[-3:] == [
        "<notice>",
        "· 服务｜watch web 跑了 7200.0 s · watch api 跑了 6600.0 s",
        "</notice>",
    ]
    assert page(andon(19, **services), 7200, ticket="cell-19") == ["Out[19]"]
    # 别的监视夹在中间不挡住后面的服务；没有在跑的服务时不写这一行。
    mixed = {"w": watch(ticket="cell-20"), "web": services["web"]}
    assert "· 服务｜watch web 跑了 7200.0 s" in page(andon(20, **mixed), 7200, ticket="cell-20")
    assert page(andon(20, dead=services["dead"]), 7200, ticket="cell-20") == ["Out[20]"]
