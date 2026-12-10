"""查：写得合不合规矩，是读完以后的事。规矩是一张表，换一个团队只换这张表。"""

from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass

from quandian.span import Span


@dataclass(frozen=True)
class Check:
    """检查表里的一行：身上有 ``pattern`` 这几条属性的圈，若是 ``fails``，就报 ``message`` 这句话。

    ``fails`` 拿到这个圈和它的上级（最外面的圈没有上级）。不写它，身上有这几条属性就报。
    """

    message: str
    pattern: Mapping[str, str]
    fails: Callable[[Span, Span | None], bool] | None = None


def check(text: str, root: Span, checks: Sequence[Check]) -> list[str]:
    """拿检查表把整棵树过一遍，交回每一处不合规矩的地方：第几行，哪一句说法。

    树照样是完整的：读的时候什么都没有拒绝，这里只是报告。
    """
    return [
        f"第 {text.count('\n', 0, span.start) + 1} 行：{entry.message}"
        for span, parent in _walk(root, None)
        for entry in checks
        if entry.pattern.items() <= span.attrs.items()
        and (entry.fails is None or entry.fails(span, parent))
    ]


def _walk(span: Span, parent: Span | None) -> Iterator[tuple[Span, Span | None]]:
    yield span, parent
    for child in span.children:
        yield from _walk(child, span)
