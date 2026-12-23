"""The line a service writes once it is up, as whoever started it described it (design decision D-041)."""

from __future__ import annotations

import re
from threading import Lock

from shellwork._runtime.output import CHANNELS, Channel
from shellwork._runtime.page import visible
from shellwork._runtime.task import TaskRecord

# What a terminal obeys and never shows: colours, erasing, a link's address.  Vite writes "Local"
# in bold and the colon after it plain, so the word as it is read is not in the text as it is written.
_UNSEEN = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]|\x1b\].*?(?:\x07|\x1b\\)")

# How much of a line that is being rewritten to keep: a joined piece for every refresh would be
# copied again at every look.
_REWRITTEN = 4096


class ReadyLine:
    """What to look for in the output, and how far it has been looked through."""

    __slots__ = ("_found", "_lock", "_open", "_pattern", "cursor", "said")

    def __init__(self, said: str | re.Pattern[str]) -> None:
        self.said = said
        self._pattern = re.compile(re.escape(said)) if isinstance(said, str) else said
        # A glance asks from another thread while the main one waits.
        self._lock = Lock()
        # Each pipe has its own lines: a warning on stderr may arrive between two halves of a
        # line on stdout, and its line end would close that line in the joined output.
        self._open: dict[Channel, str] = dict.fromkeys(CHANNELS, "")
        self._found: re.Match[str] | None = None
        self.cursor = 0
        """How far the output has been looked through; whoever waits for more waits from here."""

    def look(self, record: TaskRecord, *, whole: bool = True) -> re.Match[str] | None:
        """Look through what is new; return the match once there is one, and from then on.

        A line counts once it is whole: half of it may hold half of a port.  With
        ``whole=False``, when nothing more is being waited for, the open ones count too.
        """

        with self._lock:
            if self._found is not None:
                return self._found
            # Asked before reading: once done, this read is the rest of the output.
            ended = record.done
            pieces, end = record.pieces_since(self.cursor)
            unfinished = dict(self._open)
            lines: list[str] = []
            for channel, text in pieces:
                *finished, last = (unfinished[channel] + text).split("\n")
                lines += finished
                # A progress bar rewrites one line for minutes; what it still shows is at the end.
                unfinished[channel] = last[-_REWRITTEN:] if "\r" in last else last
            if ended or not whole:
                lines += unfinished.values()
            found = next(
                (match for line in lines if (match := self._pattern.search(_as_read(line)))), None
            )
            # Kept only now: an interrupt on the way leaves everything to be looked at again.
            self._found, self._open, self.cursor = found, unfinished, end
            return found

    def __repr__(self) -> str:
        """The argument as it was written, to be named on the page."""

        words = self.said if isinstance(self.said, str) else self.said.pattern
        return f"ready={words!r}"


def _as_read(line: str) -> str:
    """The line as a terminal leaves it standing."""

    return visible(_UNSEEN.sub("", line))


def ready_line(said: str | re.Pattern[str] | None, *, service: bool) -> ReadyLine | None:
    """Check ``ready`` before any process exists."""

    if said is None:
        return None
    if not isinstance(said, str | re.Pattern) or (
        isinstance(said, re.Pattern) and not isinstance(said.pattern, str)
    ):
        raise TypeError(
            'ready 是启动日志里说明起好了的那几个字，如 ready="Local:"；要从那一行取东西，给 re.compile(...)'
        )
    if isinstance(said, str):
        if not said:
            raise ValueError("ready 不能是空的：写启动日志里说明起好了的那几个字")
        if "\n" in said or "\r" in said:
            raise ValueError(f"ready 在一行里找，不能跨行：{said!r}")
    elif said.search("") is not None:
        raise ValueError(f"ready 的正则 {said.pattern!r} 连空行都匹配，什么都还没打就算起好了")
    if not service:
        raise ValueError(
            "ready 只与 service=True 同时给：它说服务起好了没有；会自己结束的任务，等的是它结束"
        )
    return ReadyLine(said)


__all__ = ["ReadyLine", "ready_line"]
