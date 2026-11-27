"""格子头：语法、kernel 里的转换（docs/reference/spec.rst 的“格子头”）。"""

import pytest

from kernel_wait import header
from kernel_wait.header import Header, HeaderError


def test_a_cell_without_a_header_says_nothing() -> None:
    assert header.read("print(1)") == Header()
    assert header.read("") == Header()
    # %%kernel_wait? 是 IPython 对这个魔法的求助，不是格子头。
    assert header.read("%%kernel_wait?") == Header()


def test_a_header_says_each_option_and_repeats_watch() -> None:
    said = header.read("%%kernel_wait --full-output --wait 900 --silence 120 --watch test --watch lint\nwatches.start(...)")
    assert said == Header(full_output=True, wait=900.0, silence=120.0, watches=("test", "lint"))
    assert header.read("%%kernel_wait\nprint(1)") == Header()


def test_a_header_after_blank_lines_or_indent_is_still_the_first_line() -> None:
    # IPython 认 cell magic 时先去掉开头的空行与缩进：对两个读者要么都是格子头，要么都不是。
    assert header.read("\n\n%%kernel_wait --full-output\nprint(1)").full_output is True
    assert header.read("  %%kernel_wait --full-output\n  print(1)").full_output is True
    # 缩进只在整格一样时才去掉；格子头缩进、正文不缩进时 IPython 也不把它当 cell magic。
    assert header.read("  %%kernel_wait --full-output\nprint(1)") == Header()
    assert header.read("print(1)\n%%kernel_wait --full-output") == Header()


@pytest.mark.parametrize(
    ("line", "problem"),
    [
        ("%%kernel_wait --wai 5", "--wai"),  # 不认缩写
        ("%%kernel_wait --wait 0", "正的秒数"),
        ("%%kernel_wait --silence -1", "正的秒数"),
        ("%%kernel_wait --wait nan", "正的秒数"),
        ("%%kernel_wait full-output", "full-output"),  # 不收位置参数
        ("%%kernel_wait --kernel build", "--kernel"),
        ("%%kernel_wait --watch", "--watch"),
        ("%%kernel_wait --watch 'unclosed", "quotation"),
    ],
)
def test_a_header_that_does_not_parse_says_where(line: str, problem: str) -> None:
    with pytest.raises(HeaderError, match=problem):
        header.read(line + "\nprint(1)")


def test_a_look_does_not_take_watch() -> None:
    assert header.read_look("%%kernel_wait --full-output\nx").full_output is True
    with pytest.raises(HeaderError, match="--watch"):
        header.read_look("%%kernel_wait --watch test\nx")


def test_the_kernel_dissolves_the_header_into_a_blank_line() -> None:
    lines = ["%%kernel_wait --watch test\n", "await job()\n"]
    # 换成空行：回溯的行号仍按写下的格子数。
    assert header.dissolve(lines) == ["\n", "await job()\n"]
    # IPython 可能把同一格转换不止一次：再转换一遍不变。
    assert header.dissolve(header.dissolve(lines)) == ["\n", "await job()\n"]


def test_a_cell_magic_after_the_header_starts_the_cell() -> None:
    # %%bash 要在第一行才认得。
    assert header.dissolve(["%%kernel_wait --wait 60\n", "%%bash\n", "echo hi\n"]) == ["%%bash\n", "echo hi\n"]


@pytest.mark.parametrize(
    "lines",
    [
        ["print(1)\n"],
        [],
        ["%%kernel_wait --wai 5\n", "print(1)\n"],  # 语法不对：留给同名的魔法报错
        ["%%kernel_wait\n", "%%kernel_wait --wait 5\n", "print(1)\n"],  # 两行格子头
        ["%%bash\n", "echo hi\n"],
    ],
)
def test_anything_else_is_left_as_it_is(lines: list[str]) -> None:
    assert header.dissolve(lines) == lines
