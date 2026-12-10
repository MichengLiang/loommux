"""读：整篇是一个圈；圈的身交给一张表，表在里面再圈出更小的圈。

这里没有任何一种语言的词，也没有“拒绝”这个动作：哪些符号开圈、身交给谁，都在表里；任何文本都读得出一棵树。
"""

import re
from array import array
from bisect import bisect_right
from collections.abc import Mapping, Sequence
from functools import cache
from typing import NamedTuple

from quandian.rules import AttachRule, Notation, Rule, SpanRule
from quandian.span import Span
from quandian.starts import next_start, starts


def read(text: str, tables: Notation, entry: str) -> Span:
    """把整篇读成一棵由圈组成的树。

    整篇自己是最外面的那个圈，它的身交给名叫 ``entry`` 的那张表。交回的树只含范围、作者写下的话，
    和每个圈的身交给了谁（``read_by`` 或 ``left_for``，见 :class:`~quandian.span.Span`）：
    谁是谁的上级、写得合不合规矩，都不在这里判断。
    """
    children, _ = _Reader(text, range(len(text) + 1), tables, {}).read_body(entry, ())
    return Span(
        0,
        0,
        len(text),
        len(text),
        _attrs_with_destination({"kind": "document"}, {}, entry, tables),
        children,
    )


class _Wait(NamedTuple):
    """外面托付下来要等的一样东西：一条正则，和托付它的那一层看得见的文字。

    ``offset`` 是眼下这位读者的文字的开头，在那一层的文字里的位置。
    """

    pattern: re.Pattern[str]
    visible: str
    offset: int


type _Waits = tuple[_Wait, ...]


class _Event(NamedTuple):
    """读身时往前看见的最早一件事：哪一行圈法的头出现了（``rule``），或者到了该停的地方（``rule`` 是 None）。"""

    at: int
    rule: SpanRule | None
    match: re.Match[str]


class _Measured(NamedTuple):
    """照一种切法量出来的：身到哪里、圈到哪里，和读身得到的孩子。两个位置都是看得见的文字上的。"""

    body_end: int
    end: int
    children: list[Span]


@cache
def _compiled(regex: str) -> re.Pattern[str]:
    return re.compile(regex, re.MULTILINE)


_BACKREFERENCE = re.compile(r"\(\?P=(\w+)\)")


def _from_head(regex: str, match: re.Match[str]) -> re.Pattern[str]:
    """一条关或续：先把里面的 ``(?P=name)`` 换成头上叫这个名字的那一段原文，再编译。

    关与续是另编的正则，看不见头；“和头上那一段一样”这句话靠这一步送进去。头的正则里有这个名字才换，
    这一回没认上的换成空。头的正则里没有的名字原样留着，编译时报错：那是表写错了。
    """
    head_groups = match.re.groupindex

    def substitute(backref: re.Match[str]) -> str:
        return re.escape(match[backref[1]] or "") if backref[1] in head_groups else backref[0]

    return _compiled(_BACKREFERENCE.sub(substitute, regex))


def _head_pattern(table: Sequence[Rule], rule: SpanRule) -> re.Pattern[str]:
    """一行圈法的头：先是任意多段前挂，再是它自己的 ``opener``。

    写成一条正则，前挂后面没有紧跟着头时整条不成立，那段文字自然留给别人，不用回头去退。
    """
    prefixes = "|".join(
        f"(?:{attach.pattern})"
        for attach in table
        if isinstance(attach, AttachRule) and attach.side == "before"
    )
    return _compiled(
        f"(?:{prefixes})*(?P<_opener>{rule.opener})" if prefixes else f"(?P<_opener>{rule.opener})"
    )


