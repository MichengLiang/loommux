"""文章体：一种揉出来的写法，整种写法就是下面几张表。

井号标题、星号强调、大于号引用与减号列表来自 Markdown，属性行与分割线代码块来自 AsciiDoc，``:名字:`` 前挂来自 reST。
"""

from quandian.lint import Check
from quandian.rules import AttachRule, Notation, SpanRule
from quandian.span import Span

attribute_line = AttachRule(side="before", pattern=r"^\[source,(?P<read_by>\w+)\]\n")
code_block_rule = SpanRule(
    extent="paired",
    opener=r"^----$",
    closer=r"^----$",
    attrs={"kind": "code_block"},
    read_by="nobody",
)

tables: Notation = {
    "block": (
        attribute_line,
        SpanRule(
            extent="until_next", opener=r"^(?P<hashes>#+) (?P<title>.*)$", attrs={"kind": "heading"}
        ),
        code_block_rule,
        SpanRule(
            extent="per_line", opener=r"^> ?", continuation=r"^> ?", attrs={"kind": "blockquote"}
        ),
        SpanRule(
            extent="per_line",
            opener=r"^- ",
            continuation=r"^(?:  |(?=\n+  ))",
            attrs={"kind": "list_item"},
        ),
        SpanRule(
            extent="unclaimed",
            opener=r"^(?=.*\S)",
            continuation=r"^(?=.*\S)",
            attrs={"kind": "paragraph"},
            read_by="inline",
        ),
    ),
    "inline": (
        # 转义不是另外的机关：一个圈住一个字的圈，身交给 ``nobody``。收尾符往回看，前面是反斜杠加一个字。
        SpanRule(
            extent="paired",
            opener=r"\\",
            closer=r"(?<=\\[\s\S])",
            attrs={"kind": "escape"},
            read_by="nobody",
        ),
        AttachRule(side="before", pattern=r":(?P<read_by>\w+):"),
        SpanRule(
            extent="paired", opener=r"`", closer=r"`", attrs={"kind": "code"}, read_by="nobody"
        ),
        SpanRule(extent="paired", opener=r"\*", closer=r"\*", attrs={"kind": "emphasis"}),
        SpanRule(extent="paired", opener=r"\[", closer=r"\]", attrs={"kind": "bracket"}),
        AttachRule(side="after", pattern=r"\((?P<destination>[^)\n]*)\)"),
    ),
    # 只认代码块的一张表。身交给它，里面的文字照样散着，套在里面的代码块却配得上。
    "fence": (attribute_line, code_block_rule),
    "ref": (
        SpanRule(
            extent="paired", opener=r"<", closer=r">", attrs={"kind": "target"}, read_by="nobody"
        ),
    ),
}
entry = "block"


def depth(span: Span) -> int | None:
    """标题有多深：作者写了几个井号。别的圈没有深浅。"""
    return len(span.attrs["hashes"]) if "hashes" in span.attrs else None


checks = (
    Check(
        "标题跳了级",
        {"kind": "heading"},
        lambda span, parent: parent is not None and (depth(span) or 0) - (depth(parent) or 0) > 1,
    ),
    Check("代码块没有关上", {"kind": "code_block"}, lambda span, parent: span.body_end == span.end),
)
