"""起头：一条正则的一处匹配可能从哪儿起，从正则自己推出来。

读的机器找“眼下往后最早的一处”时，每一样只在它可能起头的地方试（``docs/explanation/design.rst`` 的“一台机器”）。
一个头可能从哪儿起，表里已经写着：``^`` 开头的只在行首，字面符号开头的只在那个字出现的地方，``\\A`` 只在这段字的开头。
这里把它读出来；推不出的交回 None，机器对它从眼下往后一处一处找。候选起点只能多不能少：多了只是多试几处，少了就漏掉一处。
"""

import importlib
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from functools import cache
from typing import Protocol, runtime_checkable

# constraint: 用 re 自己的解析树来推，不另写一个解析器：只有它和 re 认的是同一条正则。手写的在字符类里的 ]、转义、
#   内联标志这些边角上会和 re 不一致，推错一处就漏掉一个起点，读出来的就变了。re._parser 不是公开的接口，typeshed 里也没有它，
#   所以按名字取模块；Python 的版本由工作区钉住，tests/test_starts.py 拿各张表的正则守着。 @0d8f15cb
_parser = importlib.import_module("re._parser")
_sre = importlib.import_module("re._constants")

# 字符类里的字不多于这么多个，才把它们一个个当候选；再多，挨个去找还不如往后一处一处找。
_FEW_CHARS = 16


@dataclass(frozen=True)
class Starts:
    """一处匹配可能起头的地方：行首、这段字的开头、某几个字所在的地方，合其中之一就是候选。"""

    line: bool = False
    text_start: bool = False
    chars: frozenset[str] = frozenset()

    def __or__(self, other: "Starts") -> "Starts":
        return Starts(
            self.line or other.line, self.text_start or other.text_start, self.chars | other.chars
        )


@runtime_checkable
class _Tree(Protocol):
    """re 解析出的一段：``data`` 是一串（操作，参数）。"""

    data: list[object]


# 一项能从哪儿起（None 是推不出），以及它能不能什么都不占：能的话，后面那一项也可能是起头。
type _Found = tuple[Starts | None, bool]
_UNKNOWN: _Found = (None, False)
_ZERO_WIDTH: _Found = (Starts(), True)


@cache
def starts(pattern: re.Pattern[str]) -> Starts | None:
    """这条正则的一处匹配可能从哪儿起；推不出时交回 None。

    正则都按多行模式编译（``reader.py`` 的 ``_compiled``），所以 ``^`` 就是行首。不分大小写的正则一律推不出。
    """
    if pattern.flags & re.IGNORECASE:
        return None
    found, can_be_empty = _sequence(_parser.parse(pattern.pattern, pattern.flags).data)
    return None if can_be_empty else found


def next_start(text: str, where: Starts, q: int, end: int) -> int | None:
    """在 ``[q, end)`` 里的下一个候选起点；这一段里没有了就交回 None。

    只找到 ``end`` 为止：后文里不出现的字，越过界去找，每位读者都要找到这段字的末尾。
    几样候选之间也是这样：``q`` 自己就是候选，就是它；不是，先找到的那一处就是找下一样的界。
    """
    if q >= end:
        return None
    if (where.text_start and q == 0) or (where.line and (q == 0 or text[q - 1] == "\n")):
        return q
    bound = end
    if where.line and (newline := text.find("\n", q, bound - 1)) >= 0:
        bound = newline + 1
    for char in where.chars:
        if (at := text.find(char, q, bound)) >= 0:
            bound = at
    return bound if bound < end else None


def _sequence(nodes: Iterable[object]) -> _Found:
    """一串挨着的项：头一项若能什么都不占，起头还可能在下一项，一路并上去。"""
    gathered = Starts()
    for node in nodes:
        match node:
            case (op, argument) if op in _BY_OP:
                found, can_be_empty = _BY_OP[op](argument)
            case _:
                return _UNKNOWN
        if found is None:
            return _UNKNOWN
        gathered |= found
        if not can_be_empty:
            return gathered, False
    return gathered, True


