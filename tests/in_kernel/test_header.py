"""kernel 里怎样化掉格子头：换成一个空行，行号不变，下一行的 cell magic 照常开头（:ref:`loommux 规格::格子头`）。

语法在 ``tests/contract/test_header.py``。
"""

import pytest

from loommux.in_kernel import header as kernel_header


def test_the_kernel_dissolves_the_header_into_a_blank_line() -> None:
    lines = ["%%loommux --watch test\n", "await job()\n"]
    # 换成空行：回溯的行号仍按写下的格子数。
    assert kernel_header.dissolve(lines) == ["\n", "await job()\n"]
    # IPython 可能把同一格转换不止一次：再转换一遍不变。
    assert kernel_header.dissolve(kernel_header.dissolve(lines)) == ["\n", "await job()\n"]


def test_a_cell_magic_after_the_header_starts_the_cell() -> None:
    # %%bash 要在第一行才认得。
    assert kernel_header.dissolve(["%%loommux --done-within 60\n", "%%bash\n", "echo hi\n"]) == ["%%bash\n", "echo hi\n"]


@pytest.mark.parametrize(
    "lines",
    [
        ["print(1)\n"],
        [],
        ["%%loommux --wai 5\n", "print(1)\n"],  # 语法不对：留给同名的魔法报错
        ["%%loommux\n", "%%loommux --done-within 5\n", "print(1)\n"],  # 两行格子头
        ["%%bash\n", "echo hi\n"],
    ],
)
def test_anything_else_is_left_as_it_is(lines: list[str]) -> None:
    assert kernel_header.dissolve(lines) == lines
