"""kernel 里：heredoc，``f(<<PATCH, cwd=here)`` 把下面一段文字原样当作一个 ``str``，作为 IPython 扩展加载。

两步。输入转换把 ``<<PATCH`` 换成一个名字，正文取走、原处留成注释：行号不动，回溯里那一行仍是短的，下面几行读得到正文的开头。
解析以后，AST 变换把那个名字换成正文的常量，所以编译出来的与手写一个字符串字面量相同。

只占 Python 本来就是语法错误的地方：``<<`` 前面没有左操作数。``1 << n``、``x <<EOF`` 照旧是移位。收尾手滑带上的右括号是一次例外：
正文里单独一行的“名字)”从此也是收尾。括号归外面那句 Python，补上开头那一行还开着的圆括号，多出来的丢掉，这一格执行完说一句。
见 :ref:`heredoc：一段原样的文字当作一个值`。
"""

from __future__ import annotations

import ast
import builtins
import itertools
import re
import threading
from dataclasses import dataclass
from functools import partial
from typing import TYPE_CHECKING

from loommux.contract.header import arguments_of
from loommux.in_kernel.sideband import notify

if TYPE_CHECKING:
    from collections.abc import Callable

    from IPython.core.interactiveshell import ExecutionResult, InteractiveShell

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
_OPENING = ("(", "[", "{")
_CLOSING = (")", "]", "}")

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


@dataclass(frozen=True)
class _Slip:
    """收尾那一行名字后面手滑带上的右括号：写了几个，交给外面那句 Python 几个。"""

    tag: str
    written: int
    given: int

    def told(self) -> str:
        them = "这个右括号" if self.written == 1 else "这几个右括号"
        if self.given == self.written:
            what = f"{them}替开头那一行合上了它开着的圆括号"
        elif self.given == 0:
            what = f"开头那一行没有开着的圆括号，{them}丢掉了"
        else:
            what = f"{self.given} 个替开头那一行合上了它开着的圆括号，多出来的 {self.written - self.given} 个丢掉了"
        return f"<<{self.tag} 的收尾写成了 {self.tag}{')' * self.written}：{what}"


class Bodies:
    """这一生取走的各段正文，各有一个名字。同一段再来一次还是同一个名字：IPython 可能把同一格转换不止一次。

    不清理：这一格的原文 IPython 本来就在 ``In`` 与历史里留到这一生结束，这里多的是同样长的一份。

    ``publish`` 收到每个新名字与它的正文：kernel 里把它放进 ``builtins``（:func:`load_ipython_extension`）。
    """

    def __init__(self, publish: Callable[[str, str], None] = lambda name, body: None) -> None:
        self._publish = publish
        self._names: dict[tuple[str, str], str] = {}
        self._bodies: dict[str, str] = {}
        self._numbers = itertools.count(1)
        # 按这一格的原文记：转换可能不止一次（看一眼的钩子也转换一遍），说只在这一格执行完时说一次。
        self._slips: dict[str, tuple[_Slip, ...]] = {}
        # 看一眼在子壳的线程里转换，前台同时在主线程上转换。
        self._lock = threading.Lock()

    def name(self, tag: str, body: str) -> str:
        with self._lock:
            if (name := self._names.get((tag, body))) is None:
                # 编号，不用正文的哈希：哈希截短了会相撞，撞上时悄悄换成别的一段。
                name = self._names[tag, body] = f"__{tag}_{next(self._numbers)}__"
                self._bodies[name] = body
                self._publish(name, body)
        return name

    def get(self, name: str) -> str | None:
        return self._bodies.get(name)

    def slipped(self, cell: str, slips: tuple[_Slip, ...]) -> None:
        with self._lock:
            self._slips[_cell_key(cell)] = slips

    def told(self, cell: str) -> str | None:
        """这一格收尾手滑的那一句；说过就忘，同一格再执行一次再记再说。"""
        with self._lock:
            slips = self._slips.pop(_cell_key(cell), ())
        if not slips:
            return None
        return "；".join(slip.told() for slip in slips) + "。正文照常到那一行为止；收尾只写名字就行。"


