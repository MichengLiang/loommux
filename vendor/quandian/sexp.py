"""S 表达式：读出来的东西写下来的那种写法；写给程序的那一份，由这里读回成圈。

一对圆括号是一个圈；双引号围着的是一段字，里面的括号不算数；字里反斜杠带着的那一个字也不算数。
写这种写法的是程序，什么都没省：每条边界都写下来了，头一眼就定。

读回有两台读者。``from_sexp`` 是日常用的那台：只认这种写法，一条正则切出 token，显式栈一路读完，
圈套多深都不会撞上递归上限。``from_sexp_by_tables`` 是证据与对照：把下面三行表交给通用机器读，
证明这种写法也能用几张表描述。合法的输入上，两台读者交回的树逐字段相等，由 ``tests/test_invariants.py`` 守着。
"""

import json
import re
from collections.abc import Iterator

from quandian.reader import read
from quandian.rules import Notation, SpanRule
from quandian.span import Span

tables: Notation = {
    "expr": (
        SpanRule(extent="paired", opener=r"\(", closer=r"\)", attrs={"kind": "bracket"}),
        SpanRule(
            extent="paired", opener=r'"', closer=r'"', attrs={"kind": "string"}, read_by="in_string"
        ),
    ),
    "in_string": (
        SpanRule(extent="paired", opener=r"\\[\s\S]", closer=r"", attrs={"kind": "escape"}),
    ),
}
entry = "expr"

_TOKEN = re.compile(r'\(|\)|"(?:[^"\\]|\\.)*"|:[^\s()]+|[^\s()]+')


class _Open:
    """正在读的那个圈：类、四个位置、属性、已经读出来的孩子。"""

    __slots__ = ("kind", "positions", "attrs", "children")

    def __init__(self) -> None:
        self.kind: str | None = None
        self.positions: tuple[int, int, int, int] | None = None
        self.attrs: dict[str, str] = {}
        self.children: list[Span] = []


def from_sexp(written: str) -> Span:
    """把写给程序的那一份（``to_sexp(..., full=True)``）读回成圈，和原来那棵逐字段相等。

    这是一台只认这种写法的 reader：一条正则切出括号、字符串、属性名与原子，显式栈一路读完，圈套多深都不会撞上递归上限。
    每对括号读回成一个圈：第一个原子是类，``@start,body_start,body_end,end`` 是四个位置，此后冒号开头的是属性名，
    紧跟着的字符串是它的值；括号是孩子。身里散着的字符串不用，位置已经指着它们。

    写坏了就报 ``ValueError``：括号没配平、圈没有类或位置、属性后面没有字符串。写这种写法的是程序，坏输入是 bug，
    不该像读原文那样安静地读出一棵歪树。给人看的那一种省了位置，读不回圈。
    """
    stack: list[_Open] = []
    roots: list[Span] = []
    pending: str | None = None
    for token in _TOKEN.finditer(written):
        piece = token.group()
        if piece in "()" and pending is not None:
            raise ValueError(f"属性 {pending} 后面没有字符串")
        if piece == "(":
            stack.append(_Open())
        elif piece == ")":
            _close_span(stack, roots)
        elif piece[0] == ":":
            pending = _take_attribute(piece, stack)
        elif piece[0] == '"':
            pending = _take_string(piece, stack, pending)
        elif piece[0] == "@":
            _take_position(piece, stack)
        else:
            _take_kind(piece, stack)
    _require_one_tree(stack, roots, pending)
    return roots[0]


def _close_span(stack: list[_Open], roots: list[Span]) -> None:
    """一个 ``)``：把栈顶那个圈收起来，放回它的上一级；没有了就放进根。"""
    if not stack:
        raise ValueError("S 表达式多了一个右括号")
    opened = stack.pop()
    if opened.kind is None:
        raise ValueError("一个圈没有类名")
    if opened.positions is None:
        raise ValueError(f"圈 {opened.kind} 没有四个位置")
    span = Span(*opened.positions, {"kind": opened.kind, **opened.attrs}, opened.children)
    (stack[-1].children if stack else roots).append(span)


def _take_attribute(piece: str, stack: list[_Open]) -> str:
    """一个 ``:名字``：记下它，下一个字符串就是它的值。"""
    if not stack:
        raise ValueError(f"属性 {piece} 不在任何圈里")
    return piece[1:]


def _take_string(piece: str, stack: list[_Open], pending: str | None) -> str | None:
    """一个字符串：有属性等着的，是它的值；没人等的，是身里散着的字，位置已经写着它们。"""
    if pending is not None:
        stack[-1].attrs[pending] = _string(piece)
        return None
    if not stack:
        raise ValueError("字符串不在任何圈里")
    return None