class _CompiledTable(NamedTuple):
    """一张表编好的样子：读身时每一步要问的那几样，各编成一串（``docs/explanation/design.rst`` 的“一台机器”）。"""

    heads: tuple[tuple[SpanRule, re.Pattern[str]], ...]
    """找最早的一件事时要试的圈法，连同它的头（前挂接着 ``opener``），照表里的先后。剩下的那几行不在其中。"""
    siblings: tuple[re.Pattern[str], ...]
    """到下一个的那几行的头：它们互为下一个。"""
    unclaimed: tuple[tuple[SpanRule, re.Pattern[str]], ...]
    """剩下的那几行，连同它的头。它们前后都挂不上话，头不带前挂。"""
    after: tuple[re.Pattern[str], ...]
    """后挂，照表里的先后。"""


def _compile_table(table: Sequence[Rule]) -> _CompiledTable:
    span_rules = [rule for rule in table if isinstance(rule, SpanRule)]
    heads = tuple(
        (rule, _head_pattern(table, rule)) for rule in span_rules if rule.extent != "unclaimed"
    )
    return _CompiledTable(
        heads,
        tuple(head for rule, head in heads if rule.extent == "until_next"),
        tuple((rule, _head_pattern((), rule)) for rule in span_rules if rule.extent == "unclaimed"),
        tuple(
            _compiled(attach.pattern)
            for attach in table
            if isinstance(attach, AttachRule) and attach.side == "after"
        ),
    )


def _written(match: re.Match[str]) -> dict[str, str]:
    return {
        key: value
        for key, value in match.groupdict().items()
        if value is not None and not key.startswith("_")
    }


def _scan(
    pattern: re.Pattern[str], text: str, start: int, high: int
) -> tuple[re.Match[str] | None, int]:
    """从 ``start`` 往后找第一处匹配，交回找到的那一处，与没找到时找到了哪儿为止。

    在一个候选起点上试的是锚定的匹配（``Pattern.match``），与从 ``start`` 往后 ``search`` 守同一个规矩：``^`` 只在真的行首成立，
    往回看看得见前面的字。所以往后找到的第一处，就是能成立的、最靠左的那个候选起点上的那一处。候选只在界内找、在界内试，
    没找到时停在界上。推不出起头的，界内每一处都是候选，一处一处试到界为止；没有界时，交给 ``search`` 往后找。
    """
    end = len(text) + 1
    where = starts(pattern)
    if where is None:
        if high >= end:
            return pattern.search(text, start), end
        # constraint: 有界时不交给 search：search 不设界，会越过界一直找下去。成对的与到下一个的身交出去开的是新的读者，
        #   记着的跟着丢了，每一位都越过自己的界找到后文那一处，长稿上又是平方的。界内一处一处做锚定的匹配，每位读者最多找到自己的界。 @ed7839e3
        for q in range(start, high):
            if found := pattern.match(text, q):
                return found, q
        return None, high
    q = start
    while (q := next_start(text, where, q, high)) is not None:
        if found := pattern.match(text, q):
            return found, q
        q += 1
    return None, high


_DESTINATION_KEYS = ("read_by", "left_for")


def _other_attrs(written: Mapping[str, str]) -> dict[str, str]:
    """作者写下的话里，除了说身交给谁的那一句。那一句不原样存：它的结局由机器记成 ``read_by`` 或 ``left_for``。

    这两个名字是机器记去向用的，作者写下的话里名叫其中之一的都不往属性里放：一个圈上恰有其中一条。
    """
    return {key: value for key, value in written.items() if key not in _DESTINATION_KEYS}


def _attrs_with_destination(
    attrs: Mapping[str, str], written: Mapping[str, str], destination: str, tables: Notation
) -> dict[str, str]:
    """一个圈的属性：表里说它一出现就带着的，身交给了谁，作者写下的别的话，照这个先后。

    去向那个名字登记成了表，身由它读过，记 ``read_by``；没有登记，身原样留着，记 ``left_for``。两条的值都是那个名字。
    """
    # constraint: 去向留在圈上，不让读完以后的人回头去猜。只留作者亲手写的那一句，树就答不出“这段身是谁读的”，
    #   接手只好看有没有孩子：两个都由表读过的字符串，没写转义的那个会被当成没人读的接走。 @dde44124
    return {
        **attrs,
        ("read_by" if destination in tables else "left_for"): destination,
        **_other_attrs(written),
    }