def _literal(argument: object) -> _Found:
    return (
        (Starts(chars=frozenset({chr(argument)})), False) if isinstance(argument, int) else _UNKNOWN
    )


def _char_class(argument: object) -> _Found:
    """只由字面的字与小区间组成的字符类：那几个字就是候选。取反的、带类别的推不出。"""
    chars: set[str] = set()
    for member in argument if isinstance(argument, list) else ():
        match member:
            case (_sre.LITERAL, code) if isinstance(code, int):
                chars.add(chr(code))
            case (_sre.RANGE, (low, high)) if (
                isinstance(low, int) and isinstance(high, int) and high - low < _FEW_CHARS
            ):
                chars.update(chr(code) for code in range(low, high + 1))
            case _:
                return _UNKNOWN
    return (Starts(chars=frozenset(chars)), False) if 0 < len(chars) <= _FEW_CHARS else _UNKNOWN


def _at(argument: object) -> _Found:
    """``^`` 与 ``\\A`` 定下起头的位置；别的零宽的（``$``、``\\b``）不定，起头看后面那一项。"""
    if argument == _sre.AT_BEGINNING:
        return Starts(line=True), False
    if argument == _sre.AT_BEGINNING_STRING:
        return Starts(text_start=True), False
    return _ZERO_WIDTH


def _assert(argument: object) -> _Found:
    """往前看从同一处起，看的那一段定得下起头就用它的；往回看不定，起头看后面那一项。"""
    match argument:
        case (1, body) if isinstance(body, _Tree):
            found, can_be_empty = _sequence(body.data)
            if found is not None and not can_be_empty:
                return found, False
    return _ZERO_WIDTH


def _assert_not(argument: object) -> _Found:
    """往前往后看“不是”什么，只是多一道限制，起头看后面那一项。"""
    return _ZERO_WIDTH


def _subpattern(argument: object) -> _Found:
    match argument:
        case (_, add_flags, _, body) if (
            isinstance(add_flags, int) and isinstance(body, _Tree) and not add_flags & re.IGNORECASE
        ):
            return _sequence(body.data)
    return _UNKNOWN


def _atomic_group(argument: object) -> _Found:
    return _sequence(argument.data) if isinstance(argument, _Tree) else _UNKNOWN


def _branch(argument: object) -> _Found:
    """几支取并集；有一支能什么都不占，这一项就能。"""
    match argument:
        case (_, alternatives) if isinstance(alternatives, list):
            gathered, any_empty = Starts(), False
            for alternative in alternatives:
                if not isinstance(alternative, _Tree):
                    return _UNKNOWN
                found, can_be_empty = _sequence(alternative.data)
                if found is None:
                    return _UNKNOWN
                gathered, any_empty = gathered | found, any_empty or can_be_empty
            return gathered, any_empty
    return _UNKNOWN


def _repeat(argument: object) -> _Found:
    """重复：最少零次的，这一项能什么都不占。"""
    match argument:
        case (low, high, body) if (
            isinstance(low, int) and isinstance(high, int) and isinstance(body, _Tree)
        ):
            if high == 0:
                return _ZERO_WIDTH
            found, can_be_empty = _sequence(body.data)
            return (found, can_be_empty or low == 0) if found is not None else _UNKNOWN
    return _UNKNOWN


# 表里没有的操作（任意一个字、取反的字、回引、按条件的组……）一律推不出。
_BY_OP: dict[object, Callable[[object], _Found]] = {
    _sre.LITERAL: _literal,
    _sre.IN: _char_class,
    _sre.AT: _at,
    _sre.ASSERT: _assert,
    _sre.ASSERT_NOT: _assert_not,
    _sre.SUBPATTERN: _subpattern,
    _sre.ATOMIC_GROUP: _atomic_group,
    _sre.BRANCH: _branch,
    _sre.MAX_REPEAT: _repeat,
    _sre.MIN_REPEAT: _repeat,
    _sre.POSSESSIVE_REPEAT: _repeat,
}
