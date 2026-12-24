"""两个预估（``contract/estimates.py``）：没写时取什么，写没写怎样记着，安静那一道什么时候不听。

见 :ref:`预估写成对工作的断言`。等的一方照它怎样醒，在 ``tests/observer/test_waiting.py``。
"""

from loommux.contract import header
from loommux.contract.estimates import Estimates


def test_an_expectation_takes_the_argument_then_the_header_then_ten_seconds_and_remembers_which_were_written() -> None:
    said = header.Header(done_within=900, longest_quiet=None)
    assert Estimates.of(3, None, said) == Estimates(3, 10, frozenset({"done_within"}))
    assert Estimates.of(None, None, said) == Estimates(900, 10, frozenset({"done_within"}))
    # 没写的是默认的 10 秒，不是谁的预估：那一页不拿它对账。
    assert Estimates.of(None, None) == Estimates(10, 10, frozenset())


def test_quiet_is_heard_unless_it_was_written_no_shorter_than_done_within() -> None:
    assert Estimates.of(30, 8).hears_quiet
    assert not Estimates.of(30, 30).hears_quiet
    assert not Estimates.of(30, 45).hears_quiet
    # 只写了安静、恰好等于默认的 10 秒，也是写的人说的。
    assert not Estimates.of(None, 10).hears_quiet
    # 没写的 10 秒不是谁的判断：只写 done_within、两个都没写，照旧听。
    assert Estimates.of(30, None).hears_quiet
    assert Estimates.of(None, None).hears_quiet
