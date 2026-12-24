"""heredoc：``f(<<PATCH)`` 把下面一段文字原样当作一个 ``str``。

设计见 :ref:`heredoc：一段原样的文字当作一个值`。前半在进程里走 IPython 整条转换链，后半起真实的守护者与 kernel。

证明的规格：:ref:`loommux 规格::kernel 里`。
"""

import ast
from typing import Any

import pytest
from becoming import becomes
from IPython.core.inputtransformer2 import TransformerManager
from keepers import DaemonFactory

import loommux
from loommux.in_kernel.header import dissolve
from loommux.in_kernel.prelude.heredoc import Bodies, Fill, Transform


class Kernel:
    """kernel 里与写法有关的那一段：同样次序的输入转换，同样的 AST 变换，再执行。"""

    def __init__(self) -> None:
        bodies = Bodies()
        self._manager = TransformerManager()
        self._manager.cleanup_transforms = [Transform(bodies), *self._manager.cleanup_transforms[:2], dissolve]
        self._fill = Fill(bodies)

    def source(self, cell: str) -> str:
        return self._manager.transform_cell(cell)

    def run(self, cell: str) -> dict[str, Any]:
        tree = ast.fix_missing_locations(self._fill.visit(ast.parse(self.source(cell))))
        names: dict[str, Any] = {"echo": lambda *texts, **options: (*texts, *options.items())}
        exec(compile(tree, "<cell>", "exec"), names)
        return names


@pytest.fixture
def kernel() -> Kernel:
    return Kernel()


@pytest.mark.parametrize(
    "body",
    [
        "",
        "\n",
        "带 ''' 与 \"\"\" 与 \\n 反斜杠 \\\n",
        "只含空白的行\n   \n\t\n末尾有空格  \n",
        '  缩进\n# 注释\n!ls\n%time x\nwhat?\ncolor = "#fff"\n',
        ">>> f(1)\n... more\nIn [3]: x\n",
        "别的 heredoc：f(<<OTHER)\nOTHER)\n PATCH\n PATCH)\nPATCHED\n",
        "回车\rraise SystemExit\r\n分页\x0c空字符\x00行分隔\u2028完\n",
    ],
)
@pytest.mark.parametrize("header", ["", "%%loommux --done-within 5\n", "\n\n%%loommux\n"])
def test_the_body_arrives_as_written(kernel: Kernel, header: str, body: str) -> None:
    assert kernel.run(f"{header}x = echo(<<PATCH, 1)\n{body}PATCH\n")["x"] == (body, 1)


def test_the_call_is_finished_on_its_own_line_and_the_next_statement_keeps_its_line_number(kernel: Kernel) -> None:
    cell = "x = echo(<<PATCH, cwd=1)\n甲\n乙\nPATCH\ny = 2\n"
    assert kernel.run(cell)["x"] == ("甲\n乙\n", ("cwd", 1))
    assert [node.lineno for node in ast.parse(kernel.source(cell)).body] == [1, 5]
    # 回溯里那一行是短的，下面几行读得到正文的开头。
    assert kernel.source(cell).splitlines()[:2] == ["x = echo(__PATCH_1__, cwd=1)", "# 甲"]


def test_two_on_one_line_are_read_one_after_the_other(kernel: Kernel) -> None:
    assert kernel.run("x = echo(<<A, <<B)\n一\nA\n二\nB\n")["x"] == ("一\n", "二\n")


def test_a_call_spread_over_lines_goes_on_after_the_body(kernel: Kernel) -> None:
    assert kernel.run("x = echo(\n    <<A,\n一\nA\n    2,\n)\n")["x"] == ("一\n", 2)


def test_a_closing_tag_aligned_with_its_statement_takes_the_indent_off(kernel: Kernel) -> None:
    aligned = "for n in [1]:\n    x = <<TXT\n      多两格\n\n    齐\n    TXT\n    y = n\n"
    assert kernel.run(aligned)["x"] == "  多两格\n\n齐\n"
    # 顶格收尾就一字不动。
    flush = "for n in [1]:\n    x = <<TXT\n    原样\nTXT\n    y = n\n"
    names = kernel.run(flush)
    assert (names["x"], names["y"]) == ("    原样\n", 1)


