"""Public task resource object."""

from __future__ import annotations

import asyncio
import os
import threading
from collections.abc import Callable, Generator
from typing import cast, final

from shellwork._runtime import activity, cell_clock, page
from shellwork._runtime.foreground import (
    DEFAULT_WAIT,
    resolve_wait,
    validate_alarms,
    wait_in_foreground,
)
from shellwork._runtime.handoff import Watch, hand_off
from shellwork._runtime.output import _PrettyPrinter
from shellwork._runtime.task import TaskRecord, _validate_timeout
from shellwork.report import Reader, Report

_UNINITIALIZED_RECORD = object()

type Show = Callable[[Job], str]


@final
class Job:
    """A task identity created by :func:`shellwork.run`.

    Public observations delegate to one TaskRecord so no property can drift into
    a second lifecycle state.
    """

    __slots__ = (
        "_kept_by_caller",
        "_record",
        "_returned",
        "_said",
        "_service",
        "_show",
        "_shown_whole",
        "_watch",
    )

    def __init__(self) -> None:
        # Public construction remains forbidden.  This unreachable sentinel
        # only gives static analysis an initialization path; the private
        # factory bypasses __init__ with object.__new__ and installs the real
        # TaskRecord before returning the Job.
        self._record = cast(TaskRecord, _UNINITIALIZED_RECORD)
        self._show: Show | None = None
        self._kept_by_caller = False
        self._service = False
        self._watch: Watch | None = None
        self._said: tuple[object, ...] | None = None
        self._shown_whole = False
        self._returned = False
        raise TypeError("Job objects are created by shellwork.run()")

    @classmethod
    def _from_record(cls, record: TaskRecord) -> Job:
        job = object.__new__(cls)
        job._record = record
        job._show = None
        # Started with wait=0: the code that started it looks after it, so it
        # is never handed to a watch on its own.
        job._kept_by_caller = False
        job._service = False
        job._watch = None
        # Where a line about this Job was last written, and whether there is nothing
        # more of it to show there (design decisions D-026, D-032).
        job._said = None
        job._shown_whole = False
        job._returned = False
        return job

    @property
    def number(self) -> int:
        """Return the job number, the ``3`` in ``jobs["%3"]``; it is never given out again."""

        return self._record.number

    @property
    def _ended_at(self) -> float | None:
        return self._record.ended_at

    @property
    def _command(self) -> str:
        return self._record.command

    @property
    def args(self) -> tuple[str, ...]:
        """Return the immutable argv tuple fixed at admission."""

        return self._record.args

    @property
    def done(self) -> bool:
        """Return whether leader exit and EOF on both output pipes are settled."""

        return self._record.done

    @property
    def ok(self) -> bool | None:
        """Return exit success, or ``None`` while the Job remains active.

        A Job stopped by its ``timeout`` is not ok, whatever code it exited with.
        """

        return self._record.ok

    @property
    def timed_out(self) -> bool:
        """Return whether the Job was stopped because its ``timeout`` passed."""

        return self._record.timed_out

    @property
    def pid(self) -> int:
        """Return the leader's host process ID, fixed at admission.

        On POSIX the Job runs in its own session, so this is also the session ID
        and process-group ID that host tools such as ``ps -s`` select by. The
        value stays readable after completion, when the host may already have
        reused the number for an unrelated process.
        """

        return self._record.pid

    @property
    def returncode(self) -> int | None:
        """Return the host platform's leader return code after Job completion."""

        return self._record.returncode

    @property
    def output(self) -> str:
        """Return the current snapshot of stdout and stderr joined in arrival order.

        The two pipes are read separately, so lines both wrote at nearly the
        same moment may sit in a different order than a terminal would show;
        each pipe's own order is kept.
        """

        return self._record.output

    @property
    def stdout(self) -> str:
        """Return the current immutable snapshot of the task's stdout."""

        return self._record.stdout

    @property
    def stderr(self) -> str:
        """Return the current immutable snapshot of the task's stderr."""

        return self._record.stderr

    @property
    def report(self) -> Report:
        """Return what the command reported, as a structure, for a Job whose reader knows it.

        The Jobs of :func:`shellwork.pytest`, :func:`shellwork.ruff` and the other
        tools have one; the page already shows its summary.  pytest's can be read
        while it runs.  When there is nothing to read, because the command is still
        running or ended without a report, this raises
        :class:`shellwork.report.ReportError` saying so.
        """

        show = self._show
        if not isinstance(show, Reader):
            raise AttributeError(
                "这条命令没有认得的报告，看 job.output；有报告的是 "
                "shellwork.pytest、ruff、basedpyright、git_status、git_log"
            )
        return show.read(self)

    @property
    def elapsed(self) -> float:
        """Return seconds since the task was accepted; once done, the total.

        Read from a monotonic clock.  A finished Job keeps the value it had at
        the moment it became done.
        """

        return self._record.elapsed

    @property
    def since_output(self) -> float:
        """Return seconds since the task last produced output.

        Before any output it counts from acceptance; once done, it stops at the
        moment the Job became done.  A long quiet stretch on a running Job is
        the usual sign that it is waiting on something.
        """

        return self._record.since_output

    def read_since(self, offset: int) -> tuple[str, int]:
        """Return joined output (:attr:`output`) published after ``offset`` and the next cursor.

        ``offset`` is a cursor this method returned earlier; callers never do
        arithmetic on it, which keeps chunk boundaries private.  Text already
        returned is never returned again, and one read costs the new text rather
        than the whole history the full snapshot would re-join.
        """

        return self._record.read_since(offset)

    def wait(
        self, wait: float = DEFAULT_WAIT, silence: float | None = None, *, quiet: bool = False
    ) -> Job:
        """Wait another round on the caller's thread and return this Job.

        The rules are those of :func:`shellwork.run`: the round ends when the
        task ends or ``wait`` seconds pass, and, when you write ``silence``, also after
        that many seconds without new output; the output stays on the Job, and the
        same few lines are written.
        A ``show`` given at start applies here too.  ``quiet=True`` writes nothing,
        for code that looks after its own task.
        The alarms and a ``KeyboardInterrupt`` end only the wait; the task keeps
        running.  In a kernel with the ``shellwork.ipython`` extension, a task still
        running afterwards is handed to a watch that reminds you on every page, and a
        ``wait`` you do not write ends 9.5 seconds after the cell began, before
        the cell's own ten-second alarm.
        """

        if not isinstance(quiet, bool):
            raise TypeError("quiet must be bool")
        total, silent = validate_alarms(resolve_wait(wait), silence)
        return self._round(total, silent, quiet=quiet)

    def background(self, seconds: float) -> Job:
        """Look at this Job again in ``seconds``, without waiting now; return it.

        In a kernel with the ``shellwork.ipython`` extension the Job is handed to
        a watch with that appointment, or the watch it already has is given a new
        one; from then on every page reminds you until you wait, make another
        appointment, or stop it.  A service has no appointment: ``ValueError``.
        """

        seconds = _validate_timeout(seconds, name="seconds")
        if self._service:
            raise ValueError("服务不约时间：它不会自己结束，按格数巡检提醒")
        if self.done:
            return self
        self._kept_by_caller = False
        self._appoint(seconds)
        if self._watch is not None:
            self._say(f"%{self._record.number} 在后台，约在 {_duration(seconds)} 以后")
        return self

    def _start(
        self,
        total: float,
        silence: float | None,
        *,
        show: Show | None,
        background: float | None,
        service: bool,
    ) -> Job:
        """Carry out the choice made at start: wait now, look later, or keep it as a service."""

        self._show = show
        self._service = service
        if background is not None:
            self._appoint(background)
            if self._watch is not None:
                self._say(f"%{self._record.number} 在后台，约在 {_duration(background)} 以后")
            return self
        if total == 0:
            if service:
                self._after_round(quiet=False)
            else:
                self._kept_by_caller = True
            return self
        return self._round(total, silence, quiet=False)

    def _round(self, total: float, silence: float | None, *, quiet: bool) -> Job:
        """One foreground wait, then decide who looks after the Job (design decision D-021)."""

        if total == 0:
            return self
        try:
            wait_in_foreground(self._record, total=total, silence=silence)
        except KeyboardInterrupt:
            self._round_over(quiet=quiet)
            raise
        self._round_over(quiet=quiet)
        return self

    def _round_over(self, *, quiet: bool) -> None:
        if not quiet:
            self._write_page()
        self._after_round(quiet=quiet)

    def _after_round(self, *, quiet: bool) -> None:
        if self.done:
            # The ending is already written where the reader looks; a watch
            # still following it would send it again as a letter.
            watch = self._watch
            if watch is not None and watch.status == "running":
                watch.cancel()
            self._watch = None
            return
        if self._kept_by_caller:
            return
        if self._service:
            if self._watch is None:
                self._watch = hand_off(self, remind=None, service=True)
            return
        self._appoint(0)
        if self._watch is not None and not quiet:
            # 卡住的任务平常按 cancel：先请它停，宽限期到了补一刀；现成的动作给温和的那一个。
            self._say(
                f"→ %{self._record.number} 待处理：.wait(秒) 接着等 · .background(秒) 放后台 · .cancel() 停掉"
            )

    def _appoint(self, seconds: float) -> None:
        watch = self._watch
        if watch is not None and watch.status == "running":
            watch.remind(seconds)
        else:
            self._watch = hand_off(self, remind=seconds, service=False)

    def _progress(self, latest: str) -> str:
        # The line is refreshed only when output arrives, so "last output N s ago"
        # would always read zero; the elapsed time and the latest line are what move.
        record = self._record
        return f"%{record.number} · {_duration(record.elapsed)} · {latest}"

    def __await__(self) -> Generator[object, None, Job]:
        """Wait on the running asyncio loop until the Job is done; return the Job.

        There is no deadline: how long to wait belongs to the caller, for
        example ``asyncio.timeout`` or ``anyio.fail_after`` around the await,
        followed by a control action if the caller wants the task to end.
        Cancelling or interrupting the await ends only this observation; the
        task keeps running and stays reachable through the variable or ``jobs``.
        An internal supervision failure raises ``RuntimeError``.  The wait never
        blocks the event loop, so other tasks on it keep running.
        """

        return self._settle().__await__()

    async def _settle(self) -> Job:
        loop = asyncio.get_running_loop()
        changed = asyncio.Event()

        def wake() -> None:
            try:
                loop.call_soon_threadsafe(changed.set)
            except RuntimeError:
                # The loop closed between the listener snapshot and this call;
                # nobody is waiting anymore, and the Supervisor thread that
                # runs this must not fail for it.
                pass

        # Listen before the first look, so a fact published in between still
        # sets the event instead of slipping past both.
        self._record.add_listener(wake)
        pace = activity.Pace()
        seen = self._record.output_end
        try:
            while not self._record.settled():
                if (end := self._record.output_end) > seen:
                    seen = end
                    pace.moved()
                await activity.changed_within(changed, pace.left())
        finally:
            self._record.remove_listener(wake)
        return self

    def cancel(self, grace: float = 3.0) -> None:
        """Request TERM followed by a Supervisor-owned KILL deadline.

        The call returns after recording the plan. A task still active after the
        non-negative finite ``grace`` receives SIGKILL. Repeated calls can
        shorten the established deadline and never postpone it.
        """

        self._record.request_cancel(grace)

    def interrupt(self) -> None:
        """Submit one interrupt request with no deadline and no escalation.

        The deliberate counterpart of :meth:`cancel`: an interrupt asks a task to
        react, while a cancel promises that it ends. POSIX delivers SIGINT to the
        Job's own process group under the same reuse guard as the termination
        request. Windows has no per-group SIGINT, so it delivers the console
        interrupt event instead, which is the same event the graceful cancel phase
        sends; neither platform falls back to forced termination.
        """

        self._record.request_interrupt()

    def kill(self) -> None:
        """Terminate the task now, with no TERM request and no deadline.

        The third control action. An interrupt is a request the task may ignore,
        a cancel is a promise that it ends on a Supervisor-owned deadline, and
        this is the operator deciding not to wait any longer. No graceful request
        goes out first, so a task already unwinding from a TERM has that cleanup
        cut short by design; that is what the button means rather than a cost of
        its implementation. A finished Job and a repeated call both do nothing.
        """

        self._record.force_kill()

    def _here(self) -> tuple[object, ...]:
        """Name the page a line written now lands on, and what it can say."""

        return cell_clock.started(), threading.get_ident(), self.done

    def _say(self, line: str) -> None:
        print(line)
        self._said, self._shown_whole = self._here(), True

    def _write_page(self, *, returned: bool = False) -> None:
        """Write what a page gets about this Job: its line, then what stands under it.

        ``returned`` is a watch about to hand the Job back: what loommux displays
        next is this same page, so nothing more of it is shown.
        """

        below, whole = self._below()
        print("\n".join([self._describe(), below] if below else [self._describe()]), flush=True)
        self._said, self._shown_whole = self._here(), whole or returned
        self._returned = returned

    def _below(self) -> tuple[str, bool]:
        """Return the lines under the first one, and whether there is nothing more to show.

        Success needs only its ending; the output is asked for when it is wanted.  A
        failure is what nearly every reader asks about next, so its last lines come
        along, as do those of a service: where it listens is why it was waited for.
        """

        record, show, done = self._record, self._show, self.done
        if show is not None:
            return page.shown(lambda: show(self)), True
        if record.stopped_by_caller:
            return "", not done
        if self._service or (done and not self.ok):
            recent, more = record.recent_output()
            text, everything = page.tail(
                recent, more=more, whole=f"shellwork.jobs[{self.number}].output"
            )
            return text, everything or not done
        if done:
            return "", record.output_end == 0
        latest = page.latest_line(record.recent_output()[0])
        return (f"最近一行：{latest}" if latest else ""), True

    def _ipython_display_(self) -> None:
        """Show the Job as a cell's last expression: its ending and its output, each once.

        When this page already has the ending, because the wait wrote it, only the
        output is added (design decision D-026).  A task that has ended since,
        another cell, and a glance on its own thread each show both.  Raising
        ``NotImplementedError`` is how IPython is told to go on to ``_repr_pretty_``.
        """

        if cell_clock.started() is None:
            raise NotImplementedError
        if self._said != self._here():
            if self._show is None and self.done:
                # The whole output follows, so its last lines are not written before it.
                print(self._describe())
                self._said, self._shown_whole = self._here(), self._record.output_end == 0
            else:
                self._write_page()
        elif self._returned:
            # That page was the watch's; on the cell's own nothing is written yet.
            self._said = None
        self._returned = False
        if not self._shown_whole:
            output = self.output
            print(output, end="" if output.endswith("\n") else "\n")
            self._shown_whole = True

    def _repr_pretty_(self, printer: _PrettyPrinter, cycle: bool) -> None:
        # A watch returns the Job for later use. The pretty hook keeps that
        # result intact and lets the observer display it without knowing Job semantics.
        del cycle
        printer.text(self._describe())

    def __repr__(self) -> str:
        return self._describe(compact=False)

    def _describe(self, *, compact: bool = True) -> str:
        record = self._record
        returncode = self.returncode
        limit = "" if record.timeout is None else f"timeout={record.timeout:g}s"
        if record.supervision_failed:
            status = f"supervision-failed · {_duration(record.elapsed)}"
        elif returncode is not None:
            elapsed = _duration(record.elapsed)
            if compact:
                outcome = (
                    f"信号 {-returncode}"
                    if os.name == "posix" and returncode < 0
                    else f"退出码 {returncode}"
                )
                if record.timed_out:
                    outcome = f"到了 {limit}，已停掉 · {outcome}"
                return f"%{record.number} · {outcome} · 耗时 {elapsed}"
            status = f"done returncode={returncode} · {elapsed}"
            if record.timed_out:
                status += f" · 到了 {limit}，已停掉"
        else:
            status = f"running {_duration(record.elapsed)} · 最后输出 {_duration(record.since_output)} 前"
            if limit:
                status += f" · {limit}"

        command = record.command
        if len(command) > 80:
            command = f"{command[:77]}..."
        return f"<Job %{record.number} {status} · command={command!r}>"


def _duration(seconds: float) -> str:
    """Whole seconds written the way a person reads them: 52s, 2m10s, 1h02m."""

    whole = int(seconds)
    if whole < 60:
        return f"{whole}s"
    if whole < 3600:
        return f"{whole // 60}m{whole % 60:02d}s"
    return f"{whole // 3600}h{whole % 3600 // 60:02d}m"
