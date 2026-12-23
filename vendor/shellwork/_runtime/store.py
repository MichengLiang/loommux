"""Where task output lives: one private temporary database per interpreter (design decision D-029).

Output is what makes a finished task heavy, and a finished task is kept for the
interpreter's whole life: ``jobs`` lists it, ``Out[n]`` and variables hold it.  So the
text goes to disk as it arrives and memory keeps only its place.

``sqlite3.connect("")`` is SQLite's own private database on disk: the file has no
name on Linux and is marked delete-on-close on Windows, so it is gone with the
process however the process ends, and nothing here has to clean up.
"""

from __future__ import annotations

import os
import sqlite3
from threading import Lock

from shellwork._runtime.output import Channel, OutputSnapshot

_TABLE = """
CREATE TABLE piece (
    log INTEGER, seq INTEGER, channel TEXT, text TEXT,
    PRIMARY KEY (log, seq)
) WITHOUT ROWID
"""

# How many pieces one turn at the lock reads, a piece being at most one 64 KB read of
# a pipe.  Every task writes through the same lock, so a long output read back in one
# turn would stop them all from being drained meanwhile.
_TURN = 128


class OutputStore:
    """The database and its one connection, shared by every log under one lock."""

    __slots__ = ("_connection", "_left_behind", "_lock", "_logs")

    def __init__(self) -> None:
        self._lock = Lock()
        self._connection: sqlite3.Connection | None = None
        self._left_behind: sqlite3.Connection | None = None
        self._logs = 0

    def open_log(self) -> OutputLog:
        """Return a new empty log; the file is opened by the first text written."""

        with self._lock:
            self._logs += 1
            return OutputLog(self, self._logs)

    def start_over(self) -> None:
        """In a forked child: leave the parent's file alone and open another when needed.

        Two processes writing through one SQLite connection corrupt the file, what was
        written before the fork included.  The connection is kept, not closed: closing
        is one more thing done to the parent's file.  The lock may have been held by a
        thread the child does not have.
        """

        self._left_behind, self._connection = self._connection, None
        self._lock = Lock()

    def _connected(self) -> sqlite3.Connection:
        connection = self._connection
        if connection is None:
            # Written on the Supervisor's threads and read on any: the lock takes turns.
            connection = sqlite3.connect("", check_same_thread=False, isolation_level=None)
            # Nobody reads the file after a crash, so nothing waits for the disk.
            connection.execute("PRAGMA synchronous = OFF")
            connection.execute("PRAGMA journal_mode = MEMORY")
            connection.execute(_TABLE)
            self._connection = connection
        return connection


class OutputLog:
    """The published text of one task: both channels in arrival order, append-only.

    Each piece is stored once and knows its channel, so the joined output and each
    channel's own are two ways of reading the same rows.
    """

    __slots__ = ("_count", "_key", "_owner", "_store", "_unsaved")

    def __init__(self, store: OutputStore, key: int) -> None:
        self._store = store
        self._key = key
        self._owner = os.getpid()
        self._count = 0
        # Pieces the database would not take (a full disk).  From the first one on
        # they all stay here, so the order is the rows and then this list.
        self._unsaved: list[tuple[Channel, str]] = []

    def add(self, channel: Channel, text: str) -> None:
        """Append already published text; empty text adds no piece."""

        if not text:
            return
        with self._store._lock:
            if not self._unsaved:
                try:
                    self._store._connected().execute(
                        "INSERT INTO piece VALUES (?, ?, ?, ?)",
                        (self._key, self._count, channel, text),
                    )
                except sqlite3.Error:
                    self._unsaved.append((channel, text))
            else:
                self._unsaved.append((channel, text))
            self._count += 1

    def read(self, channel: Channel | None = None) -> OutputSnapshot:
        """Return everything published so far, or what one channel published."""

        return self._read(0, channel)[0]

    def read_since(self, offset: int) -> tuple[OutputSnapshot, int]:
        """Return text published after ``offset`` and the cursor for the next read.

        ``offset`` is a cursor this method handed out earlier, never a number the
        caller computes with; what it names is a private detail.  Pieces only
        append, so an issued cursor stays valid for the log's whole life, and an
        incremental read is priced by new text instead of history.
        """

        self._check_cursor(offset)
        return self._read(offset, None)

    def pieces_since(self, offset: int) -> tuple[list[tuple[Channel, str]], int]:
        """Like :meth:`read_since`, each piece with the pipe it came from."""

        self._check_cursor(offset)
        return self._pieces(offset, None)

    def _check_cursor(self, offset: int) -> None:
        if isinstance(offset, bool) or not isinstance(offset, int):
            raise TypeError("offset must be a cursor returned by read_since")
        if offset < 0 or offset > self._count:
            raise ValueError("offset must be zero or a cursor returned by read_since")

    def end(self) -> int:
        """Return the cursor of the text published so far, without reading it."""

        return self._count

    def _read(self, offset: int, channel: Channel | None) -> tuple[OutputSnapshot, int]:
        pieces, end = self._pieces(offset, channel)
        return OutputSnapshot("".join(text for _, text in pieces)), end

    def _pieces(
        self, offset: int, channel: Channel | None
    ) -> tuple[list[tuple[Channel, str]], int]:
        if os.getpid() != self._owner:
            raise RuntimeError(
                "这个任务是 fork 以前的解释器起的，输出在它的库里，fork 出来的进程读不到；"
                "要用就在 fork 以前先读出来"
            )
        # What was there at this moment; the log only grows, so it can be fetched in turns.
        with self._store._lock:
            end = self._count
            saved = end - len(self._unsaved)
            unsaved = self._unsaved[max(0, offset - saved) :]
        pieces: list[tuple[Channel, str]] = []
        for first in range(offset, saved, _TURN):
            with self._store._lock:
                rows = self._store._connected().execute(
                    "SELECT channel, text FROM piece WHERE log = ?1 AND seq >= ?2 AND seq < ?3"
                    " AND (?4 IS NULL OR channel = ?4) ORDER BY seq",
                    (self._key, first, min(first + _TURN, saved), channel),
                )
                pieces += rows
        pieces += [piece for piece in unsaved if channel is None or piece[0] == channel]
        return pieces, end


# One per interpreter, like the default Session.
output_store = OutputStore()
