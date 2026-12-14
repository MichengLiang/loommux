"""拒收的话：守卫说的原话认得回它的代码，日志照代码记（:doc:`/explanation/logs`）。"""

from loommux.contract import refusals


def test_a_refusal_said_by_the_guard_is_heard_back_with_its_code() -> None:
    for code in ("starting", "restarting", "stopping", "dead", "failed"):
        assert refusals.refused(refusals.refusal(code)) == {"reason": code}
    assert refusals.refused(refusals.refusal("busy", busy_with="cell-3")) == {"reason": "busy", "busy_with": "cell-3"}
    assert refusals.refused(refusals.refusal("glance_busy", busy_with="look-2")) == {"reason": "glance_busy", "busy_with": "look-2"}
    # 别的守卫说的话没有代码：记成没有 reason 的 refused。
    assert refusals.refused("没有正在执行的格子") == {}
