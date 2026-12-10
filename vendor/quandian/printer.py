"""写：把一棵圈的树写成 S 表达式。给人看、给例子文件当期望的省两样；写给程序的一样不省，读得回同一棵树。"""

import json
from collections.abc import Iterator

from quandian.span import Span


def to_sexp(text: str, span: Span, *, full: bool = False) -> str:
    """把一个圈连同里面的一切写成 S 表达式。

    括号里先是 ``kind``，再是其余属性，然后是身里的东西：孩子照样写，孩子之间散着的文字写成带引号的字符串。
    身跨了行的圈，里面一样一行；身在一行之内的，整个写在一行里。只有空白的散字不写，散字两头的换行也不写。

    给人看的这一种省两样。位置不写。照默认来的那一条 ``read_by`` 也不写：默认是交回圈出它的那张表，
    所以和外面最近一个 ``read_by`` 同名的就是照默认来的；最外面那个圈的 ``read_by`` 是调用 ``read`` 时给的，同样不写。
    ``left_for`` 总是写。省掉的都推得回来；位置不在，这一种读不回圈。

    ``full=True`` 一样不省，是写给程序的：类后面跟着 ``@start,body_start,body_end,end`` 四个位置，每个圈的 ``read_by`` 都写。
    用 :func:`~quandian.sexp.from_sexp` 读回来，就是原来那棵树，不要原文。
    """
    return _to_sexp(text, span, span.attrs.get("read_by"), 0, full)


def _to_sexp(text: str, span: Span, default: str | None, indent: int, full: bool) -> str:
    positions = [f"@{span.start},{span.body_start},{span.body_end},{span.end}"] if full else []
    attr_parts = [
        f":{key} {_quote(value)}"
        for key, value in span.attrs.items()
        if key != "kind" and (full or key != "read_by" or value != default)
    ]
    opening = " ".join([span.attrs.get("kind", "span"), *positions, *attr_parts])
    inner_default = span.attrs.get("read_by", default)
    inner = [
        _to_sexp(text, item, inner_default, indent + 1, full)
        if isinstance(item, Span)
        else _quote(item.strip("\n"))
        for item in _body_items(text, span)
    ]
    separator = "\n" + "  " * (indent + 1) if "\n" in span.body(text) else " "
    return "(" + separator.join([opening, *inner]) + ")"


def _body_items(text: str, span: Span) -> Iterator[str | Span]:
    pos = span.body_start
    for child in [*span.children, None]:
        loose = text[pos : child.start if child else span.body_end]
        if loose.strip():
            yield loose
        if child:
            yield child
            pos = child.end


def _quote(value: str) -> str:
    return json.dumps(value, ensure_ascii=False)