def _take_position(piece: str, stack: list[_Open]) -> None:
    """一个 ``@start,body_start,body_end,end``：给栈顶那个圈记上四个位置；位置只能有一个，且跟在类后面。"""
    if not stack:
        raise ValueError(f"位置 {piece} 不在任何圈里")
    opened = stack[-1]
    if opened.kind is None:
        raise ValueError(f"圈的位置应当跟在类后面：{piece}")
    if opened.positions is not None:
        raise ValueError(f"圈 {opened.kind} 有两个位置")
    opened.positions = _positions(piece)


def _take_kind(piece: str, stack: list[_Open]) -> None:
    """一个裸原子：圈的第一个原子是它的类；类已经有了，或者位置已经在前，就是多出来的。"""
    if not stack or stack[-1].kind is not None or stack[-1].positions is not None:
        raise ValueError(f"多出来的一个原子：{piece}")
    stack[-1].kind = piece


def _require_one_tree(stack: list[_Open], roots: list[Span], pending: str | None) -> None:
    """读完了：没有开着的圈、没有等值的属性、恰好一棵树。"""
    if pending is not None:
        raise ValueError(f"属性 {pending} 后面没有字符串")
    if stack:
        raise ValueError("S 表达式没有闭合")
    if len(roots) != 1:
        raise ValueError(f"应当恰好有一个圈，实际有 {len(roots)} 个")


def from_sexp_by_tables(written: str) -> Span:
    """用下面三行表、交给通用 ``read`` 读回；这是“这种写法也能用几张表描述”的证据，日常读请用 :func:`from_sexp`。

    它沿用读原文的那台机器：读的时候不拒绝，写坏了会安静地读出一棵歪树；要严格报错，用 :func:`from_sexp`。

    每对括号读回成一个圈：头一截的字是类与 ``@start,body_start,body_end,end`` 四个位置，
    此后冒号开头的字是属性名，紧跟着的那个字符串是它的值；括号是孩子。身里散字的那些字符串不用，位置已经指着它们。

    读回来不要原文：一个圈只是四个位置、一袋属性和一串孩子，都写在这一份里了。给人看的那一种省了位置，读不回圈。
    """
    (outermost,) = read(written, tables, entry).children
    return _span(written, outermost)


def _string(piece: str) -> str:
    """把一个双引号围起来的 token 解成字；一个反斜杠都没有时直接取中间。"""
    raw = piece[1:-1]
    if "\\" not in raw:
        return raw
    try:
        return json.loads(piece)
    except json.JSONDecodeError as error:
        raise ValueError(f"字符串不是合法的转义：{piece[:80]!r}") from error


def _positions(piece: str) -> tuple[int, int, int, int]:
    """``@start,body_start,body_end,end`` 四个码位。"""
    parts = piece[1:].split(",")
    if len(parts) != 4:
        raise ValueError(f"位置不是四个整数：{piece}")
    try:
        start, body_start, body_end, end = (int(part) for part in parts)
    except ValueError:
        raise ValueError(f"位置不是四个整数：{piece}") from None
    if not start <= body_start <= body_end <= end:
        raise ValueError(f"位置没有次序：{piece}")
    return start, body_start, body_end, end


def _span(written: str, bracket: Span) -> Span:
    head_end = bracket.children[0].start if bracket.children else bracket.body_end
    kind, positions, *name = written[bracket.body_start : head_end].split()
    attrs = {"kind": kind}
    children: list[Span] = []
    for item in _after_head(written, bracket):
        if isinstance(item, str):
            name = item.split()
        elif item.attrs["kind"] == "bracket":
            children.append(_span(written, item))
        elif name:
            attrs[name[0].removeprefix(":")] = json.loads(written[item.start : item.end])
            name = []
    start, body_start, body_end, end = (
        int(each) for each in positions.removeprefix("@").split(",")
    )
    return Span(start, body_start, body_end, end, attrs, children)


def _after_head(written: str, bracket: Span) -> Iterator[str | Span]:
    """头一截之后，括号里的东西按先后：字符串与括号是圈，夹在它们之间的字是 ``str``。"""
    ends = [child.start for child in bracket.children[1:]] + [bracket.body_end]
    # 每个孩子后面跟着一段字，到下一个孩子或括号的身尾为止。没有孩子时 ends 多出一个，不用。
    for child, end in zip(bracket.children, ends, strict=False):
        yield child
        yield written[child.end : end]
