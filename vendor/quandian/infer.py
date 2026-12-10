"""推：从作者写下的话和位置，推出没有写下来的关系。"""

from collections.abc import Callable
from dataclasses import replace

from quandian.span import Span


def nest(span: Span, depth: Callable[[Span], int | None]) -> Span:
    """让并排的圈按深浅认出上下级，交回一棵新树；原来那棵不动。

    读出来的时候，带级别的圈（标题之类）是并排的：切的时候不看级别。``depth`` 说一个圈有多深，没有级别的交回 None。
    每个带级别的圈归到它前面最近的、比它浅的那一个下面，上级的范围随之撑到最后一个下级的末尾。
    级别跳着写也照这条规矩挂，中间不补什么。
    """
    top: list[Span] = []
    open_spans: list[tuple[int, Span]] = []
    for child in (nest(child, depth) for child in span.children):
        level = depth(child)
        while level is not None and open_spans and open_spans[-1][0] >= level:
            _stretch(open_spans.pop()[1])
        (open_spans[-1][1].children if open_spans and level is not None else top).append(child)
        if level is not None:
            open_spans.append((level, child))
    for _, parent in reversed(open_spans):
        _stretch(parent)
    return replace(span, children=top)


def _stretch(parent: Span) -> None:
    if parent.children:
        parent.body_end = parent.end = max(parent.end, parent.children[-1].end)
