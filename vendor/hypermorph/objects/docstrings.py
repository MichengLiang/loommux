"""命令与对象说明的结构：摘要、解释与字段，由写说明的那套方言的读者切（:ref:`说明有结构：切一次，原样交出`）。

说明照 docparts 的方言写，读它的是书帖的 ``quire.rest.notation`` 的表：圈点照表把说明读成带位置的圈，这里按圈的位置从原文切下
每一段，行内的记号原样留着。认的字段只有落进描述的那几种；别的字段（``:ivar``、``:meta``……）、写给不存在参数的
``:param`` 与字段之后又写的正文，都留在解释里，不丢。
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from functools import cache
from inspect import cleandoc
from types import MappingProxyType
from typing import TYPE_CHECKING

from .descriptors import Raised

if TYPE_CHECKING:
    from quandian import Span

_RETURN_FIELDS = frozenset({"returns", "return"})
_RAISE_FIELDS = frozenset({"raises", "raise"})


@dataclass(frozen=True, slots=True)
class Explained:
    """一份说明切开以后的样子；每一段都是原文。

    :ivar summary: 第一行；说明以字段开头、没有一句话时为 ``None``。
    :ivar explanation: 摘要之后、除去认得的字段以外的原文；什么都不剩时为 ``None``。
    :ivar parameters: 参数名到它那一句 ``:param`` 的全文，续行合在里面、去掉了公共缩进。
    :ivar returns: ``:returns:`` 的全文。
    :ivar raises: ``:raises 异常名:`` 一条一项，按写下的先后。
    """

    summary: str | None = None
    explanation: str | None = None
    parameters: Mapping[str, str] = field(default_factory=dict)
    returns: str | None = None
    raises: tuple[Raised, ...] = ()


@cache
def explain(doc: str | None, names: frozenset[str] = frozenset()) -> Explained:
    """把一份说明切成摘要、解释与字段，每一段是原文。

    描述对象时，命令与对象的说明由它切；应用投影自己的东西（门上的路由、普通函数做成的命令）时也用它，切法只有这一份
    （:ref:`说明有结构：切一次，原样交出`）。认的字段是 ``:param 名字:``、``:returns:``、``:raises 异常名:``；``:type``、
    ``:rtype`` 写的是类型，切掉不留；别的字段、写给不在 ``names`` 里的名字的 ``:param``、字段之后又写的正文，都留在解释里。
    行内的记号原样留着。结果按参数缓存。

    :param doc: 已经去掉公共缩进的说明（``inspect.getdoc`` 的结果）；``None`` 或空串得到空的 :class:`Explained`。
    :param names: 这份说明所属的函数的参数名，``*args``、``**kwargs`` 写名字本身；写给别的名字的 ``:param`` 留在解释里。
        要能缓存，所以是 ``frozenset``。
    :returns: 切开的说明。
    """

    if not doc:
        return Explained()
    # 方言的读者随 quire 而来，导入要十几毫秒；只在描述一个类、要切它的说明时才用得到（导入：包根是目录）。它只导入圈点，不带投影器。
    from quire.rest.notation import read_article

    spans = read_article(doc).tree.children
    fields = _Fields(doc, names)
    for span in spans:
        if span.attrs.get("kind") == "field":
            fields.take(span)
    cut = fields.cut
    summary = None
    if spans and spans[0].attrs.get("kind") == "paragraph":
        line = doc[spans[0].body_start :].split("\n", 1)[0]
        summary = line.strip() or None
        cut.append((spans[0].body_start, spans[0].body_start + len(line)))
    # 结果按参数缓存、交给每一位调用方：参数表交只读视图，一位改不了别人拿到的那一份。
    return Explained(summary, _remaining(doc, cut), MappingProxyType(fields.parameters), fields.returns, tuple(fields.raises))


class _Fields:
    """一份说明里落进描述的字段，与切走它们的范围。"""

    def __init__(self, doc: str, names: frozenset[str]) -> None:
        self.doc = doc
        self.names = names
        self.parameters: dict[str, str] = {}
        self.returns: str | None = None
        self.raises: list[Raised] = []
        self.cut: list[tuple[int, int]] = []

    def take(self, span: Span) -> None:
        """认得这个字段就收下并记下切走的范围；不认得的留在原文里。"""

        kind, _, rest = span.attrs.get("field", "").partition(" ")
        text = cleandoc(span.body(self.doc)).strip()
        name = rest.strip().lstrip("*")
        if kind == "param" and name in self.names:
            self.parameters[name] = text
        elif kind in _RETURN_FIELDS and not rest:
            self.returns = text or None
        elif kind in _RAISE_FIELDS:
            self.raises.append(Raised(rest.strip() or None, text))
        # :type 与 :rtype 写的是类型，类型从注解读：切掉不留。别的字段不认得，留在解释里。
        elif not (kind == "rtype" or (kind == "type" and name in self.names)):
            return
        # 连同这一行的换行一起切：相邻的几个字段切走以后不留空行。
        self.cut.append((span.start, span.end + (self.doc[span.end : span.end + 1] == "\n")))


def _remaining(doc: str, cut: list[tuple[int, int]]) -> str | None:
    """原文去掉切走的几段以后剩下的：切出来的空行并成一个，开头结尾的空白去掉。"""

    pieces: list[str] = []
    position = 0
    for start, end in sorted(cut):
        pieces.append(doc[position:start])
        position = max(position, end)
    pieces.append(doc[position:])
    text = re.sub(r"\n[ \t]*(\n[ \t]*)+\n", "\n\n", "".join(pieces)).strip()
    return text or None
