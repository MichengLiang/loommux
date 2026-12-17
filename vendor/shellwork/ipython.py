"""IPython extension: Jobs that outlive their wait are handed to loommux watches.

Load it in a kernel served by loommux::

    %load_ext shellwork.ipython

From then on, a Job still running after its foreground wait, a Job started with
``background=``, and a service started with ``service=True`` are each handed to
a watch named after the job number (``%4``).  loommux's andon takes over
from there: a Job past its appointment lights ⏰ on every page until you wait,
make another appointment with ``job.background(seconds)``, or stop it; one that
ends by itself is delivered once as 📬; services are listed every 20 cells.
``wait=0`` hands nothing over.  Without loommux's ``watches`` in the
namespace, Jobs run as usual and nobody reminds you.

Cancelling such a watch stops only the following.  When the Job is still
running at that moment, the follower says so once, as an environment notice on
the page: the job number, how to stop the Job and how to follow it again.

While a cell waits for a Job whose output is not written (captured, ``show``, a quiet
wait, ``await job``), the extension tells loommux that the Job moves, so the cell's
silence alarm does not ring for a task at work.

It also marks when each cell begins, so a foreground wait you do not
write ends 9.5 seconds after that, before the cell's own ten-second alarm: the
ending or the pending line then lands on the same page as the cell.
"""

from __future__ import annotations

import asyncio
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from shellwork._runtime import activity, cell_clock, handoff
from shellwork._runtime.page import latest_line
from shellwork.job import Job


@dataclass(frozen=True)
class _Installed:
    hand_off: handoff.HandOff
    mark_cell: Callable[[object], None]
    moved: Callable[[], None]


_installed: dict[int, _Installed] = {}

# The workbench notice convention: a display message of this MIME type is environment
# speech, and loommux puts it on the page apart from the cell's output.  It is the
# same message loommux.notify sends; publishing it directly keeps shellwork free of a
# loommux import, as the vitals do.
NOTICE_MIME = "application/vnd.workbench.notice"

# Its sibling: "what this cell waits for has moved".  The content is not read and
# nothing is drawn; loommux restarts the silence alarm of whoever waits for the cell.
ACTIVITY_MIME = "application/vnd.workbench.activity"


def load_ipython_extension(ip: Any) -> None:  # noqa: ANN401 - IPython's shell, not imported here
    """Install the hand-off for this IPython shell and mark when each cell begins."""

    namespace = ip.user_ns

    def say(text: str) -> None:
        ip.display_pub.publish({NOTICE_MIME: text, "text/plain": text})

    def hand_off(job: Job, remind: float | None, service: bool) -> handoff.Watch | None:
        watches = namespace.get("watches")
        if watches is None:
            return None
        return watches.start(
            f"%{job._record.number}",
            follow(job, service=service, say=say),
            remind=remind,
            service=service,
        )

    def mark_cell(info: object) -> None:
        del info
        cell_clock.mark(time.monotonic())

    def moved() -> None:
        ip.display_pub.publish({ACTIVITY_MIME: ""})

    _installed[id(ip)] = _Installed(hand_off, mark_cell, moved)
    handoff.install(hand_off)
    activity.install(moved)
    ip.events.register("pre_run_cell", mark_cell)


def unload_ipython_extension(ip: Any) -> None:  # noqa: ANN401
    """Remove what was installed for this IPython shell."""

    installed = _installed.pop(id(ip), None)
    if installed is not None:
        handoff.uninstall(installed.hand_off)
        activity.uninstall(installed.moved)
        ip.events.unregister("pre_run_cell", installed.mark_cell)
        cell_clock.clear()


async def follow(
    job: Job, *, service: bool, say: Callable[[str], None] | None = None
) -> Job | None:
    """Follow ``job`` from a watch until it is done, then return it.

    While it runs, one line refreshed in place says how far it has got, at most
    once a second: it is what a page shows of a running watch, and it keeps the
    watch's silence alarm from ringing.  At the end that line is wiped and the Job's
    ending is written, with the last lines of a failure or ``show(job)`` under it;
    an ending already in front of the reader (the foreground saw it, or the cell
    showed the Job) is not written again, and nothing is returned.
    A service writes nothing while it runs.  Cancelling the watch stops only the
    following; if the Job is still running then, ``say`` is told so once (design
    decision D-021).
    """

    record = job._record
    line = _Line()
    pace = activity.Pace(lambda: line.write(job._progress(latest_line(record.recent_output()[0]))))
    seen = 0
    loop = asyncio.get_running_loop()
    changed = asyncio.Event()

    def wake() -> None:
        try:
            loop.call_soon_threadsafe(changed.set)
        except RuntimeError:
            # The loop closed; nobody follows anymore, and the Supervisor
            # thread calling this must not fail for it.
            pass

    # Listen before the first look, so a fact published in between still wakes us.
    record.add_listener(wake)
    try:
        while not record.settled():
            if not service and (end := record.output_end) > seen:
                seen = end
                pace.moved()
            await activity.changed_within(changed, pace.left())
    except asyncio.CancelledError:
        # Readers are taught "cancel() stops a watch"; a cancelled watch sends no
        # 📬 and its ⏰ goes out, so without this line a still-running Job would
        # vanish from the page as if it had been stopped (D-021).
        if say is not None and not record.settled():
            number = record.number
            say(
                f"watch %{number} 取消了，只停了跟随：作业 %{number} 还在跑。"
                f'停它 shellwork.jobs["%{number}"].cancel()，'
                f'再跟上 shellwork.jobs["%{number}"].background(秒)'
            )
        raise
    finally:
        record.remove_listener(wake)
    line.wipe()
    if job._ending_seen:
        # The foreground or the cell already showed the ending; the cancel that says so
        # may arrive after this coroutine's last await, so it is checked here too (D-033).
        return None
    job._write_page(returned=True)
    return job


class _Line:
    """One line refreshed in place on the watch's own output."""

    __slots__ = ("_width",)

    def __init__(self) -> None:
        self._width = 0

    def write(self, text: str) -> None:
        # Pad over a longer previous refresh: a terminal overwrites only the
        # characters written after the carriage return.
        sys.stdout.write("\r" + text.ljust(self._width))
        sys.stdout.flush()
        self._width = len(text)

    def wipe(self) -> None:
        if self._width:
            sys.stdout.write("\r" + " " * self._width + "\r")
