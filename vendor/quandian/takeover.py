"""接手：圈的里面请不在表里的读者来读。读完以后的又一步，和认亲、查并排。"""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace

from quandian.reader import make_span, place
from quandian.span import Span


@dataclass(frozen=True)
class ForeignReader:
    """接手表里的一行：身上有 ``pattern`` 这几条属性、记着 ``left_for`` 的圈，请 ``read`` 来读。

    记着 ``left_for`` 的圈，身还没人读（:class:`~quandian.span.Span`）。模式里常写的就是这一条，比如 ``{"left_for": "python"}``；
    也可以只写类，或者两样一起。

    ``read`` 守的约定和表上的读者一样：拿到的只有身里看得见的字（各行开头的记号已经遮住），从头读起，
    交回这段字上的圈。圈的四个位置从这段字的第一个字数起；孩子按先后排着，互不相交，都落在上级的身里。
    换回原文里的位置是 :func:`take_over` 的事。来读的也可以是一张表：把“拿这张表读这段字、交回最外面那个圈的孩子”包成 ``read`` 就是。

    读不成的时候怎么办，由写 ``read`` 的人定：它可以交回一个说 ``unreadable`` 的圈，检查表按属性取得到。
    """

    pattern: Mapping[str, str]
    read: Callable[[str], Sequence[Span]]


def take_over(text: str, span: Span, readers: Sequence[ForeignReader]) -> Span:
    """让外来的读者接手树上留着没人读的身，交回一棵新树；原来那棵不动。

    一个圈够格，要两条都成立：它记着 ``left_for``，也就是身交给的那个名字没有登记成表、身还没人读；它的属性含着某一位读者的 ``pattern``。
    表里写了 ``measure_by`` 的圈也在其中：它的范围是靠一张表量出来的，量的时候读出来的圈没有留，记的仍是 ``left_for``。
    几位读者都对得上时，按 ``readers`` 里的先后，头一位来读。读者交回的圈换成原文里的位置，身里的记号放回这些圈里该在的地方；
    交回的圈里不再找别的读者。接过的圈改记 ``read_by``，名字不变：拿交回的树再接一遍，它不会被重读。

    读者抛出的异常原样往外走：读不成的时候交回什么，是读者自己的话。
    """
    reader = _reader_for(span, readers)
    if reader is None:
        return replace(span, children=[take_over(text, child, readers) for child in span.children])
    visible, origins = _visible(text, span)
    children = [_to_source(guest, origins) for guest in reader.read(visible)]
    for marker in span.children:
        place(children, marker)
    attrs = {("read_by" if key == "left_for" else key): value for key, value in span.attrs.items()}
    return replace(span, attrs=attrs, children=children)


def _reader_for(span: Span, readers: Sequence[ForeignReader]) -> ForeignReader | None:
    if "left_for" not in span.attrs:
        return None
    return next(
        (reader for reader in readers if reader.pattern.items() <= span.attrs.items()), None
    )


def _visible(text: str, span: Span) -> tuple[str, list[int]]:
    """身里除掉各行记号以后连成的字，和这段字的每个位置在原文里是第几个字（末尾多一格）。

    没人读的身里，孩子只有遮住的记号：它们当初都圈成了 ``marker`` 留在原处，所以读完以后照样拼得出里面那位读者该看到的字。
    """
    origins = [
        pos
        for pos in range(span.body_start, span.body_end)
        if not any(marker.start <= pos < marker.end for marker in span.children)
    ]
    return "".join(text[pos] for pos in origins), [
        *origins,
        origins[-1] + 1 if origins else span.body_start,
    ]


def _to_source(guest: Span, origins: Sequence[int]) -> Span:
    children = [_to_source(child, origins) for child in guest.children]
    return make_span(
        origins,
        guest.start,
        guest.body_start,
        guest.body_end,
        guest.end,
        dict(guest.attrs),
        children,
    )
