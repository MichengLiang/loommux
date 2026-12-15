"""What a tool said, kept whole, with a page of it to look at first."""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from shellwork._runtime.output import OutputSnapshot

if TYPE_CHECKING:
    from shellwork.job import Job

# On the page every entry gets its first line before any gets more: a second kind of
# failure hidden behind the details of the first is found only after another run.
_ENTRIES = 12
_DETAILS = 12
# A single line can carry a whole document: a compared string, a list of fixtures.
_WIDTH = 300
_SHAPE = 120
_TAIL = 20


class ReportError(Exception):
    """There is no report to read: the command is still running, or it never made one."""


class Rows(list[Any]):
    """The outputs of a jq filter: an ordinary list, shown one output per line."""

    def __repr__(self) -> str:
        if not self:
            return "（没有输出）"
        return "\n".join(
            row if isinstance(row, str) else json.dumps(row, ensure_ascii=False) for row in self
        )


@dataclass
class Report:
    """What one tool reported: shown as a page, whole as words in ``text``, as structure in ``data``.

    ``entries`` are what it found, one string each: the first line says what and
    where, the lines below it are details.

    ``data`` has the tool's own field names, so what you know of the tool applies.
    ``q`` filters it with jq, and ``shape`` lists the paths to filter by.
    """

    summary: str
    data: Any
    entries: list[str] = field(default_factory=list)

    @property
    def text(self) -> str:
        """Return the summary and every entry with all its details."""

        return OutputSnapshot("\n".join([self.summary, *self.entries]))

    def q(self, query: str) -> Rows:
        """Return every output of one jq filter over ``data``, as a list.

        Write the filter as a raw string: the backslashes in it belong to jq, as in
        ``r'.[] | "\\(.short) \\(.subject)"'``.  A filter that does not parse is a
        ``ValueError`` carrying jq's own message.
        """

        # The one third-party import of the package, made only when asked for:
        # running a command must not depend on it (design decision D-031).
        try:
            import jq
        except ImportError as error:
            raise ImportError("查报告要用 jq：uv add jq，或直接用 Python 读 .data") from error
        return Rows(jq.compile(query).input_value(self.data).all())

    def shape(self, limit: int = _SHAPE) -> Rows:
        """Return every path in ``data`` with its jq type and how often it occurs.

        The paths are written the jq way and can be copied into :meth:`q`.
        """

        seen: Counter[tuple[str, str]] = Counter()
        _walk(self.data, "", seen)
        kinds: dict[str, list[str]] = {}
        counts: Counter[str] = Counter()
        for (path, kind), times in seen.items():
            kinds.setdefault(path, []).append(kind)
            counts[path] += times
        width = min(max(map(len, kinds)), 60)
        rows = [
            f"{path:<{width}}  {'|'.join(sorted(kinds[path]))}  ×{counts[path]}"
            for path in sorted(kinds)
        ]
        if len(rows) > limit:
            rows = [*rows[:limit], f"……还有 {len(rows) - limit} 条路径；shape(limit=…) 放宽"]
        return Rows(rows)

    def __repr__(self) -> str:
        lines: list[str] = []
        room = _DETAILS
        shortened = False
        for entry in self.entries[:_ENTRIES]:
            first, *details = entry.splitlines()
            lines.append(first)
            if len(details) <= room:
                lines += details
                room -= len(details)
                continue
            shortened = True
            if room == _DETAILS:
                lines += [*details[:room], f"    ……这一条还有 {len(details) - room} 行"]
                room = 0
        if any(len(line) > _WIDTH for line in lines):
            shortened = True
            lines = [f"{line[:_WIDTH]}……" if len(line) > _WIDTH else line for line in lines]
        hidden = len(self.entries) - _ENTRIES
        if hidden > 0:
            lines.append(f"……还有 {hidden} 条，全文在 .report.text")
        elif shortened:
            lines.append("……没写出的细节在 .report.text")
        return "\n".join([self.summary, *lines])


class Reader:
    """A ``show`` that can also hand over the structure it shows; ``Job.report`` asks it.

    ``ended`` are the exit codes that come with a report: a linter exits with 1 to
    say it found something.  ``live`` readers can read a command still running.
    ``command`` is the command as the caller wrote it, which names the Job.
    """

    def __init__(
        self,
        name: str,
        parse: Callable[[Job], Report],
        *,
        ended: tuple[int, ...],
        live: bool = False,
    ) -> None:
        self.name = name
        self.command = name
        self._parse = parse
        self._ended = ended
        self._live = live

    def read(self, job: Job) -> Report:
        """Read the report anew.

        It is not kept here: the Job stays in ``jobs`` for good, and a parsed report
        is many times the text it came from.  Whoever works with one holds it.
        """

        done = job.done
        if not done and not self._live:
            raise ReportError(f"{self.name} · 还在跑，报告在结束时才有")
        stopped = job.timed_out or (job.returncode or 0) < 0
        if done and job.returncode not in self._ended and not (stopped and self._live):
            why = "被停掉，没有报告" if stopped else f"没有报告，退出码 {job.returncode}"
            said = (job.stderr.strip() or job.stdout.strip()).splitlines()[-_TAIL:]
            raise ReportError("\n".join([f"{self.name} · {why}", *said]))
        try:
            return self._parse(job)
        except (ValueError, KeyError) as error:
            said = job.output.strip().splitlines()[-_TAIL:]
            raise ReportError(
                "\n".join([f"{self.name} · 输出不是认得的结构：{error!r}", *said])
            ) from error

    def __call__(self, job: Job) -> str:
        try:
            return repr(self.read(job))
        except ReportError as error:
            return str(error)


def _kind(value: object) -> str:
    match value:
        case None:
            return "null"
        case bool():
            return "boolean"
        case int() | float():
            return "number"
        case str():
            return "string"
        case list():
            return "array"
        case _:
            return "object"


def _walk(value: object, path: str, seen: Counter[tuple[str, str]]) -> None:
    if isinstance(value, dict) and value:
        for name, child in value.items():
            # jq takes only ASCII names after a dot; Python calls 中文 an identifier too.
            key = (
                f".{name}"
                if str(name).isascii() and str(name).isidentifier()
                else f"[{json.dumps(str(name), ensure_ascii=False)}]"
            )
            _walk(child, _join(path, key), seen)
    elif isinstance(value, list) and value:
        for child in value:
            _walk(child, _join(path, "[]"), seen)
    else:
        seen[(path or ".", _kind(value))] += 1


def _join(path: str, piece: str) -> str:
    # jq paths start with a dot: an array at the root is .[], a quoted key there .["a-b"].
    return f".{piece}" if not path and piece.startswith("[") else path + piece
