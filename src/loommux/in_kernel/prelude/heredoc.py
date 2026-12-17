"""kernel 里：heredoc，``f(<<PATCH, cwd=here)`` 把下面一段文字原样当作一个 ``str``，作为 IPython 扩展加载。

两步。输入转换把 ``<<PATCH`` 换成一个名字，正文取走、原处留成注释：行号不动，回溯里那一行仍是短的，下面几行读得到正文的开头。
解析以后，AST 变换把那个名字换成正文的常量，所以编译出来的与手写一个字符串字面量相同。

只占 Python 本来就是语法错误的地方：``<<`` 前面没有左操作数。``1 << n``、``x <<EOF`` 照旧是移位。收尾那一行名字后面的右括号也是：
它们归外面那句 Python，补上开头那一行还开着的括号，多出来的丢掉。见 :ref:`heredoc：一段原样的文字当作一个值`。
"""

from __future__ import annotations

import ast
import itertools
import re
import threading
from dataclasses import dataclass
from typing import TYPE_CHECKING

from loommux.contract.header import arguments_of

if TYPE_CHECKING:
    from collections.abc import Callable

    from IPython.core.interactiveshell import InteractiveShell

# 只分到认得出“这里是不是字符串或注释里面”为止。raw 字符串里反斜杠后面的引号同样不收尾，所以前缀不用分。
# f-string 单列一支：它的花括号里可以再用外面的那种引号（PEP 701），照普通字符串认会在那里断开，里面的括号就算到了外面。
_TOKEN = re.compile(
    r"""
    (?P<comment>\#[^\n]*)
  | (?P<fstring>(?i:[ft]r?|r[ft])(?:
        "(?!"")(?:\\. | \{\{ | \{(?:[^{}"\n] | "[^"\n]*" | \{[^{}\n]*\})*\} | [^"\\\n{])*"
      | '(?!'')(?:\\. | \{\{ | \{(?:[^{}'\n] | '[^'\n]*' | \{[^{}\n]*\})*\} | [^'\\\n{])*'
    ))
  | (?P<string>'{3}(?:\\.|(?!'{3}).)*(?:'{3}|\Z) | "{3}(?:\\.|(?!"{3}).)*(?:"{3}|\Z) | '(?:\\.|[^'\\\n])*'? | "(?:\\.|[^"\\\n])*"?)
  | (?P<heredoc><<(?P<quote>['"]?)(?P<tag>[^\W\d]\w*)(?P=quote))
  | (?P<word>\w+)
  | (?P<continuation>\\\r?\n)
  | (?P<newline>\n)
  | (?P<blank>[^\S\n]+)
  | (?P<other>.)
    """,
    re.VERBOSE | re.DOTALL,
)
# 语句开头的 !cmd 与 %magic：那一行归 shell 与魔法，里面的 << 是它们的。
_ESCAPED = re.compile(r"[ \t]*[!%][^\n]*")
_INDENT = re.compile(r"[ \t]*")

# 在这些后面，表达式还缺一个值，<< 就不会是移位。
_WANTS_A_VALUE = frozenset("([{,=:+-*/%|&^~<>@;") | frozenset(
    ("return", "yield", "in", "is", "and", "or", "not", "if", "elif", "else", "while", "assert", "await", "raise", "from")
)


@dataclass
class _Opened:
    """开了头、正文还没读的一个：名字，``<<`` 写在源码的哪里，换成什么要填回 ``out`` 的哪一格。"""

    tag: str
    start: int
    slot: int


class Bodies:
    """这一生取走的各段正文，各有一个名字。同一段再来一次还是同一个名字：IPython 可能把同一格转换不止一次。

    不清理：这一格的原文 IPython 本来就在 ``In`` 与历史里留到这一生结束，这里多的是同样长的一份。
    """

    def __init__(self) -> None:
        self._names: dict[tuple[str, str], str] = {}
        self._bodies: dict[str, str] = {}
        self._numbers = itertools.count(1)
        # 看一眼在子壳的线程里转换，前台同时在主线程上转换。
        self._lock = threading.Lock()

    def name(self, tag: str, body: str) -> str:
        with self._lock:
            if (name := self._names.get((tag, body))) is None:
                # 编号，不用正文的哈希：哈希截短了会相撞，撞上时悄悄换成别的一段。
                name = self._names[tag, body] = f"__{tag}_{next(self._numbers)}__"
                self._bodies[name] = body
        return name

    def get(self, name: str) -> str | None:
        return self._bodies.get(name)


class Transform:
    """输入转换：源码的各行进，各行出；没有 heredoc 时原样交回。"""

    def __init__(self, bodies: Bodies) -> None:
        self._bodies = bodies

    def __call__(self, lines: list[str]) -> list[str]:
        if not any("<<" in line for line in lines) or _another_language(lines):
            return lines
        return _Pass("".join(lines), self._bodies.name).run().splitlines(keepends=True)


def _another_language(lines: list[str]) -> bool:
    """整格归一个 cell magic（``%%bash``）：里面不是 Python。``%%time`` 这类会把正文交回 IPython 再转换，那时再认。"""

    rest = [line.strip() for line in itertools.dropwhile(str.isspace, lines)]
    # 格子头说的是怎样等这一格，不换语言。
    if rest and arguments_of(rest[0]) is not None:
        rest = rest[1:]
    return bool(rest) and rest[0].startswith("%%")