def _cell_key(cell: str) -> str:
    # IPython 转换之前给没有换行结尾的一格补上一个，交给 post_run_cell 的原文却没有补。
    return cell if cell.endswith("\n") else cell + "\n"


class Transform:
    """输入转换：源码的各行进，各行出；没有 heredoc 时原样交回。"""

    def __init__(self, bodies: Bodies) -> None:
        self._bodies = bodies

    def __call__(self, lines: list[str]) -> list[str]:
        if not any("<<" in line for line in lines) or _another_language(lines):
            return lines
        cell = "".join(lines)
        passed = _Pass(cell, self._bodies.name)
        source = passed.run()
        if passed.slips:
            self._bodies.slipped(cell, tuple(passed.slips))
        return source.splitlines(keepends=True)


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
        # 开着的括号，最里面的在最后。收尾的右括号只交给圆括号：交给 [ 或 { 就成了括号不配对。
        self._open: list[str] = []
        # 这一行里栈最浅到过哪：它以上的是这一行自己开着的。不用开头的深度去减：这一行可能先合上更早一行开的括号，差会是负的。
        self._line_floor = 0
        self._before = ""
        self._statement_starts = True
        self.slips: list[_Slip] = []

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
                self._statement_starts = not self._open
                self._line_floor = len(self._open)
            case "comment" | "blank" | "continuation":
                self._out.append(token.group())
            case _:
                self._out.append(token.group())
                self._before = token.group()
                if self._before in _OPENING:
                    self._open.append(self._before)
                elif self._before in _CLOSING and self._open:
                    self._open.pop()
                    self._line_floor = min(self._line_floor, len(self._open))

    def _read_bodies(self) -> None:
        """开头那一行读完了：照开头的先后，一段接一段读正文。"""

        for opened in self._opened:
            body, written = self._read_body(opened)
            self._out[opened.slot] = self._name(opened.tag, body)
            # 注释里的回车与空字符会让 Python 把后面的当成代码，或拒绝整格。
            self._out += [f"# {'·'.join(line.replace('\0', '·').splitlines())}\n" for line in body.split("\n")[:-1]]
            # 一行开了几个时，按收尾的先后从里往外补开头那一行自己开着的圆括号；碰到 [ 或 { 就停。
            given = 0
            while given < written and len(self._open) > self._line_floor and self._open[-1] == "(":
                self._open.pop()
                given += 1
            # 剩下的丢掉。更早一行开的括号不补：照顾调用另起一行合上的写法（f( 换行 <<A, …… A) 换行 )）。
            self._out.append(f"{')' * given}{'  ' if given else ''}# {opened.tag}\n")
            if written:
                self.slips.append(_Slip(opened.tag, written, given))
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
        said = f"<<{opened.tag} 没有收尾：正文从下一行起，到单独一行的 {opened.tag} 为止；它顶格写，或与开头那一行对齐"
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
    # In[n] 存的是输入转换以后的源码，里面是名字；exec(In[n]) 不经 AST 变换，名字要自己找得到（loommux#047）。放进 builtins，
    # 不放进命名空间：%who 不多列，%reset -s 清空命名空间、留着 In 以后，或 exec 到另一个字典里，照样找得到。
    bodies = Bodies(partial(setattr, builtins))
    # 排在最前：IPython 去公共缩进的那一步（textwrap.dedent）把只含空白的行清成空行，正文要在那之前取走。
    shell.input_transformers_cleanup.insert(0, Transform(bodies))
    shell.ast_transformers.append(Fill(bodies))

    # 执行完才说：收尾写平了两层括号的那一格解析时就失败，走不到 AST 变换，post_run_cell 照样到（IPython 在 finally 里触发）。
    def tell(result: ExecutionResult | None) -> None:
        # 中断落在交回结果之前时，交来的是 None。
        if result is None or result.info is None:
            return
        if (said := bodies.told(result.info.raw_cell)) is not None:
            # 改变不了他正在等的那件事。
            notify(said, wakes=False)

    shell.events.register("post_run_cell", tell)
