"""Linux 的设施（``platforms/linux/keeper.py``）：按号发信号的出口拒收不指一个进程的号。

macOS 的 ``interrupt``、``kill`` 直接引用这一份。
"""

import os
from collections.abc import Callable

import pytest

from loommux.platforms.linux import keeper


@pytest.mark.parametrize("send", [keeper.interrupt, keeper.kill])
@pytest.mark.parametrize("number", [0, 1, -1])
def test_signalling_one_process_refuses_the_numbers_that_name_a_group_or_init(
    send: Callable[[int], None], number: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    # 发信号的那一层换成只记录：拆掉拒收看它红时，信号也只进这张单子（docs/explanation/testing.rst 的“会收进程的代码怎样测”）。
    sent: list[tuple[int, int]] = []
    monkeypatch.setattr(os, "kill", lambda pid, sig: sent.append((pid, sig)))
    with pytest.raises(ValueError, match="0 是守护者自己整组，负数是一整组或所有人，1 是 init"):
        send(number)
    assert sent == []
