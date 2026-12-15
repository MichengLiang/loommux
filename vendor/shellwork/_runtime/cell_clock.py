"""When the current IPython cell began, for the default foreground wait (design decision D-025).

loommux's cell alarm counts from the moment a cell was submitted; a
foreground wait counts from its own call, a little later.  With both defaults at
ten seconds the outer alarm always rings first, and the page misses the line the
inner wait was about to write.  The extension ``shellwork.ipython`` marks the
start of every cell here so a wait the caller did not write can hand control
back before the cell's alarm.  One per interpreter, like the hand-off.
"""

from __future__ import annotations

_started: float | None = None


def mark(at: float) -> None:
    """Record the monotonic moment the current cell began."""

    global _started
    _started = at


def clear() -> None:
    global _started
    _started = None


def started() -> float | None:
    """Return when the current cell began, or ``None`` outside an IPython cell."""

    return _started
