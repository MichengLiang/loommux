"""记账：一行日期开头的一笔账，后面每行缩进写一条分录。整种写法就是下面两张表。

写法取自 hledger 的日记账（hledger 1.52 手册的“journal format”，https://hledger.org/hledger.html ，访问于 2026-11-28）里的一小块：
一笔账从顶格的日期起，后面跟着描述；分录行以至少一个空格或 tab 开头；账户名里可以有单个空格，所以后面还有金额时，
要隔两个以上空格；顶格的 ``;`` 或 ``#`` 开一行注释，分录后面的 ``;`` 也是。币种、状态记号、代码与价格这里不认，金额只写十进制数。

读出来的金额是作者写下的一串字。一笔账的金额加起来是不是零，要先把字当成数，是读完以后检查表的规矩。
"""

import re
from decimal import Decimal

from quandian.lint import Check
from quandian.rules import Notation, SpanRule
from quandian.span import Span

tables: Notation = {
    "ledger": (
        SpanRule(
            extent="paired",
            opener=r"^[;#]",
            closer=r"$",
            attrs={"kind": "comment"},
            read_by="nobody",
        ),
        # 头把日期与描述那一整行认走；描述到行尾或分号为止。后面每行开头的空白是这一行的记号，宽窄不限。
        SpanRule(
            extent="per_line",
            opener=r"^(?P<date>\d{4}-\d{2}-\d{2})(?:[ \t]+(?P<description>[^;\n]*[^;\s]))?[ \t]*",
            continuation=r"^[ \t]+",
            attrs={"kind": "transaction"},
            read_by="postings",
        ),
    ),
    "postings": (
        # 账户名里可以有单个空格，两个以上空格才把金额隔开；单空格时金额并进账户名，hledger 立那条规矩就是为此。
        SpanRule(
            extent="paired",
            opener=r"^(?P<account>[^\s;](?:[^\n;]*?[^\s;])??)"
            r"(?: {2,}(?P<amount>[^\s;](?:[^\n;]*?[^\s;])?))?[ \t]*(?=;|$)",
            closer=r"",
            attrs={"kind": "posting"},
        ),
        SpanRule(
            extent="paired",
            opener=r";",
            closer=r"$",
            attrs={"kind": "comment"},
            read_by="nobody",
        ),
    ),
}
entry = "ledger"

_NUMBER = re.compile(r"-?\d+(?:\.\d+)?")


def _amounts(transaction: Span) -> list[str | None]:
    """一笔账里每条分录写下的金额；没写的是 None。"""
    return [
        child.attrs.get("amount")
        for child in transaction.children
        if child.attrs.get("kind") == "posting"
    ]


def _is_number(amount: str) -> bool:
    return _NUMBER.fullmatch(amount) is not None


def _unbalanced(transaction: Span, parent: Span | None) -> bool:
    """金额都写了、都是数，加起来却不是零。只有一条没写时，它由其余推出，不报；有读不成数的，由另一条报。"""
    amounts = _amounts(transaction)
    if None in amounts:
        return False
    written = [amount for amount in amounts if amount is not None]
    if not all(_is_number(amount) for amount in written):
        return False
    # 用 Decimal 加：作者写的是十进制的字，当成浮点数，0.1 + 0.2 抵不掉 0.3。
    return sum((Decimal(amount) for amount in written), Decimal(0)) != 0


def _more_than_one_left_out(transaction: Span, parent: Span | None) -> bool:
    return _amounts(transaction).count(None) > 1


def _not_a_number(posting: Span, parent: Span | None) -> bool:
    return "amount" in posting.attrs and not _is_number(posting.attrs["amount"])


checks = (
    Check("这笔账借贷不平", {"kind": "transaction"}, _unbalanced),
    Check("不止一条分录没写金额", {"kind": "transaction"}, _more_than_one_left_out),
    Check("金额不是一个数", {"kind": "posting"}, _not_a_number),
)
