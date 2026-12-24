"""kernel 的号怎样写（``contract/names.py``）：组里的号是父号接上它在父号名下的序数（:ref:`号与描述：号不变，描述可改`）。

守护者怎样照它发号、一组怎样一起走，在 ``tests/keeper/test_groups.py``。
"""

from loommux.contract import names


def test_a_number_is_its_parents_number_and_its_own_place_under_it() -> None:
    assert [names.child_of(None, 7), names.child_of("7", 2), names.child_of("7/2", 1)] == ["7", "7/2", "7/2/1"]
    assert [names.parent_of(kernel) for kernel in ("7", "7/2", "7/2/1")] == [None, "7", "7/2"]
