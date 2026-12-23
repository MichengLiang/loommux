"""The current IPython cell: when it began and what its submitter expects (D-025, D-036).

loommux's cell alarm counts from the moment a cell was submitted; a
foreground wait counts from its own call, a little later.  When the inner wait
outlasts the outer alarm, the page misses the line the inner wait was about to
write.  The extension ``shellwork.ipython`` marks every cell here so a wait the
caller did not write can hand control back before the cell's alarm.

The host that submitted the cell may say what it expects, in the execute_request
metadata (the workbench's third convention, ``.aktant/notifications/docs/design.md``):
the cell's deadline and its longest quiet stretch.  Without that, only the cell's
start is known and the default ten seconds are assumed.  One per interpreter, like
the hand-off.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Cell:
    """One cell as the foreground wait sees it; moments are ``time.monotonic()``.

    ``done_within`` counts from ``sent``, when its host submitted it; waiting for the
    kernel's event loop may already have used part of it by ``started``.
    """

    started: float
    sent: float | None = None
    done_within: float | None = None
    longest_quiet: float | None = None

    @property
    def deadline(self) -> float | None:
        if self.done_within is None:
            return None
        return (self.started if self.sent is None else self.sent) + self.done_within


_current: Cell | None = None


def mark(cell: Cell) -> None:
    """Record the cell that just began."""

    global _current
    _current = cell


def clear() -> None:
    global _current
    _current = None


def current() -> Cell | None:
    """Return the cell running now, or ``None`` outside an IPython cell."""

    return _current