@pytest.mark.parametrize(
    ("cell", "expected"),
    [
        # 手滑：开头那一行写完了，收尾带的右括号丢掉。
        ("x = echo(<<A)\n一\nA)\n", ("一\n",)),
        ("x = echo(echo(<<A))\n一\nA)\n", (("一\n",),)),
        ("x = echo(<<A)\n一\nA)))\n", ("一\n",)),
        # 开头那一行留着括号：收尾的右括号替它合上，与三引号收尾时带着调用剩下的部分同构。
        ("x = echo(<<A\n一\nA)\n", ("一\n",)),
        ("x = echo(1, echo(<<A\n一\nA))\n", (1, ("一\n",))),
        # 不写括号照旧。
        ("x = echo(<<A)\n一\nA\n", ("一\n",)),
        # 一行开了两个：各写各的括号也行；开头那一行的括号按收尾的先后补。
        ("x = echo(<<A, <<B)\n一\nA)\n二\nB)\n", ("一\n", "二\n")),
        ("x = echo(<<A, <<B\n一\nA\n二\nB)\n", ("一\n", "二\n")),
        ("x = echo(<<A, <<B\n一\nA)\n二\nB)\n", ("一\n", "二\n")),
        # 只补圆括号：开头那一行开着的 [ 或 { 不归它，收尾带的右括号丢掉，[ 与 { 照旧在下一行合上。
        ("x = echo([<<A\n一\nA)\n])\n", (["一\n"],)),
        ('x = echo({"k": <<A\n一\nA)\n})\n', ({"k": "一\n"},)),
        ("x = echo([echo(<<A\n一\nA))\n])\n", ([("一\n",)],)),
    ],
)
def test_right_parentheses_after_the_closing_tag_belong_to_the_python_around_it(
    kernel: Kernel, cell: str, expected: tuple[object, ...]
) -> None:
    assert kernel.run(cell)["x"] == expected


def test_parentheses_on_an_aligned_closing_tag_work_the_same(kernel: Kernel) -> None:
    written = "for n in [1]:\n    x = echo(<<TXT)\n      多两格\n    TXT)\n    y = n\n"
    assert kernel.run(written)["x"] == ("  多两格\n",)
    left_open = "for n in [1]:\n    x = echo(<<TXT\n    齐\n    TXT)\n    y = n\n"
    names = kernel.run(left_open)
    assert (names["x"], names["y"]) == (("齐\n",), 1)


def test_once_the_closing_tag_closes_the_call_the_next_line_starts_a_statement(kernel: Kernel) -> None:
    cell = "x = echo(<<A\n一\nA)\ny = 2\n"
    assert [node.lineno for node in ast.parse(kernel.source(cell)).body] == [1, 4]
    # 下一行在语句开头：!cmd 里的 << 归 shell，不被当成又一个 heredoc。
    assert Transform(Bodies())(["f(<<A\n", "一\n", "A)\n", "!cat (<<EOF\n"])[-1] == "!cat (<<EOF\n"


def test_a_call_opened_on_an_earlier_line_is_not_closed_by_the_closing_tag(kernel: Kernel) -> None:
    # 只补开头那一行自己开着的括号；更早一行开的那个，括号写在别处合上。转换照常，报的是 Python 的“没合上”，不是 heredoc 的没收尾。
    source = kernel.source("x = echo(\n    <<A\n一\nA)\n")
    with pytest.raises(SyntaxError, match=r"'\(' was never closed"):
        ast.parse(source)


def test_a_line_that_closes_an_earlier_bracket_gives_none_of_its_own(kernel: Kernel) -> None:
    # 开头那一行先合上更早一行开的括号：它自己没有开着的，收尾带的右括号丢掉，下一行的 !cmd 仍在语句开头。
    lines = ["x = echo(\n", "  1, <<A)\n", "一\n", "A)\n", "!echo (<<B\n", "y = 2\n"]
    assert Transform(Bodies())(lines)[4] == "!echo (<<B\n"
    assert kernel.run("x = echo(\n  1, <<A)\n一\nA)\ny = 2\n")["x"] == (1, "一\n")


@pytest.mark.parametrize(
    ("cell", "told"),
    [
        ("x = len(<<A)\n一\nA)\n", "<<A 的收尾写成了 A)：开头那一行没有开着的圆括号，这个右括号丢掉了"),
        ("x = len(<<A\n一\nA)\n", "<<A 的收尾写成了 A)：这个右括号替开头那一行合上了它开着的圆括号"),
        ("x = len(<<A\n一\nA))\n", "<<A 的收尾写成了 A))：1 个替开头那一行合上了它开着的圆括号，多出来的 1 个丢掉了"),
        (
            "x = echo(<<A, <<B\n一\nA)\n二\nB)\n",
            "<<A 的收尾写成了 A)：这个右括号替开头那一行合上了它开着的圆括号；"
            "<<B 的收尾写成了 B)：开头那一行没有开着的圆括号，这个右括号丢掉了",
        ),
    ],
)
def test_a_slipped_parenthesis_is_told_once_for_the_cell(cell: str, told: str) -> None:
    bodies = Bodies()
    # IPython 可能把同一格转换不止一次：记下的还是那一句，执行完只说一次。
    for _ in range(2):
        Transform(bodies)(cell.splitlines(keepends=True))
    assert bodies.told(cell.rstrip("\n")) == f"{told}。正文照常到那一行为止；收尾只写名字就行。"
    assert bodies.told(cell) is None


