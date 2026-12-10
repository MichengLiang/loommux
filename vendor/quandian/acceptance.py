"""验收语言：Gherkin 那种“假如、当、那么”的验收场景，用中文关键词。整种写法就是下面一张表。"""

from quandian.lint import Check
from quandian.rules import AttachRule, Notation, SpanRule
from quandian.span import Span

tables: Notation = {
    "acceptance": (
        AttachRule(side="before", pattern=r"^[ \t]*@(?P<tag>\w+)\n"),
        SpanRule(
            extent="until_next", opener=r"^[ \t]*功能: (?P<name>.*)$", attrs={"kind": "feature"}
        ),
        SpanRule(
            extent="until_next", opener=r"^[ \t]*场景: (?P<name>.*)$", attrs={"kind": "scenario"}
        ),
        SpanRule(
            extent="until_next",
            opener=r"^[ \t]*(?P<keyword>假如|当|那么|而且) (?P<text>.*)$",
            attrs={"kind": "step"},
        ),
        SpanRule(
            extent="per_line",
            opener=r"^(?=[ \t]*\|)",
            continuation=r"^(?=[ \t]*\|)",
            attrs={"kind": "table"},
            read_by="nobody",
        ),
        SpanRule(
            extent="paired",
            opener=r'^[ \t]*"""$',
            closer=r'^[ \t]*"""$',
            attrs={"kind": "doc_string"},
            read_by="nobody",
        ),
    ),
}
entry = "acceptance"


def depth(span: Span) -> int | None:
    """功能最浅，场景其次，步骤最深。这是这种写法自己的约定，不是作者逐处写下的。"""
    return {"feature": 1, "scenario": 2, "step": 3}.get(span.attrs.get("kind", ""))


checks = (
    Check(
        "场景里要有一句“那么”",
        {"kind": "scenario"},
        lambda span, parent: all(child.attrs.get("keyword") != "那么" for child in span.children),
    ),
    Check("这个团队不用 @慢 这个标签", {"tag": "慢"}),
)