class _Pass:
    """从头到尾走一遍源码。"""

    def __init__(self, text: str, name: Callable[[str, str], str]) -> None:
        self._text = text
        self._name = name
        self._out: list[str] = []
        self._opened: list[_Opened] = []
        self._at = 0
        self._depth = 0
        # 这一行开始时还开着几个括号：读完正文时减去它，就是开头那一行自己开着的，收尾的右括号只补这几个。
        self._line_depth = 0
        self._before = ""
        self._statement_starts = True

    def run(self) -> str:
        while self._at < len(self._text):
            self._step()
        if self._opened:
            raise self._unclosed(self._opened[0])
        return "".join(self._out)

    def _step(self) -> None:
        if self._statement_starts:
            self._statement_starts = False
            if (escaped := _ESCAPED.match(self._text, self._at)) is not None:
                self._out.append(escaped.group())
                self._at = escaped.end()
                return
        token = _TOKEN.match(self._text, self._at)
        assert token is not None
        start, self._at = self._at, token.end()
        match token.lastgroup:
            case "heredoc" if self._before in _WANTS_A_VALUE:
                self._opened.append(_Opened(token["tag"], start, len(self._out)))
                self._out.append("")
                self._before = token["tag"]
            case "newline":
                self._out.append("\n")
                self._read_bodies()
                # 正文读完再看：收尾的右括号可能刚合上开头那一行的括号，下一行就是新的一句。
                self._statement_starts = self._depth == 0
                self._line_depth = self._depth
            case "comment" | "blank" | "continuation":
                self._out.append(token.group())
            case _:
                self._out.append(token.group())
                self._before = token.group()
                self._depth += (self._before in "([{") - (self._before in ")]}") if len(self._before) == 1 else 0

    def _read_bodies(self) -> None:
        """开头那一行读完了：照开头的先后，一段接一段读正文。"""

        open_here = max(self._depth - self._line_depth, 0)
        for opened in self._opened:
            body, closers = self._read_body(opened)
            self._out[opened.slot] = self._name(opened.tag, body)
            # 注释里的回车与空字符会让 Python 把后面的当成代码，或拒绝整格。
            self._out += [f"# {'·'.join(line.replace('\0', '·').splitlines())}\n" for line in body.split("\n")[:-1]]
            # 一行开了几个时，开头那一行的括号按收尾的先后补；补完多出来的在 Python 里只能是语法错误，丢掉。
            given = min(closers, open_here)
            open_here -= given
            self._depth -= given
            self._out.append(f"{')' * given}{'  ' if given else ''}# {opened.tag}\n")
        self._opened = []

    def _read_body(self, opened: _Opened) -> tuple[str, int]:
        """正文，与收尾那一行名字后面跟着几个右括号。"""
        # 对齐的是写着 << 的那一行：反斜杠续了行时，它不是正文前面的那一行。
        indent = _INDENT.match(self._text, self._line_start(opened))
        assert indent is not None
        aligned = indent.group()
        closing = re.compile(rf"(?P<indent>{re.escape(aligned)})?{re.escape(opened.tag)}(?P<closers>\)*)")
        body: list[str] = []
        while self._at < len(self._text):
            end = self._text.find("\n", self._at) + 1 or len(self._text)
            line, self._at = self._text[self._at : end], end
            if (closed := closing.fullmatch(line.rstrip())) is not None:
                closers = len(closed["closers"])
                if closed["indent"]:
                    return "".join(one.removeprefix(aligned) for one in body), closers
                return "".join(body), closers
            body.append(line)
        raise self._unclosed(opened)

    def _line_start(self, opened: _Opened) -> int:
        return self._text.rfind("\n", 0, opened.start) + 1

    def _unclosed(self, opened: _Opened) -> SyntaxError:
        start = self._line_start(opened)
        line = self._text[start:].partition("\n")[0]
        said = f"<<{opened.tag} 没有收尾：正文从下一行起，到收尾那一行 {opened.tag}) 为止；它顶格写，或与开头那一行对齐"
        return SyntaxError(said, ("<heredoc>", self._text.count("\n", 0, start) + 1, opened.start - start + 1, line))


class Fill(ast.NodeTransformer):
    """AST 变换：把输入转换留下的名字换成它的正文。"""

    def __init__(self, bodies: Bodies) -> None:
        super().__init__()
        self._bodies = bodies

    def visit_Name(self, node: ast.Name) -> ast.expr:  # noqa: N802 - NodeTransformer 按节点类名分派
        body = self._bodies.get(node.id)
        return node if body is None else ast.copy_location(ast.Constant(body), node)


def load_ipython_extension(shell: InteractiveShell) -> None:
    bodies = Bodies()
    # 排在最前：IPython 去公共缩进的那一步（textwrap.dedent）把只含空白的行清成空行，正文要在那之前取走。
    shell.input_transformers_cleanup.insert(0, Transform(bodies))
    shell.ast_transformers.append(Fill(bodies))
