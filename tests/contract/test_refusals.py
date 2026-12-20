"""拒收的话：守卫说的原话认得回它的代码，日志照代码记（:ref:`日志：发生过什么，写给看守的人与复盘的人`）。"""

from loommux.contract import refusals


def test_a_refusal_said_by_the_guard_is_heard_back_with_its_code() -> None:
    for code in ("starting", "restarting", "stopping", "dead", "failed"):
        assert refusals.refused(refusals.refusal(code)) == {"reason": code}
    # 忙着的那一格写成页上的坐标，中间有空格；还没有格子号时是票号。
    for where in ("In [3]", "cell-3"):
        assert refusals.refused(refusals.refusal("busy", busy_with=where)) == {"reason": "busy", "busy_with": where}
    assert refusals.refused(refusals.refusal("glance_busy", busy_with="look-2")) == {"reason": "glance_busy", "busy_with": "look-2"}
    # 别的守卫说的话没有代码：记成没有 reason 的 refused。
    assert refusals.refused("没有正在执行的格子") == {}