def place(children: list[Span], marker_span: Span) -> None:
    """把一截记号放进身里含着它的最里面那个圈。落在谁的头尾里的（那截头尾自己跨了行），就留在里面，不另圈。"""
    # constraint: 孩子按先后排着、互不相交：后一个的起点不早于前一个的末尾。所以含着这截记号的，只可能是起点不晚于它的
    #   最后一个孩子，二分一次就找到；不含，记号就插在它后面。从头看一遍孩子，几千行的引用里每放一截都要看过已放的几千截。 @f2f04c8d
    at = bisect_right(children, marker_span.start, key=lambda each: each.start)
    if at:
        child = children[at - 1]
        if child.body_start <= marker_span.start and marker_span.end <= child.body_end:
            place(child.children, marker_span)
            return
        if child.start <= marker_span.start and marker_span.end <= child.end:
            return
    children.insert(at, marker_span)


def make_span(
    origins: Sequence[int],
    start: int,
    body_start: int,
    body_end: int,
    end: int,
    attrs: dict[str, str],
    children: list[Span],
) -> Span:
    """把在看得见的文字上量出的四个位置换成原文里的位置，做出圈来。

    ``origins`` 记着看得见的文字的每个位置在原文里是第几个字，末尾多一格。读一个圈的身的，不管是表上的读者
    还是外来的读者（:mod:`quandian.takeover`），量的都是看得见的位置，圈都经这里换回原文。
    """
    # constraint: 一截的开头取它第一个字在原文里的位置，末尾取它最后一个字的后面，不取“下一个字的位置”。
    #   看得见的文字上相邻的两个字，在原文里可能隔着一截遮住的记号；这样取，头和尾都不带上记号，
    #   夹在中间的记号全落进身里，成为孩子。尾从它的第一个字起，也是为此。 @2cac5c97
    source_start = origins[start]
    source_body_start = origins[body_start - 1] + 1 if body_start > start else source_start
    source_end = origins[end - 1] + 1 if end > start else source_start
    if end > body_end:
        source_body_end = origins[body_end]
    else:
        source_body_end = origins[body_end - 1] + 1 if body_end > body_start else source_body_start
    return Span(source_start, source_body_start, source_body_end, source_end, attrs, children)


