"""格子头：语法、kernel 里的转换（:ref:`loommux 规格::格子头`）。"""

import inspect
import shlex
from typing import Any

import pytest

from loommux.contract import header
from loommux.contract.header import Header, HeaderError
from loommux.in_kernel import header as kernel_header
from loommux.observer import waiting


def test_a_cell_without_a_header_says_nothing() -> None:
    assert header.read("print(1)") == Header()
    assert header.read("") == Header()
    # %%loommux? 是 IPython 对这个魔法的求助，不是格子头。
    assert header.read("%%loommux?") == Header()


def test_a_header_says_each_option_and_repeats_watch() -> None:
    said = header.read("%%loommux --full-output --wait 900 --silence 120 --watch test --watch lint\nwatches.start(...)")
    assert said == Header(full_output=True, wait=900.0, silence=120.0, watches=("test", "lint"))
    assert header.read("%%loommux\nprint(1)") == Header()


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
        ("%%loommux --wait 0", "正的秒数"),
        ("%%loommux --silence -1", "正的秒数"),
        ("%%loommux --wait nan", "正的秒数"),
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
    assert header.read("%%loommux --kernel 7/2 --wait 5\nx") == Header(kernel="7/2", wait=5.0)
    # 指的是同一台，或格子头没说：没有两个说法。
    header.same_kernel(Header(kernel="7/2"), "7/2", named_by="KERNEL ")
    header.same_kernel(Header(), "7/2", named_by="KERNEL ")
    with pytest.raises(ValueError, match="--kernel 写的是 7，KERNEL 是 7/2：两处指的不是同一台"):
        header.same_kernel(Header(kernel="7"), "7/2", named_by="KERNEL ")


def test_the_command_line_hands_its_options_to_the_same_grammar() -> None:
    assert header.parse(["--watch", "test", "--wait", "600"]) == Header(wait=600.0, watches=("test",))
    assert header.parse([], "wait") == Header()
    with pytest.raises(HeaderError, match="--wai"):
        header.parse(["--wai", "6"])
    with pytest.raises(HeaderError, match="wait 不认 --full-output"):
        header.parse(["--full-output"], "wait")
    with pytest.raises(HeaderError, match="一眼不认 --watch"):
        header.parse(["--watch", "test"], "look")


def test_each_reader_is_told_the_options_it_takes() -> None:
    every = header.options_help()
    assert all(flag in every for flag in ("--full-output", "--wait SECONDS", "--silence SECONDS", "--watch NAME"))
    assert "--watch" not in header.options_help("look")
    assert "--full-output" not in header.options_help("wait")
    # 格子头的求助读的是同一张表。
    assert every in header.HELP


@pytest.mark.parametrize(
    ("arguments", "line"),
    [
        ({"source": "1", "full_output": True, "timeout": 30, "silence": 12.5}, "--full-output --wait 30 --silence 12.5"),
        ({"kernel": "7/2", "watches": ["test", "my job"]}, "--kernel 7/2 --watch test --watch 'my job'"),
        # 选项自己的名字也认；点名一个监视时没写成列表，一样看得懂。
        ({"wait": 5, "watch": "test"}, "--wait 5 --watch test"),
        # 说的就是默认的不用写；0 不是默认，照抄，由解析去拒。
        ({"full_output": False, "kernel": None, "watches": [], "timeout": 0}, "--wait 0"),
        ({"full_output": False, "timeout": None}, ""),
        ({"source": "1", "odd": 1}, None),
    ],
)
def test_what_was_said_as_arguments_is_written_as_options(arguments: dict[str, object], line: str | None) -> None:
    options = header.options_for(arguments, "cell")
    assert (None if options is None else shlex.join(options)) == line


def test_the_options_written_for_arguments_read_back_as_what_was_said() -> None:
    said: dict[str, Any] = {"kernel": "7/2", "full_output": True, "timeout": 30, "silence": 5, "watches": ["a b", "c"]}
    # 参数名就是 loommux.cell 的那几个，另加 MCP 的 wait 也收的 kernel：函数改了名，这里对不上。
    assert set(said) - {"kernel"} == set(inspect.signature(waiting.cell).parameters) - {"handle", "source"}
    options = header.options_for(said, "cell")
    assert options is not None and header.read(f"%%loommux {shlex.join(options)}\nx") == Header("7/2", True, 30.0, 5.0, ("a b", "c"))
    with pytest.raises(HeaderError, match="一眼不认 --watch"):
        header.options_for({"watches": ["test"]}, "look")


def test_the_kernel_dissolves_the_header_into_a_blank_line() -> None:
    lines = ["%%loommux --watch test\n", "await job()\n"]
    # 换成空行：回溯的行号仍按写下的格子数。
    assert kernel_header.dissolve(lines) == ["\n", "await job()\n"]
    # IPython 可能把同一格转换不止一次：再转换一遍不变。
    assert kernel_header.dissolve(kernel_header.dissolve(lines)) == ["\n", "await job()\n"]


def test_a_cell_magic_after_the_header_starts_the_cell() -> None:
    # %%bash 要在第一行才认得。
    assert kernel_header.dissolve(["%%loommux --wait 60\n", "%%bash\n", "echo hi\n"]) == ["%%bash\n", "echo hi\n"]


@pytest.mark.parametrize(
    "lines",
    [
        ["print(1)\n"],
        [],
        ["%%loommux --wai 5\n", "print(1)\n"],  # 语法不对：留给同名的魔法报错
        ["%%loommux\n", "%%loommux --wait 5\n", "print(1)\n"],  # 两行格子头
        ["%%bash\n", "echo hi\n"],
    ],
)
def test_anything_else_is_left_as_it_is(lines: list[str]) -> None:
    assert kernel_header.dissolve(lines) == lines
