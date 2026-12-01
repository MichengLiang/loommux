"""一格的输出是什么、怎样取：一串分段，字与图按先后排着（:ref:`存：一串分段`、:ref:`取：各扇门各取所需`）。

翻译器照它把消息译成分段，kernel 对象、kernel 里的记录器与 ``Outputs`` 照它把分段并进一串，醒来那一页照它取终端的原文与块。
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any, TypedDict

# 模型的消息协议吃的位图；先后就是一个 bundle 带着几种时挑哪一种的次序（PIL 图同时给 PNG 与 JPEG，挑 PNG）。
BITMAPS = ("image/png", "image/jpeg", "image/webp", "image/gif")


class Display(TypedDict):
    """一张图：带着位图的那条展示消息交来的整个 bundle（MIME 类型到内容），原样。"""

    data: dict[str, Any]


type Segment = str | Display
"""一段输出：字（原样，带着程序写的转义码），或一张图。"""


@dataclass(frozen=True)
class Picture:
    """交出去的一张图：挑中的那一种位图，内容是 bundle 里的 base64 原样；``alt`` 是它的占位符（不带换行），再显示它时作
    ``text/plain`` 一起发出。"""

    mime: str
    data: str
    alt: str


def has_bitmap(data: Mapping[str, object]) -> bool:
    """这个 bundle 带不带位图：带的自成一段，不带的取 ``text/plain`` 并进字。"""

    return any(mime in data for mime in BITMAPS)


def append(parts: list[Segment], piece: Segment) -> None:
    """把一段并进一串：末段是字、来的也是字就接在末段上，否则新起一段；空字不留。

    原地改：``parts[-1] += text`` 让 Hypermorph 把它推导成末段的追加，观察者只收新长出来的一截。
    """

    if isinstance(piece, str):
        if not piece:
            return
        if parts and isinstance(parts[-1], str):
            parts[-1] += piece
            return
    parts.append(piece)


def joined(*runs: Iterable[Segment]) -> list[Segment]:
    """几串依次并成一串：接缝处的字接上，不出两段相邻的字。图段拷一份 bundle，不与来处共享。"""

    parts: list[Segment] = []
    for run in runs:
        for piece in run:
            append(parts, piece if isinstance(piece, str) else Display(data=dict(piece["data"])))
    return parts


def picture(display: Display) -> Picture | None:
    """一张图交给读图的人时挑哪一种位图；bundle 里没有位图时为 None。"""

    data = display["data"]
    for mime in BITMAPS:
        if isinstance(content := data.get(mime), str):
            return Picture(mime, content, placeholder(display).removesuffix("\n"))
    return None


def placeholder(display: Display) -> str:
    """一张图在终端里的样子：它的 ``text/plain`` 加一个换行，IPython 在终端里显示的就是它；没有时写它带的位图的 MIME 类型。"""

    data = display["data"]
    if isinstance(text := data.get("text/plain"), str):
        return text + "\n"
    mime = next((mime for mime in BITMAPS if mime in data), next(iter(data), "display"))
    return f"<{mime}>\n"


def terminal(parts: Iterable[Segment]) -> str:
    """一串分段在终端里的原文：图换成占位符，字原样，带着转义码。"""

    return "".join(piece if isinstance(piece, str) else placeholder(piece) for piece in parts)


def blocks(parts: Iterable[Segment]) -> list[str | Picture]:
    """一串分段按模态归块：连续的字合成一块，每张图自成一块；没有位图的图段取占位符并进字。不出空的字块。"""

    result: list[str | Picture] = []
    text = ""
    for piece in parts:
        chosen = None if isinstance(piece, str) else picture(piece)
        if chosen is None:
            text += piece if isinstance(piece, str) else placeholder(piece)
            continue
        if text:
            result.append(text)
            text = ""
        result.append(chosen)
    if text:
        result.append(text)
    return result


def pictures(parts: Iterable[Segment]) -> int:
    """一串里有几张图（带着位图的段）。"""

    return sum(1 for piece in parts if not isinstance(piece, str) and picture(piece) is not None)
