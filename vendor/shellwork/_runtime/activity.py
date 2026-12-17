"""Say that a task being waited for has moved, without writing what it said (design decisions D-032, D-033).

Whoever waits for this cell has a silence alarm, and only the code waiting here can
see that the task is alive when its output is not written: captured, replaced by
``show``, a quiet wait, ``await job``.  It says so, at most once a second, through whatever the
IPython extension installed; without one nothing is said.  One per interpreter, like
the hand-off.
"""

from __future__ import annotations

import asyncio
import math
import time
from collections.abc import Callable

# An alarm counts in seconds: saying it more often makes it no more accurate, and
# every time costs the listener a new version of the cell.
INTERVAL = 1.0

_installed: Callable[[], None] | None = None


def install(say: Callable[[], None]) -> None:
    global _installed
    _installed = say


def uninstall(say: Callable[[], None]) -> None:
    global _installed
    if _installed is say:
        _installed = None


def start_over() -> None:
    """In a forked child: the page the parent speaks to is not the child's."""

    global _installed
    _installed = None


class Pace:
    """When to speak during one wait: at once, then at most once per ``INTERVAL``.

    A movement that comes too early is owed, not dropped: a swallowed last one would
    let the alarm ring early.  ``left`` tells the waiting loop when to come back.
    """

    __slots__ = ("_next", "_owed", "_say")

    def __init__(self, say: Callable[[], None] | None = None) -> None:
        self._say = _installed if say is None else say
        self._next = -math.inf
        self._owed = False

    def moved(self) -> None:
        self._owed = self._say is not None

    def left(self) -> float:
        """Speak if it is time; return the seconds until it is, infinity when nothing is owed."""

        if not self._owed:
            return math.inf
        left = self._next - time.monotonic()
        if left > 0:
            return left
        self.settle()
        return math.inf

    def settle(self) -> None:
        """Say what is still owed, now."""

        if self._owed and self._say is not None:
            self._owed = False
            self._next = time.monotonic() + INTERVAL
            self._say()


async def changed_within(changed: asyncio.Event, seconds: float) -> None:
    """Wait for ``changed`` and clear it, or for ``seconds`` at most."""

    try:
        async with asyncio.timeout(None if seconds == math.inf else seconds):
            await changed.wait()
            changed.clear()
    except TimeoutError:
        pass