def test_a_closing_tag_without_parentheses_is_not_told() -> None:
    bodies = Bodies()
    cell = "x = len(<<A)\n一\nA\n"
    Transform(bodies)(cell.splitlines(keepends=True))
    assert bodies.told(cell) is None


def test_a_line_of_the_name_and_right_parentheses_closes_the_body(kernel: Kernel) -> None:
    names = kernel.run("x = echo(<<A)\n一\nA)\ny = <<A\n二\nA\n")
    assert (names["x"], names["y"]) == (("一\n",), "二\n")


def test_quotes_around_the_tag_mean_the_same(kernel: Kernel) -> None:
    # bash 里 <<'EOF' 说的是“不展开”；这里本来就不展开，手照 bash 写出来的也认。
    assert kernel.run("x = echo(<<'EOF')\n$HOME\nEOF\n")["x"] == ("$HOME\n",)
    assert kernel.run('x = echo(<<"EOF")\n$HOME\nEOF\n')["x"] == ("$HOME\n",)


@pytest.mark.parametrize(
    "cell",
    [
        "x = 1 << n\n",
        "x <<EOF\n",
        "x = y[0] <<EOF\n",
        "x = f() <<EOF\n",
        "x <<= n\n",
        's = "f(<<EOF)"\n',
        "s = '''\nf(<<EOF)\n'''\n",
        "x = 1  # f(<<EOF)\n",
        "!cat <<EOF\n",
        "    !cat (<<EOF\n",
        "lines = !cat <<EOF\n",
        "%sql (<<EOF\n",
        "%%bash\ncat <<EOF\nhi\nEOF\n",
        "%%loommux --done-within 5\n%%bash\ncat (<<EOF\nEOF\n",
        "print(1)\n",
    ],
)
def test_everything_that_already_meant_something_is_left_alone(cell: str) -> None:
    lines = cell.splitlines(keepends=True)
    assert Transform(Bodies())(lines) == lines


@pytest.mark.parametrize(
    ("cell", "line"),
    [("a = 1\nf(<<PATCH)\n正文\n PATCH\n", 2), ("f(<<PATCH)", 1), ("f(<<PATCH)\n", 1), ("f(<<A, <<PATCH)\nA\n正文\n", 1)],
)
def test_a_body_without_its_closing_tag_says_so_and_where(cell: str, line: int) -> None:
    with pytest.raises(SyntaxError, match="<<PATCH 没有收尾") as told:
        Transform(Bodies())(cell.splitlines(keepends=True))
    assert told.value.lineno == line
    assert "到单独一行的 PATCH 为止" in str(told.value)


def test_the_arrow_points_at_the_one_that_is_not_closed() -> None:
    for cell, line, column in [("f(<<A, <<B)\n一\nB\n", 1, 3), ("x = <<A + \\\n  'tail'\n一\n", 1, 5)]:
        with pytest.raises(SyntaxError, match="<<A 没有收尾") as told:
            Transform(Bodies())(cell.splitlines(keepends=True))
        assert (told.value.lineno, told.value.offset) == (line, column)
        assert told.value.text == cell.splitlines()[0]


def test_a_statement_continued_with_a_backslash_is_aligned_by_the_line_that_opened_it(kernel: Kernel) -> None:
    # 正文从续完的那一行的下一行起，同 shell。
    assert kernel.run("if 1:\n    x = <<T + \\\n  'tail'\n    正文\n    T\n    y = 1\n")["x"] == "正文\ntail"


def test_an_f_string_that_reuses_its_own_quotes_does_not_upset_the_lines_after_it() -> None:
    # PEP 701：花括号里可以再用外面的那种引号。里面的括号不算数，后面的 !cmd 仍在语句开头。
    for string in ('f"{q["("]}"', "rf'{q['(']:>{w}}'", 'f"{{{q["("]}"'):
        lines = [f"s = {string}\n", "!cat (<<EOF\n"]
        assert Transform(Bodies())(lines) == lines, string


def test_transforming_the_same_cell_again_gives_the_same_source(kernel: Kernel) -> None:
    cell = "x = echo(<<A)\n一\nA\n"
    assert kernel.source(cell) == kernel.source(cell)
    # 正文不同，名字就不同：这一格编译以前，别的线程可能又转换了一格。
    assert kernel.source(cell) != kernel.source(cell.replace("一", "二"))


