"""环境的话：一句话归哪一格，没有人读到的怎样带到下一格，读到了第几句，一个说话者在一格里说了多少。

规则都在 :class:`Correspondence` 里。它只回答“notices、mailbox、heard 这几项此刻该是什么样”，写进状态与日志的是 kernel 对象，所以不必起 Runtime 就能问它。
归哪一格与读没读过为什么分开记，上界为什么按说话者、按格计，两种话为什么分开记，见 :ref:`环境的话：信封、上界与来源`；带到下一格见 :ref:`没看过就过去了的一格`；
准确的规则见 :ref:`环境的话的上界`。
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import NamedTuple

from loommux.contract import delivery
from loommux.contract.events import Notice
from loommux.contract.names import input_coordinate
from loommux.keeper.kernel_object.state import Cell, Word

# 说话处的一行（traceback 样式）：没登记的说话者按它最里面那一帧的文件与函数认，同一个钩子换一行说话仍是它。
_FRAME = re.compile(r'File "(.*)", line \d+, in (.*)')

type Account = tuple[str, str, bool]
"""一本账：谁说的（登记的名字，或说话处的文件与函数），记的是叫醒人的话还是不叫的。"""


class Crossing(NamedTuple):
    """一个说话者刚刚越过了上界。"""

    speaker: str
    tokens: int
    """这一格说了多少。"""
    budget: int


class Heard(NamedTuple):
    """听到一句以后，两项各该是什么样；这一句让它的说话者越线时，连同越线的那一笔。"""

    notices: list[Word]
    mailbox: list[Word]
    crossing: Crossing | None


class Correspondence:
    """一台 kernel 上环境的话的来往，跨重启活着：每一句的号，与这一格、信箱各一本账。

    方法收状态此刻的样子，交回该是什么样。格子跑着时说的归这一格；没有格子在跑时（上一格结束以后、重启之后还没交格子）说的放进信箱，交下一格时整批归
    那一格，账也跟着：送过去的话算进那一格的上界（loommux#021）。
    """

    def __init__(self) -> None:
        # 说过几句；每一句的号按它编，重启不归零。事务回滚不退回它，最多跳过一个号。
        self._count = 0
        self._cell = _Ledger()
        self._mailbox = _Ledger()

    def room(self, notice: Notice, *, running: bool) -> int:
        """听下这一句以后，它的说话者离上界还剩多少 token；负的就是会越线。只问，不记账。``running`` 同 :meth:`hear`。"""

        return (self._cell if running else self._mailbox).room(notice)

    def hear(self, notice: Notice, notices: list[Word], mailbox: list[Word], *, running: bool) -> Heard:
        """听到一句。``running`` 说此刻有没有格子在跑：有，归这一格；没有，进信箱。"""

        self._count += 1
        if running:
            notices, crossing = self._cell.hear(notices, notice, self._count)
        else:
            mailbox, crossing = self._mailbox.hear(mailbox, notice, self._count)
        return Heard(notices, mailbox, crossing)

    def next_cell(
        self, last: Cell | None, notices: Sequence[Word], mailbox: Sequence[Word], *, heard: int, interrupted: bool
    ) -> tuple[list[Word], list[Word]]:
        """交进来新的一格：信箱里的整批成为它的话，信箱清空；``last`` 那里没有人读到的接在最前。交回新的 ``notices`` 与 ``mailbox``。

        ``last`` 是就要过去的那一格，``interrupted`` 说它是不是被使用者中断的。
        """

        carried = [*self._unheard(last, notices, heard=heard, interrupted=interrupted), *mailbox]
        self._cell, self._mailbox = self._mailbox, _Ledger()
        return carried, []

    def next_life(
        self, last: Cell | None, notices: Sequence[Word], mailbox: Sequence[Word], *, heard: int, interrupted: bool
    ) -> tuple[list[Word], list[Word]]:
        """新的一生就绪，还没有交过格子：上一生最后一格的话随它清空，没有人读到的回到信箱，等这一生的第一格。参数与交回的同 :meth:`next_cell`。"""

        carried = [*self._unheard(last, notices, heard=heard, interrupted=interrupted), *mailbox]
        self._cell = _Ledger()
        return [], carried

    def read_to(self, heard: int, number: int) -> int:
        """原来读到 ``heard``，有人说读到了 ``number``：现在算读到第几句。

        只升不降：几位读者一先一后地报，晚到的小号不把读过的变回没读过（:ref:`有话到了：第三个先回来的条件`）。不超过说过的最后一句：还没说出口的话，谁也没读过。
        """

        return max(heard, min(number, self._count))

    def _unheard(self, last: Cell | None, notices: Sequence[Word], *, heard: int, interrupted: bool) -> list[Word]:
        """``last`` 就要过去了，它那里要带走的话，账也带到信箱那一本。

        欠着一页的，先说一声是哪一格，再把没读到的全带上（:ref:`没看过就过去了的一格`）。不欠的，只带叫醒人的：平常的话随它过去
        （:ref:`有话到了：第三个先回来的条件`）。
        """

        if last is None:
            return []
        missed = [word for word in notices if word["number"] > heard and (last["owed"] or word["wakes"])]
        self._mailbox.bring(self._cell, missed)
        return [*(self._opening(last, interrupted=interrupted, more=bool(missed)) if last["owed"] else []), *missed]

    def _opening(self, last: Cell, *, interrupted: bool, more: bool) -> list[Word]:
        """替欠着一页的那一格说的那一句；``more`` 说后面有没有漏掉的话。

        中断它的人已经不要它了，随上一生丢了的也没有输出可看：这两种没有漏掉的话就不提。
        """

        if not more and (interrupted or last["status"] == "lost"):
            return []
        where = input_coordinate(last["ticket"], last["number"])
        match last["status"]:
            case "lost":
                said = f"↩ {where} 没跑完就随上一生丢了，那一页你没有看到"
            case "aborted":
                said = f"↩ {where} 没有执行，kernel 中止了它，那一页你没有看到"
            case status:
                how = "被中断了" if interrupted else "出错了" if status == "error" else "跑完了"
                said = f"↩ {where} {how}，你还没看过：输出在 Out[{last['number']}]"
        if more:
            said += "。它那一页上还有这些话："
        self._count += 1
        # 读的人自己先走的，不用为这一句把他从下一格叫回来。
        return [Word(number=self._count, text=said, wakes=False)]


@dataclass
class _Said:
    """一本账上说了多少；越过上界以后，报告照越线的那一句写。"""

    budget: int
    tokens: int = 0
    crossing: Notice | None = None


class _Ledger:
    """一格里环境的话的账：每个说话者两种话各说了多少，与每一句（按号）记在哪一本上。"""

    def __init__(self) -> None:
        self._said: dict[Account, _Said] = {}
        # 只记说话者说的：没看过的那一格的那一句说明不是谁说的，不在里面。
        self._accounts: dict[int, Account] = {}

    def room(self, notice: Notice) -> int:
        """听下这一句以后，它那一本账离上界还剩多少 token；负的就是会越线。只问，不记账。"""

        said = self._said.get(_account(notice))
        spent = 0 if said is None else said.tokens
        return (notice.budget or delivery.LIMIT) - spent - delivery.tokens(delivery.visible(notice.text))

    def bring(self, earlier: _Ledger, missed: Sequence[Word]) -> None:
        """``earlier`` 那一格里没有人读到的 ``missed`` 带到这一格来：算进各自在这一格的那一本账，号不变。"""

        for word in missed:
            if (account := earlier._accounts.get(word["number"])) is None:
                continue
            self._accounts[word["number"]] = account
            said = self._said.setdefault(account, _Said(budget=earlier._said[account].budget))
            said.tokens += delivery.tokens(delivery.visible(word["text"]))

    def hear(self, words: Sequence[Word], notice: Notice, number: int) -> tuple[list[Word], Crossing | None]:
        """听到一句话（它的号是 ``number``）以后，这一项该是什么样；这一句刚好越线时，连同越线的那一笔，已经越过的不再交。

        越过上界的那一句到来时，这个说话者留下的同一种话拿掉，在第一句的位置换成一条报告；之后再说的这一种不留，报告里的数跟着长。报告是一句
        新的话，用越线那一句的号：读的人读过的是被拿掉的那几句。之后数再长，号不变，读过报告的人不会为它再被叫醒一次。叫不叫，同它替的那几句。
        """

        account = _account(notice)
        said = self._said.setdefault(account, _Said(budget=notice.budget or delivery.LIMIT))
        said.tokens += delivery.tokens(delivery.visible(notice.text))
        mine = [word for word in words if self._accounts.get(word["number"]) == account]
        if said.crossing is not None:
            text = _report(said.crossing, said.tokens, said.budget)
            return [Word(number=word["number"], text=text, wakes=word["wakes"]) if word in mine else word for word in words], None
        self._accounts[number] = account
        if said.tokens <= said.budget:
            return [*words, Word(number=number, text=notice.text, wakes=notice.wakes)], None
        said.crossing = notice
        report = Word(number=number, text=_report(notice, said.tokens, said.budget), wakes=notice.wakes)
        # 它第一句之前的都是别人的：拿掉它的话以后，那个位置的下标不变。
        first = words.index(mine[0]) if mine else len(words)
        kept = [word for word in words if word not in mine]
        return [*kept[:first], report, *kept[first:]], Crossing(account[1] or "认不出的说话者", said.tokens, said.budget)


def _account(notice: Notice) -> Account:
    """认出这一句记在哪一本上。说话者认登记的名字；没登记时认说话处最里面那一帧的文件与函数；两样都没有的，都算同一个认不出的。"""

    if notice.speaker is not None:
        return ("名字", notice.speaker, notice.wakes)
    if not notice.spoke:
        return ("地方", "", notice.wakes)
    innermost = notice.spoke[-1]
    return ("地方", f"{match[1]}:{match[2]}" if (match := _FRAME.fullmatch(innermost)) else innermost, notice.wakes)


def _report(notice: Notice, tokens: int, budget: int) -> str:
    """说话者越过上界时留下的那一条：像 traceback 一样列出说话与登记的地方，读的人与写工具的人顺着它找得到。"""

    who = "没有登记的说话者" if notice.speaker is None else f"「{notice.speaker}」"
    whose = "默认" if notice.budget is None else "登记时给的"
    # 说清是哪一种：它的另一种话照样留着，写工具的人凭它找得到该改的是哪几句。
    kind = "叫醒人的话" if notice.wakes else "不叫醒人的话"
    lines = [f"⚠ 环境的话越过上界：{who}在这一格说了 {tokens:,} token {kind}，上界 {budget:,}（{whose}）；这些话没有留下。"]
    lines += ["说话的地方：", *(f"  {line}" for line in notice.spoke)] if notice.spoke else ["说话的地方：不知道"]
    if notice.registered:
        lines += ["登记的地方：", *(f"  {line}" for line in notice.registered)]
    return "\n".join(lines)