class _Reader:
    """拿着一段看得见的文字与各表，把它从头读成孩子。一个圈的身交给另一位读者，圈套着圈，就是调用套着调用。

    看得见的文字起初就是原文。一个圈的身交出去，里面那位读者拿到的只有身：成对的与到下一个的，是从身起往后的文字；
    每行的，是把各行开头的记号遮住以后连成的文字。对它来说，身的第一个字就是开头。
    ``origins`` 记着这段文字的每个位置在原文里是第几个字，末尾多一格：量的时候用看得见的位置，圈一做出来就记原文的位置。
    ``compiled_tables`` 是这一次读里编好的表，读这一篇的读者共用一份。
    """

    def __init__(
        self,
        visible: str,
        origins: Sequence[int],
        tables: Notation,
        compiled_tables: dict[str, _CompiledTable],
    ) -> None:
        self.visible = visible
        self.origins = origins
        self.tables = tables
        self.compiled_tables = compiled_tables
        # constraint: 记住每一样在一段字上找到过哪里：(since, 找到的那一处或 None, until)。从 since 起找到了 m，since 与 m 之间
        #   再找答案还是 m。没找到，说的是起点在 [since, until) 里的没有；until 是这一次找到的界（没有界时是这段字的末尾后一格），
        #   下一步从它接着，界内已经试过的不再试。它只在这位读者里作数：一位读者从前往后读，问的位置只往后挪。 @e057f923
        self.searched: dict[tuple[re.Pattern[str], int], tuple[int, re.Match[str] | None, int]] = {}

    def table(self, name: str) -> _CompiledTable:
        """名叫 ``name`` 的那张表编好的样子，这一次读里头一回用到时才编。没有登记的名字编成一张空表。"""
        if (compiled := self.compiled_tables.get(name)) is None:
            compiled = self.compiled_tables[name] = _compile_table(self.tables.get(name, ()))
        return compiled

    def read_body(self, table_name: str, waits: _Waits) -> tuple[list[Span], int]:
        """用名叫 ``table_name`` 的表从头读，交回圈出来的孩子与停下的位置。

        ``waits`` 是外面托付下来要等的：读到其中一个就停在它前面。``table_name`` 没有登记时一个圈也不开，只等 ``waits``。
        """
        table = self.table(table_name)
        children: list[Span] = []
        pos = 0
        while (event := self.earliest(pos, table, waits)) and event.rule:
            new_span, span_end = self.open(event.rule, event.match, table_name, waits)
            children += [*self.unclaimed(pos, event.at, table_name), new_span]
            pos = span_end
        boundary = event.at if event else len(self.visible)
        return children + self.unclaimed(pos, boundary, table_name), boundary

    def earliest(self, pos: int, table: _CompiledTable, waits: _Waits) -> _Event | None:
        """从 ``pos`` 往后最早出现的是哪一件：该停了，还是哪一行圈法的头。同一处两样都成立时，停在先。

        每一样只在它可能起头的地方试，眼下最早的那件事一有着落，别的就不再越过它去找（``find``）。
        """
        # constraint: 要等的在托付它的那一层的文字上找，表里的行在自己这段文字上找。收尾符与下一个头是外面那一层的东西：
        #   那一层的读者接着要在同一处认它，两边看的得是同一段文字；而身的第一个字只对里面的行算开头。 @d25d093e
        # constraint: 按“同一处停在先，再按表里的先后”一样一样地找，界是严格的：排在后面的一样，起点和眼下最早的那件事相同也赢不了，
        #   所以只找起点更早的。找到的就是新的最早，与把每一样都找出来再取最小的那一件是同一件。 @d25d093e
        best: _Event | None = None
        for wait in waits:
            limit = None if best is None else best.at + wait.offset
            if match := self.find(wait.pattern, wait.visible, wait.offset + pos, limit):
                best = _Event(match.start() - wait.offset, None, match)
        for rule, head in table.heads:
            limit = None if best is None else best.at
            if match := self.find(head, self.visible, pos, limit):
                best = _Event(match.start(), rule, match)
        return best

    def find(
        self, pattern: re.Pattern[str], text: str, pos: int, limit: int | None
    ) -> re.Match[str] | None:
        """``text`` 里起点不早于 ``pos``、早于 ``limit`` 的第一处；``limit`` 为 None 时不设界。找过的记着，接着往后找。"""
        high = len(text) + 1 if limit is None else min(limit, len(text) + 1)
        key = (pattern, id(text))
        since, found, until = self.searched.get(key, (pos, None, pos))
        if found is not None and since <= pos <= found.start():
            return found if found.start() < high else None
        if found is None and since <= pos <= until:
            if high <= until:
                return None
            start = until
        else:
            since = start = pos
        found, until = _scan(pattern, text, start, high)
        self.searched[key] = (since, found, found.start() if found is not None else until)
        return found

    def open(
        self, rule: SpanRule, match: re.Match[str], table_name: str, waits: _Waits
    ) -> tuple[Span, int]:
        """开一个圈：头上写的话先挂上，再照这一行的切法量出身与尾，最后看后面有没有挂着的话。

        交回这个圈，和它在看得见的文字上到哪里为止。
        """
        written = _written(match)
        destination = written.get("read_by") or rule.read_by or table_name
        attrs = _attrs_with_destination(rule.attrs, written, destination, self.tables)
        match rule.extent:
            case "paired":
                measured = self.paired(rule, match, destination)
            case "until_next":
                measured = self.until_next(rule, match, table_name, destination, waits)
            case _:
                measured = self.per_line(rule, match, len(self.visible), destination)
        span_end = self.attach_after(attrs, measured.end, self.table(table_name).after)
        return make_span(
            self.origins,
            match.start(),
            match.end(),
            measured.body_end,
            span_end,
            attrs,
            measured.children,
        ), span_end

    def inside(
        self, rule: SpanRule, body_start: int, destination: str, waits: _Waits
    ) -> tuple[list[Span], int]:
        """把从 ``body_start`` 往后的文字交给另一位读者，交回孩子与身到哪里为止。

        去向那张表登记了，就由它来读。没有登记，而这一行圈法写了 ``measure_by``：由量那张表读一遍，只为等到该停的地方，
        读出来的孩子不留，身照旧没人读。
        """
        reading_table = (
            destination if destination in self.tables or not rule.measure_by else rule.measure_by
        )
        children, boundary = _Reader(
            self.visible[body_start:], self.origins[body_start:], self.tables, self.compiled_tables
        ).read_body(reading_table, waits)
        # constraint: 量出来的孩子不留，而且就在读的当场不留。留着，身就不算没人读，以后请不来别的读者；
        #   读完以后再回头收走又收不对：量的那张表圈出的每行圈，自己的记号和这一层以上的记号在树上都只是 ``marker``。
        #   此刻分得清：里面的还在这些孩子里，随它们一起不留；外面的要等这个圈做出来以后才放进来。 @b8f519d0
        return (children if reading_table == destination else []), body_start + boundary

    def paired(self, rule: SpanRule, match: re.Match[str], destination: str) -> _Measured:
        closer = _from_head(rule.closer, match)
        # constraint: 成对的圈只托付自己的收尾符，外面托付的不往里带。身交出去以后外面就看不见了，
        #   所以没关上的圈会一直读到完。 @9499558c
        children, body_end = self.inside(
            rule, match.end(), destination, (_Wait(closer, self.visible, match.end()),)
        )
        tail = closer.match(self.visible, body_end)
        return _Measured(body_end, tail.end() if tail else body_end, children)

    def until_next(
        self, rule: SpanRule, match: re.Match[str], table_name: str, destination: str, waits: _Waits
    ) -> _Measured:
        body_start = match.end()
        siblings = tuple(
            _Wait(head, self.visible, body_start) for head in self.table(table_name).siblings
        )
        # constraint: 到下一个的圈没有自己的收尾符，外面托付的要接着往里带。
        #   包着它的那个圈结束时，它也得跟着结束。 @49866903
        passed_in = tuple(
            _Wait(wait.pattern, wait.visible, wait.offset + body_start) for wait in waits
        )
        children, body_end = self.inside(rule, body_start, destination, siblings + passed_in)
        return _Measured(body_end, body_end, children)

    def per_line(
        self, rule: SpanRule, match: re.Match[str], end: int, destination: str
    ) -> _Measured:
        """每行的圈：先一行一行量出范围，再把各行开头的记号遮住，剩下的字连成另一段看得见的文字，身在那上面读。

        不空的记号各圈成一个小圈，类是 ``marker``，放回里面读出来的树上。
        """
        # constraint: 每行的圈可以先量范围再读身，成对的不行。每行的范围只看各行的开头，里面写了什么都改不了它；
        #   成对的收尾符可能落在里层的圈里面，哪一个才是它自己的，要读着身才知道。 @a42182ca
        pieces, markers = self.measure_lines(match, end, _from_head(rule.continuation, match))
        body_end = pieces[-1][1] if pieces else match.end()
        inner_origins = array("q")
        for start, stop in pieces:
            inner_origins.extend(self.origins[start:stop])
        inner_origins.append(inner_origins[-1] + 1 if inner_origins else self.origins[body_end])
        inner_text = "".join(self.visible[start:stop] for start, stop in pieces)
        # constraint: 对照交给里面的读者是视图，不是一份 list。里面每开一个成对的圈，都把剩下的对照切给下一位读者；
        #   切 list 是整段拷贝，几万字的一段、几千行的引用里每个行内的圈都拷一遍，是平方的。整篇的对照是 range，
        #   切它本来就不拷；拼出来的这一份装进 array、经 memoryview 切，同样不拷。 @d5b5729e
        children, _ = _Reader(
            inner_text, memoryview(inner_origins), self.tables, self.compiled_tables
        ).read_body(destination, ())
        for mark in markers:
            if mark.end() > mark.start():
                attrs = {"kind": "marker", **_written(mark)}
                place(
                    children,
                    make_span(
                        self.origins, mark.start(), mark.end(), mark.end(), mark.end(), attrs, []
                    ),
                )
        return _Measured(body_end, body_end, children)

    def measure_lines(
        self, match: re.Match[str], end: int, continuation: re.Pattern[str]
    ) -> tuple[list[tuple[int, int]], list[re.Match[str]]]:
        """从头的后面起一行一行往下量，交回里面看得见的各片文字，和各行开头认出来的记号。

        圈里每换一行，行首都要合 ``continuation``；合不上，圈就到上一行为止，那一行末尾的换行不算在里面。
        """
        pieces: list[tuple[int, int]] = []
        markers: list[re.Match[str]] = []
        pos = match.end()
        if (
            pos > match.start() and self.visible[pos - 1] == "\n"
        ):  # 头自己换了行：身的第一行也是换过行的
            if not (mark := continuation.match(self.visible, pos, end)):
                return pieces, markers
            markers.append(mark)
            pos = mark.end()
        while True:
            line_end = self.visible.find("\n", pos, end)
            mark = (
                continuation.match(self.visible, line_end + 1, end)
                if 0 <= line_end < end - 1
                else None
            )
            if not mark:
                pieces.append((pos, end if line_end < 0 else line_end))
                return pieces, markers
            pieces.append((pos, line_end + 1))
            markers.append(mark)
            pos = mark.end()

    def unclaimed(self, pos: int, boundary: int, table_name: str) -> list[Span]:
        """``[pos, boundary)`` 里没人认领的文字：表里有 ``unclaimed`` 那一行，就照它圈；没有，就让它散着。"""
        spans: list[Span] = []
        for rule, head in self.table(table_name).unclaimed:
            # constraint: 没人认领的那一段到 ``boundary`` 为止，那里就是它的文末：找段的头、量续行都拿它当 endpos，往前看看不过它。
            #   界可以落在一行中间（下一样的头不写 ``^``），界后面的字已经归了别人，不算“这一行里有字”；只限起点的话，
            #   段会圈住只有空白的一截，或把界前那截空白续进上一段。找头时的界只限起点（``_scan``）是另一回事：
            #   那里的界只说起点更晚的赢不了，认到的头可以伸过界。 @b2541589
            while match := head.search(self.visible, pos, boundary):
                destination = rule.read_by or table_name
                measured = self.per_line(rule, match, boundary, destination)
                attrs = _attrs_with_destination(
                    rule.attrs, _written(match), destination, self.tables
                )
                start, body_start = match.start(), match.end()
                spans.append(
                    make_span(
                        self.origins,
                        start,
                        body_start,
                        measured.body_end,
                        measured.end,
                        attrs,
                        measured.children,
                    )
                )
                pos = measured.end
        return spans

    def attach_after(
        self, attrs: dict[str, str], span_end: int, after: Sequence[re.Pattern[str]]
    ) -> int:
        """圈一结束，紧跟在后面的文字合哪一行后挂，就归进它的尾；交回新的末尾。

        后挂来得晚，改不了身已经交给了谁：它认到的名叫 ``read_by`` 的一段不算数，也不往属性里放。
        """
        for pattern in after:
            if match := pattern.match(self.visible, span_end):
                attrs.update(_other_attrs(_written(match)))
                return self.attach_after(attrs, match.end(), after)
        return span_end
