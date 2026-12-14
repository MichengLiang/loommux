"""环境的话的账：一个说话者在一格里说了多少，越过上界时它的话换成一条报告。

规则见 :ref:`环境的话的上界`。账按格记：格子跑着时记进这一格的账，信箱里的另记一本，交下一格时它就是那一格的账。账只回答“notices（或信箱）这一项此刻该是什么样”，写进状态的是 kernel 对象。上界为什么按
说话者、按格计，见 :ref:`环境的话：信封、上界与来源`。
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass

from loommux.contract import delivery
from loommux.contract.events import Notice

# 说话处的一行（traceback 样式）：没登记的说话者按它最里面那一帧的文件与函数认，同一个钩子换一行说话仍是它。
_FRAME = re.compile(r'File "(.*)", line \d+, in (.*)')

type Speaker = tuple[str, str]
"""一个说话者的认法：登记的名字，或说话处的文件与函数。"""

# 没看过的那一格的那一句说明占着的位置：没有哪个说话者认得成它。
_OPENING: Speaker = ("没看过的一格", "")


@dataclass
class _Said:
    """一个说话者在这一格说了多少；越过上界以后，报告照越线的那一句写。"""

    budget: int
    tokens: int = 0
    crossing: Notice | None = None


class Ledger:
    """一格里环境的话的账：每个说话者说了多少，与 notices 里每一条是谁说的（两者一一对应）。"""

    def __init__(self) -> None:
        self._said: dict[Speaker, _Said] = {}
        self._speakers: list[Speaker] = []
        # 刚听到的那一句让它的说话者越线时：（说话者, 这一格说了多少 token, 上界）。每听一句重新算，日志只记越线的那一刻。
        self.crossing: tuple[str, int, int] | None = None

    def room(self, notice: Notice) -> int:
        """听下这一句以后，它的说话者离上界还剩多少 token；负的就是会越线。只问，不记账。"""

        said = self._said.get(_speaker(notice))
        spent = 0 if said is None else said.tokens
        return (notice.budget or delivery.LIMIT) - spent - delivery.tokens(delivery.visible(notice.text))

    def precede(self, earlier: Ledger, opening: str, missed: Sequence[str], notices: Sequence[str]) -> list[str]:
        """上一格没有人读到的话接到这一格前面以后，notices 该是什么样。

        先是说明来处的一句 ``opening``，再是 ``missed``（``earlier`` 那一格的最后几句），然后是本来就有的。带来的算进各自说话者在
        这一格的账；``opening`` 不是谁说的，不算。
        """

        speakers = earlier._speakers[len(earlier._speakers) - len(missed) :]
        for speaker, text in zip(speakers, missed, strict=True):
            if speaker != _OPENING:
                said = self._said.setdefault(speaker, _Said(budget=earlier._said[speaker].budget))
                said.tokens += delivery.tokens(delivery.visible(text))
        self._speakers = [_OPENING, *speakers, *self._speakers]
        return [opening, *missed, *notices]

    def hear(self, notices: Sequence[str], notice: Notice, read: int = 0) -> tuple[list[str], int]:
        """听到一句话以后 notices 该是什么样，与其中开头的几句是读过的。

        越过上界的那一句到来时，这个说话者留下的话拿掉，在它第一句的位置换成一条报告；它之后再说的不留，报告里的数跟着长。

        ``read`` 是走开的人已经读到的句数（``Cell.unread``），读过的总是开头连着的一段。拿掉几句，后面的就往前挪，所以这个数一起重算；
        报告还没有人读过，排到读过的那一段后面，不混在里面（:ref:`没看过就过去了的一格`）。
        """

        key = _speaker(notice)
        self.crossing = None
        said = self._said.setdefault(key, _Said(budget=notice.budget or delivery.LIMIT))
        said.tokens += delivery.tokens(delivery.visible(notice.text))
        current = list(notices)
        if said.crossing is not None:
            current[self._speakers.index(key)] = _report(said.crossing, said.tokens, said.budget)
            return current, read
        if said.tokens <= said.budget:
            self._speakers.append(key)
            return [*current, notice.text], read
        said.crossing = notice
        self.crossing = (key[1] or "认不出的说话者", said.tokens, said.budget)
        # 它第一句之前的都是别人的：拿掉它的话以后，那个位置的下标不变。
        first = self._speakers.index(key) if key in self._speakers else len(self._speakers)
        read = sum(speaker != key for speaker in self._speakers[:read])
        kept = [(text, speaker) for text, speaker in zip(current, self._speakers, strict=True) if speaker != key]
        kept.insert(max(first, read), (_report(notice, said.tokens, said.budget), key))
        self._speakers = [speaker for _, speaker in kept]
        return [text for text, _ in kept], read


def _speaker(notice: Notice) -> Speaker:
    """认出说话者：登记的名字；没登记时说话处最里面那一帧的文件与函数；两样都没有的，都算同一个认不出的。"""

    if notice.speaker is not None:
        return ("名字", notice.speaker)
    if not notice.spoke:
        return ("地方", "")
    innermost = notice.spoke[-1]
    return ("地方", f"{match[1]}:{match[2]}" if (match := _FRAME.fullmatch(innermost)) else innermost)


def _report(notice: Notice, tokens: int, budget: int) -> str:
    """说话者越过上界时留下的那一条：像 traceback 一样列出说话与登记的地方，读的人与写工具的人顺着它找得到。"""

    who = "没有登记的说话者" if notice.speaker is None else f"「{notice.speaker}」"
    whose = "默认" if notice.budget is None else "登记时给的"
    lines = [f"⚠ 环境的话越过上界：{who}在这一格说了 {tokens:,} token，上界 {budget:,}（{whose}）；它在这一格说的话没有留下。"]
    lines += ["说话的地方：", *(f"  {line}" for line in notice.spoke)] if notice.spoke else ["说话的地方：不知道"]
    if notice.registered:
        lines += ["登记的地方：", *(f"  {line}" for line in notice.registered)]
    return "\n".join(lines)
