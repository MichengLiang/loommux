"""Foreground waiting: two alarms that only hand control back (design decision D-020).

Each task carries its own pair of alarms because one IPython cell may start
several tasks that deserve different budgets; the cell header only bounds the
whole cell.  Neither alarm touches the task: a person or an Agent who comes back
at every step decides whether to stop it, so a warning is enough where a
terminal ``timeout`` would kill because nobody is there.
"""

from __future__ import annotations

import math
import time
from collections.abc import Callable
from numbers import Real

from shellwork._runtime import cell_clock
from shellwork._runtime.activity import Pace
from shellwork._runtime.task import TaskRecord, _validate_timeout


class _TenSeconds(float):
    """Ten seconds, the default wait, as an object of its own.

    ``background`` means "do not wait now" and cannot be combined with a wait the
    caller wrote (design decision D-021).  A hand-written ``wait=10`` counts as
    written, which a plain ``10`` default could not tell apart.
    """

    __slots__ = ()

    def __repr__(self) -> str:
        return "10"


DEFAULT_WAIT: float = _TenSeconds(10)

# loommux's default cell alarm, counted from submission; the same ten seconds
# as DEFAULT_WAIT because the whole toolkit shares one default.  The margin leaves
# room for the messages and the page to settle: the two alarms are tens of
# milliseconds apart in practice (design decision D-025).
_CELL_ALARM = 10.0
_MARGIN = 0.5


def resolve_wait(wait: float) -> float:
    """Return the wait to use; an unwritten one follows the cell's default alarm (D-025).

    Inside a cell, a default wait ends 9.5 seconds after the cell began, so the
    ending or the pending line lands on the same page as the cell.  A cell
    already past that point had a longer alarm written in its header; the
    default is then ten seconds from the call again.  A written wait is kept.
    """

    if wait is not DEFAULT_WAIT:
        return wait
    began = cell_clock.started()
    if began is None:
        return wait
    left = began + _CELL_ALARM - _MARGIN - time.monotonic()
    return left if left > 0 else wait


def validate_alarms(wait: float, silence: float | None) -> tuple[float, float | None]:
    """Check the alarm arguments before any process exists."""

    total = _validate_timeout(wait, name="wait")
    if silence is None:
        return total, None
    if isinstance(silence, bool) or not isinstance(silence, Real):
        raise TypeError("silence must be a positive finite real number or None")
    quiet = float(silence)
    if not (quiet > 0 and math.isfinite(quiet)):
        raise ValueError("silence must be a positive finite real number")
    return total, quiet


def validate_show[T](show: T | None) -> T | None:
    """Check ``show`` before any process exists."""

    if show is not None and not callable(show):
        raise TypeError("show must be callable or None")
    return show


def validate_plan(wait: float, *, background: float | None, service: bool) -> float | None:
    """Check the start-time choice between waiting now, later, or as a service."""

    if not isinstance(service, bool):
        raise TypeError("service must be bool")
    if background is None:
        return None
    if isinstance(background, bool):
        raise TypeError("background 收秒数：几秒以后回来看，如 background=300")
    seconds = _validate_timeout(background, name="background")
    if wait is not DEFAULT_WAIT or service:
        # 两个一起写的人要的多半是“先等一阵，没完再放后台”：那是只写 wait 的样子（D-021）。
        raise ValueError(
            "background 不与 wait、service 同时给：放到后台就是此刻不等。"
            "想先等一阵，只写 wait：到时还在跑的照样跑，装了 IPython 扩展时由监视提醒"
        )
    return seconds


def wait_in_foreground(
    record: TaskRecord,
    *,
    total: float,
    silence: float | None,
    write: Callable[[str, int], None] | None = None,
    cursor: int = 0,
) -> None:
    """Wait on the caller's thread until the task ends or an alarm rings.

    With ``write``, output published after ``cursor`` goes to it as it arrives,
    together with the cursor after it, so an interrupted wait still leaves the
    caller knowing how far the page got: the way ``subprocess.run`` leaves an
    uncaptured child writing to the terminal (design decision D-033).  Written
    output is itself the movement the cell's silence alarm listens for.  Without
    ``write`` nothing is written, and whoever waits for this cell hears that the
    task moved instead.  A silence alarm here rings only when the caller wrote it
    (D-020).  A ``KeyboardInterrupt`` ends only this wait.
    """

    if total == 0:
        return
    pace = Pace()
    started = time.monotonic()
    deadline = started + total
    seen = record.output_end if write is None else cursor
    try:
        while True:
            # Ask about the end before reading, so output published just before
            # the task became done is still in this read.
            finished = record.settled()
            if write is not None:
                text, seen = record.read_since(seen)
                if text:
                    write(text, seen)
            elif (end := record.output_end) > seen:
                seen = end
                pace.moved()
            if finished:
                return
            rings = deadline
            if silence is not None:
                last = record.last_output_at
                quiet_since = started if last is None or last < started else last
                rings = min(deadline, quiet_since + silence)
            remaining = rings - time.monotonic()
            if remaining <= 0:
                return
            record.wait_for_news(seen, min(remaining, pace.left()))
    finally:
        pace.settle()
