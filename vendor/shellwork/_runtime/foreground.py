"""Foreground waiting: two alarms that only hand control back (design decision D-020).

Each task carries its own pair of alarms because one IPython cell may start
several tasks that deserve different budgets; the cell's expectation bounds the
whole cell, and an alarm the caller did not write follows it (D-036).  Neither
alarm touches the task: a person or an Agent who comes back at every step decides
whether to stop it, so a warning is enough where a terminal ``timeout`` would kill
because nobody is there.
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
    """Ten seconds, the default ``done_within``, as an object of its own.

    ``background=True`` needs a ``done_within`` the caller wrote (design decision
    D-037), and an unwritten one follows the cell (D-036).  A hand-written
    ``done_within=10`` counts as written, which a plain ``10`` default could not tell apart.
    """

    __slots__ = ()

    def __repr__(self) -> str:
        return "10"


# 整套工具共用一个默认：它也是 loommux 格子的默认闹钟，从交格子起算（D-025）。
DEFAULT_DONE_WITHIN: float = _TenSeconds(10)

# 赶在格子的闹钟之前交还，留给消息与页面落定：两个闹钟实际只差几十毫秒（D-025）。
_MARGIN = 0.5


def resolve_done_within(done_within: float, *, service: bool = False) -> float:
    """Return how long to wait; an unwritten one follows the cell (D-025, D-036).

    When the host said what the cell expects, an unwritten wait ends half a second
    before that deadline, so the ending or the pending line lands on the same page
    as the cell; past the deadline the page has already come back, and it waits no
    more.  A service's unwritten ``done_within`` collects its own startup log: ten
    seconds from the call, still ending before that deadline.  Without what the
    host said, the cell's default alarm is assumed for every task: 9.5 seconds
    after the cell began, and past that moment ten seconds from the call again,
    since a longer alarm may be written somewhere this side cannot read.  A written
    one is kept.
    """

    if done_within is not DEFAULT_DONE_WITHIN:
        return done_within
    cell = cell_clock.current()
    if cell is None:
        return done_within
    now = time.monotonic()
    if cell.deadline is not None:
        left = cell.deadline - _MARGIN - now
        if service:
            # 服务收的是它自己的启动日志，格子等的不是它的结果：从这一次调用算，晚起的也收得到（D-036）。
            left = min(left, DEFAULT_DONE_WITHIN)
        # 期限已经过了：页面已经交还，再等只是占着主壳；看一眼就交出去（D-036）。
        return max(left, 0.0)
    left = cell.started + DEFAULT_DONE_WITHIN - _MARGIN - now
    return left if left > 0 else done_within


def resolve_longest_quiet(longest_quiet: float | None) -> float | None:
    """Return the quiet stretch that ends the wait; an unwritten one follows the cell (D-036).

    The cell's own silence alarm brings the page back after its longest quiet
    stretch; waiting on in the foreground after that only keeps the main shell
    taken.  Without what the host said, no silence alarm is set (D-020).
    """

    if longest_quiet is not None:
        return longest_quiet
    cell = cell_clock.current()
    if cell is None or cell.longest_quiet is None:
        return None
    return max(cell.longest_quiet - _MARGIN, cell.longest_quiet / 2)


def validate_alarms(done_within: float, longest_quiet: float | None) -> tuple[float, float | None]:
    """Check the two expectations before any process exists."""

    total = _validate_timeout(done_within, name="done_within")
    if longest_quiet is None:
        return total, None
    if isinstance(longest_quiet, bool) or not isinstance(longest_quiet, Real):
        raise TypeError("longest_quiet must be a positive finite real number or None")
    quiet = float(longest_quiet)
    if not (quiet > 0 and math.isfinite(quiet)):
        raise ValueError("longest_quiet must be a positive finite real number")
    return total, quiet


def validate_show[T](show: T | None) -> T | None:
    """Check ``show`` before any process exists."""

    if show is not None and not callable(show):
        raise TypeError("show must be callable or None")
    return show


def validate_plan(
    done_within: float, longest_quiet: float | None, *, background: bool, service: bool
) -> float | None:
    """Check the start-time choice between waiting now, later, or as a service.

    Returns the appointment in seconds for ``background=True``, else ``None``.
    ``background`` is the decision not to wait now; ``done_within`` beside it is the
    expectation of when to look again (design decision D-037).
    """

    if not isinstance(service, bool):
        raise TypeError("service must be bool")
    if not isinstance(background, bool):
        if isinstance(background, Real):
            # 原来 background 收秒数：那个数是预估，与“此刻不等”这个决定分开写（D-037）。
            raise TypeError(
                "background 是“此刻不等”这个决定，写 True；预计多久有结果写在 done_within 上，"
                f"如 background=True, done_within={background!r}"
            )
        raise TypeError("background 是“此刻不等”这个决定：写 True 或 False")
    if not background:
        return None
    if service:
        raise ValueError(
            "background 不与 service 同时给：服务不会自己结束，不约时间，按格数巡检提醒"
        )
    if longest_quiet is not None:
        raise ValueError(
            "background=True 不与 longest_quiet 同时给：此刻不等，这一次没有谁听它安静多久；"
            "等它的时候写在那一次等待上"
        )
    if done_within is DEFAULT_DONE_WITHIN:
        raise ValueError(
            "background=True 要写 done_within=：预计多少秒以后有结果，到那时还在跑才提醒；"
            "照上一次的耗时写"
        )
    return _validate_timeout(done_within, name="done_within")


def wait_in_foreground(
    record: TaskRecord,
    *,
    total: float,
    longest_quiet: float | None,
    write: Callable[[str, int], None] | None = None,
    cursor: int = 0,
) -> None:
    """Wait on the caller's thread until the task ends or an alarm rings; ``total`` 0 looks once.

    With ``write``, output published after ``cursor`` goes to it as it arrives,
    together with the cursor after it, so an interrupted wait still leaves the
    caller knowing how far the page got: the way ``subprocess.run`` leaves an
    uncaptured child writing to the terminal (design decision D-033).  Written
    output is itself the movement the cell's silence alarm listens for.  Without
    ``write`` nothing is written, and whoever waits for this cell hears that the
    task moved instead.  A silence alarm rings only when one was written or the
    cell said its own (D-020, D-036).  A ``KeyboardInterrupt`` ends only this wait.
    """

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
            if longest_quiet is not None:
                last = record.last_output_at
                quiet_since = started if last is None or last < started else last
                rings = min(deadline, quiet_since + longest_quiet)
            remaining = rings - time.monotonic()
            if remaining <= 0:
                return
            record.wait_for_news(seen, min(remaining, pace.left()))
    finally:
        pace.settle()