async def test_every_kernel_is_born_with_it(daemon: DaemonFactory) -> None:
    body = "'''\\n\n   \n>>> f(1)\n"
    cell = f"%%loommux --full-output\nimport anyio\nawait anyio.sleep(0)\ntext = <<TXT\n{body}TXT\nprint(repr(text))"
    async with daemon() as hosted:
        build = await hosted.kernel()
        for life in (1, 2):
            assert (await loommux.cell(build, cell, done_within=30)).output == f"{body!r}\n", life
            # 看一眼走同一条转换；cell magic 把正文交回 IPython 的，里面照样认。
            assert (await loommux.look(build, "len(<<T)\nabc\nT", done_within=30)).output == "4\n", life
            assert (await loommux.cell(build, "%%capture said\nprint(<<T)\nabc\nT", done_within=30)).output == "", life
            assert (await loommux.cell(build, "len(<<T);\nabc\nT", done_within=30)).output == "", life

            await build.restart()
            await becomes(build, loommux.is_idle)


async def test_a_slipped_parenthesis_is_told_on_the_page_of_that_cell(daemon: DaemonFactory) -> None:
    async with daemon() as hosted:
        build = await hosted.kernel()
        ran = await loommux.cell(build, "print(len(<<T))\nabc\nT)", done_within=30)
        assert ran.output == "4\n", ran
        assert ran.notices == [
            "<<T 的收尾写成了 T)：开头那一行没有开着的圆括号，这个右括号丢掉了。正文照常到那一行为止；收尾只写名字就行。"
        ]
        # 改变不了他正在等的那件事：不叫醒人。
        assert [word["wakes"] for word in ran.state["notices"]] == [False]
        # 两层括号写平在收尾上：解析就失败，走不到 AST 变换，执行完照样说括号丢掉了。
        failed = await loommux.cell(build, "x = len(\n    <<T\nabc\nT))", done_within=30)
        assert failed.state["cell"]["status"] == "error"
        assert len(failed.notices) == 1 and "开头那一行没有开着的圆括号，这几个右括号丢掉了" in failed.notices[0], failed
        # 没带括号的一格什么都不说；上一格说过的不再说。
        quiet = await loommux.cell(build, "print(len(<<T))\nabc\nT", done_within=30)
        assert quiet.output == "4\n" and quiet.notices == [], quiet


async def test_an_error_shows_the_short_line_and_the_history_keeps_the_original(daemon: DaemonFactory) -> None:
    failing = "len(<<N, 1)\n" + "很长的正文\n" * 40 + "N\n"
    async with daemon() as hosted:
        build = await hosted.kernel()
        failed = await loommux.cell(build, failing, done_within=30)
        assert failed.state["cell"]["status"] == "error"
        assert "----> 1 len(__N_1__, 1)" in repr(failed)
        (entry,) = await build.history(1, 1)
        assert entry["source"].rstrip("\n") == failing.rstrip("\n")

        unclosed = await loommux.cell(build, "x = 1\nint(<<N)\n正文", done_within=30)
        assert unclosed.state["cell"]["status"] == "error"
        assert "<<N 没有收尾" in repr(unclosed)
        assert "int(<<N)" in repr(unclosed)
        # 看一眼同样只说一遍：quiet 在开头的钩子里也转换这段源码，那里不另报一次。
        glanced = await loommux.look(build, "int(<<N)\n正文", done_within=30)
        assert glanced.output.count("<<N 没有收尾") == 1 and "Error in callback" not in glanced.output, glanced
        # 没写对的一格什么都没执行。
        assert "NameError" in (await loommux.cell(build, "x", done_within=30)).output


async def test_a_cell_with_a_body_runs_again_from_in(daemon: DaemonFactory) -> None:
    # 原版 IPython 里 exec(In[n]) 重跑那一格；正文的名字只有编译那一步认得时，这里是 NameError（loommux#047）。
    async with daemon() as hosted:
        build = await hosted.kernel()
        await loommux.cell(build, "x = <<T\n正文\nT", done_within=30)
        again = await loommux.cell(build, "n = {}\nexec(In[1], n)\nprint(repr(n['x']))", done_within=30)
        assert again.output == "'正文\\n'\n", again
        # 命名空间里没有多出名字；清空它而留着 In 时照样能重跑。
        listed = await loommux.cell(build, "%who_ls", done_within=30)
        assert "__T_1__" not in listed.output, listed
        reset = await loommux.cell(build, "%reset -sf\nexec(In[1])\nprint(repr(x))", done_within=30)
        assert reset.output.endswith("'正文\\n'\n"), reset
