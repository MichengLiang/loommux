"""格子头的语法：哪些说法、写错了说在哪里、各个读者收哪几个（:ref:`loommux 规格::格子头`）。"""

import pytest

from loommux.contract import header
from loommux.contract.header import Header, HeaderError


def test_a_cell_without_a_header_says_nothing() -> None:
    assert header.read("print(1)") == Header()
    assert header.read("") == Header()
    # %%loommux? 是 IPython 对这个魔法的求助，不是格子头。
    assert header.read("%%loommux?") == Header()


def test_a_header_says_each_option_and_repeats_watch() -> None:
    said = header.read("%%loommux --full-output --done-within 900 --longest-quiet 120 --watch test --watch lint\nwatches.start(...)")
    assert said == Header(full_output=True, done_within=900.0, longest_quiet=120.0, watches=("test", "lint"))
    assert header.read("%%loommux\nprint(1)") == Header()
    # 正的秒数，不必满一秒。
    assert header.read("%%loommux --done-within 0.5\nx").done_within == 0.5


def test_a_header_after_blank_lines_or_indent_is_still_the_first_line() -> None:
    # IPython 认 cell magic 时先去掉开头的空行与缩进：对两个读者要么都是格子头，要么都不是。
    assert header.read("\n\n%%loommux --full-output\nprint(1)").full_output is True
    assert header.read("  %%loommux --full-output\n  print(1)").full_output is True
    # 缩进只在整格一样时才去掉；格子头缩进、正文不缩进时 IPython 也不把它当 cell magic。
    assert header.read("  %%loommux --full-output\nprint(1)") == Header()
    assert header.read("print(1)\n%%loommux --full-output") == Header()


@pytest.mark.parametrize(
    ("line", "problem"),
    [
        ("%%loommux --wai 5", "--wai"),  # 不认缩写
        ("%%loommux --done-within 0", "正的秒数"),
        ("%%loommux --longest-quiet -1", "正的秒数"),
        ("%%loommux --done-within nan", "正的秒数"),
        ("%%loommux full-output", "full-output"),  # 不收位置参数
        ("%%loommux --kernel", "--kernel"),  # 少了号
        ("%%loommux --kernel build", "'build' 不是 kernel 的号：kernel 用号寻址，写 7，组里的写 7/2"),
        ("%%loommux --kernel 0", "不是 kernel 的号"),  # 号从 1 发起
        ("%%loommux --kernel 7/", "不是 kernel 的号"),
        ("%%loommux --watch", "--watch"),
        ("%%loommux --watch 'unclosed", "quotation"),
    ],
)
def test_a_header_that_does_not_parse_says_where(line: str, problem: str) -> None:
    with pytest.raises(HeaderError, match=problem):
        header.read(line + "\nprint(1)")


def test_a_look_does_not_take_watch() -> None:
    assert header.read("%%loommux --full-output\nx", "look").full_output is True
    with pytest.raises(HeaderError, match="--watch"):
        header.read("%%loommux --watch test\nx", "look")


def test_every_reader_takes_kernel_and_a_kernel_given_elsewhere_must_be_the_same_one() -> None:
    for reader in ("cell", "look", "wait"):
        assert header.parse(["--kernel", "7/2"], reader) == Header(kernel="7/2")
    assert header.read("%%loommux --kernel 7/2 --done-within 5\nx") == Header(kernel="7/2", done_within=5.0)
    # 指的是同一台，或格子头没说：没有两个说法。
    header.same_kernel(Header(kernel="7/2"), "7/2", named_by="KERNEL ")
    header.same_kernel(Header(), "7/2", named_by="KERNEL ")
    with pytest.raises(ValueError, match="--kernel 写的是 7，KERNEL 是 7/2：两处指的不是同一台"):
        header.same_kernel(Header(kernel="7"), "7/2", named_by="KERNEL ")


def test_the_command_line_hands_its_options_to_the_same_grammar() -> None:
    assert header.parse(["--watch", "test", "--done-within", "600"]) == Header(done_within=600.0, watches=("test",))
    assert header.parse([], "wait") == Header()
    with pytest.raises(HeaderError, match="--wai"):
        header.parse(["--wai", "6"])
    with pytest.raises(HeaderError, match="wait 不认 --full-output"):
        header.parse(["--full-output"], "wait")
    with pytest.raises(HeaderError, match="一眼不认 --watch"):
        header.parse(["--watch", "test"], "look")


def test_each_reader_is_told_the_options_it_takes() -> None:
    every = header.options_help()
    assert all(flag in every for flag in ("--full-output", "--done-within SECONDS", "--longest-quiet SECONDS", "--watch NAME"))
    assert "--watch" not in header.options_help("look")
    assert "--full-output" not in header.options_help("wait")
    # 跳过它不认的那一个，后面的照写。
    assert "--longest-quiet SECONDS" in header.options_help("wait")
    assert header.usage() == "[--kernel KERNEL] [--full-output] [--done-within SECONDS] [--longest-quiet SECONDS] [--watch NAME]..."
    assert header.usage("wait") == "[--kernel KERNEL] [--done-within SECONDS] [--longest-quiet SECONDS] [--watch NAME]..."
    # 格子头的求助读的是同一张表。
    assert every in header.HELP
