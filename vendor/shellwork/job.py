"""Public task resource object."""

from __future__ import annotations

import asyncio
import functools
import os
import re
import subprocess
import threading
import time
from collections.abc import Callable, Generator
from typing import cast, final

from shellwork._runtime import activity, cell_clock, page
from shellwork._runtime.foreground import (
    DEFAULT_DONE_WITHIN,
    Alarms,
    set_alarms,
    wait_in_foreground,
)
from shellwork._runtime.handoff import Watch, hand_off
from shellwork._runtime.output import _PrettyPrinter
from shellwork._runtime.ready import ReadyLine
from shellwork._runtime.task import TaskRecord, _validate_timeout
from shellwork.report import Reader, Report

_UNINITIALIZED_RECORD = object()

type Show = Callable[[Job], str]

# subprocess.Popen 的词，在 Job 上意思对不上的（D-033）：报错说出该写什么，照 run() 拒收参数的口气。
_POPEN_HABITS = {
    "communicate": (
        "输出一直收在 job.stdout、job.stderr 上；等它用 job.wait(秒)；"
        "给标准输入的数据在启动时写 run(..., input=...)"
    ),
}


# job.wait() 照 Popen.wait 的手写来的 timeout=，与 Shellwork 自己的旧名字（D-037）：说出该写什么。
_WAIT_WORDS = {
    "timeout": (
        "Job.wait() 不收 timeout=：它到点交回 Job、不抛异常，预计还要几秒写在第一个参数，如 job.wait(60)；"
        "到点还没成要异常，等完写 job.check_returncode()"
    ),
    "wait": "Job.wait() 不收 wait=：写 done_within=（预计还要几秒做完），或写在第一个参数，如 job.wait(60)",
    "silence": "Job.wait() 不收 silence=：写 longest_quiet=（健康时两次输出之间最长安静多久）",
}
_BACKGROUND_WORDS = {
    "seconds": (
        "Job.background() 不收 seconds=：写 done_within=（预计还要几秒做完），"
        "或写在第一个参数，如 job.background(60)"
    ),
}


def _tells[**P, R](words: dict[str, str]) -> Callable[[Callable[P, R]], Callable[P, R]]:
    """Answer keywords written from ``Popen`` or from the old names with what to write instead."""

    def decorate(method: Callable[P, R]) -> Callable[P, R]:
        @functools.wraps(method)
        def guarded(*args: P.args, **kwargs: P.kwargs) -> R:
            for name, advice in words.items():
                if name in kwargs:
                    raise TypeError(advice)
            return method(*args, **kwargs)

        return guarded

    return decorate


def raise_unless_succeeded(job: Job, *, waited: float) -> None:
    """Raise as ``subprocess`` would for a failed run; a still running task is not stopped (D-033).

    ``waited`` is how long somebody waited, the timeout a ``TimeoutExpired`` reports
    for a task that is still running.
    """

    where = f"shellwork.jobs[{job.number}]"
    command = job.args if job._cmd is None else job._cmd
    error: subprocess.SubprocessError
    if not job.done:
        error = subprocess.TimeoutExpired(
            command, round(waited, 1), output=job.stdout, stderr=job.stderr
        )
        error.add_note(
            f"任务还在跑，没有停：{where}。要它跑完再查，照上一次的耗时写 run() 的 done_within=，或先 job.wait(预计还要几秒)"
        )
    elif job.timed_out:
        error = subprocess.TimeoutExpired(
            command, job._record.timeout or 0, output=job.stdout, stderr=job.stderr
        )
        error.add_note(f"到了 timeout=，已整组停掉：{where}")
    elif job.returncode:
        error = subprocess.CalledProcessError(
            job.returncode, command, output=job.stdout, stderr=job.stderr
        )
        error.add_note(f"输出在 {where}.output")
    else:
        return
    # except 里的代码拿着它接着等、读或停，不必再去 jobs 里找。
    error.job = job  # pyright: ignore[reportAttributeAccessIssue]
    raise error


@final
class Job:
    """A task identity created by :func:`shellwork.run`.

    Public observations delegate to one TaskRecord so no property can drift into
    a second lifecycle state.
    """

    __slots__ = (
        "_capture",
        "_cmd",
        "_ending_seen",
        "_kept_by_caller",
        "_line_open",
        "_ready",
        "_record",
        "_returned",
        "_said",
        "_service",
        "_show",
        "_shown_whole",
        "_watch",
        "_written",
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
        self._ready: ReadyLine | None = None
        self._watch: Watch | None = None
        self._said: tuple[object, ...] | None = None
        self._shown_whole = False
        self._returned = False
        self._capture = False
        self._written = 0
        self._line_open = False
        self._cmd: str | list[str] | None = None
        self._ending_seen = False
        raise TypeError("Job objects are created by shellwork.run()")

    @classmethod
    def _from_record(cls, record: TaskRecord) -> Job:
        job = object.__new__(cls)
        job._record = record
        job._show = None
        # Started with done_within=0: the code that started it looks after it, so it
        # is never handed to a watch on its own.
        job._kept_by_caller = False
        job._service = False
        # The line that says a service is up, when its starter knew one (D-041).
        job._ready = None
        job._watch = None
        # Where a line about this Job was last written, and whether there is nothing
        # more of it to show there (design decisions D-026, D-033).
        job._said = None
        job._shown_whole = False
        job._returned = False
        # capture_output=True at start: foreground waits keep the output on the Job.
        job._capture = False
        # How far the output has been written to a page by foreground waits, and
        # whether the last piece written left its line open (D-033).
        job._written = 0
        job._line_open = False
        # The command as the caller wrote it, for the exceptions check raises: with an
        # engine, args is the engine's whole argv (D-033).
        job._cmd = None
        # The ending is already in front of the reader: a watch following it sends no letter.
        job._ending_seen = False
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
    def ready(self) -> re.Match[str] | None:
        """Return the match of the line ``ready=`` described at start, or ``None`` before it is there.

        ``job.ready.string`` is that whole line as a terminal leaves it standing; with a
        pattern that has groups, ``job.ready[1]`` is the port or the address.  It stays
        after the service has ended.  A Job started without ``ready=`` raises
        ``AttributeError``: nobody said which line would mean it.
        """

        if self._ready is None:
            raise AttributeError(
                '启动时没有说哪一行算起好：写 run(..., service=True, ready="Local:")；日志在 job.output'
            )
        return self._ready.look(self._record)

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

    @_tells(_WAIT_WORDS)
    def wait(
        self,
        done_within: float = DEFAULT_DONE_WITHIN,
        longest_quiet: float | None = None,
        *,
        quiet: bool = False,
    ) -> Job:
        """Wait another round on the caller's thread and return this Job.

        The rules are those of :func:`shellwork.run`: the round ends when the
        task ends or ``done_within`` seconds pass (how much longer you expect it to
        take), or after ``longest_quiet`` seconds without new output.  Output arriving during the round is
        written as it comes, then the ending line; output that arrived while nobody
        waited is not written again, one line says how much and where it is.
        ``capture_output=True`` and a ``show`` given at start apply here too.
        ``quiet=True`` writes nothing, for code that looks after its own task.
        ``done_within=0`` returns at once and writes nothing.
        A service started with ``ready=`` is waited for until it is up, and a wait returns
        at once when it already is; after a cancel, an interrupt or another signal, until it ends.
        The alarms and a ``KeyboardInterrupt`` end only the wait; the task keeps
        running.  In a kernel with the ``shellwork.ipython`` extension, a task still
        running afterwards is handed to a watch that reminds you on every page, and
        the two you do not write follow the cell, as in :func:`shellwork.run`.
        """

        if not isinstance(quiet, bool):
            raise TypeError("quiet must be bool")
        alarms = set_alarms(done_within, longest_quiet, service=self._service)
        if done_within == 0:
            return self
        return self._round(alarms, quiet=quiet)

    @_tells(_BACKGROUND_WORDS)
    def background(self, done_within: float) -> Job:
        """Stop waiting for this Job now and look again when it should be done; return it.

        ``done_within`` is how many more seconds you expect it to take.  In a kernel
        with the ``shellwork.ipython`` extension the Job is handed to a watch with
        that appointment, or the watch it already has is given a new one; from then
        on every page reminds you until you wait, make another appointment, or stop
        it.  A service has no appointment: ``ValueError``.
        """

        seconds = _validate_timeout(done_within, name="done_within")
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
        alarms: Alarms,
        *,
        show: Show | None,
        appointment: float | None,
        service: bool,
        ready: ReadyLine | None,
        kept_by_caller: bool,
        capture: bool = False,
    ) -> Job:
        """Carry out the choice made at start: wait now, look later, or keep it as a service.

        ``kept_by_caller`` is a written ``done_within=0``.  An alarm of 0 seconds taken
        from a cell whose deadline has gone by is not that: the Job is looked at once
        and handed over like any other still running (D-036).
        """

        self._show = show
        self._service = service
        self._ready = ready
        self._capture = capture
        if appointment is not None:
            self._appoint(appointment)
            if self._watch is not None:
                self._say(f"%{self._record.number} 在后台，约在 {_duration(appointment)} 以后")
            return self
        if kept_by_caller:
            if not service:
                self._kept_by_caller = True
            elif self.done:
                self._ending_shown()
            else:
                self._keep_as_service()
            return self
        return self._round(alarms, quiet=False, starting=True)

    def _round(self, alarms: Alarms, *, quiet: bool, starting: bool = False) -> Job:
        """One foreground wait, then decide who looks after the Job (design decision D-021).

        Output is written as it arrives unless it is captured, ``show`` says what to
        look at, or the wait is quiet (D-033).  The first round, inside ``run()``,
        writes everything from the start; a later one first says what arrived while
        nobody waited.
        """

        writes = not (quiet or self._capture or self._show is not None)
        # A service that was asked to end is waited for to its end, up or not (D-041).
        ready = None if self._record.may_be_ending else self._ready
        began = time.monotonic()
        try:
            if writes:
                if not starting:
                    self._skip_unwatched()
                rang = wait_in_foreground(
                    self._record, alarms, ready=ready, write=self._echo, cursor=self._written
                )
            else:
                rang = wait_in_foreground(self._record, alarms, ready=ready)
        except KeyboardInterrupt:
            # No alarm rang, and whoever sent the interrupt knows why the wait is over.
            self._round_over(quiet=quiet, waited=time.monotonic() - began, rang=None)
            raise
        self._round_over(quiet=quiet, waited=time.monotonic() - began, rang=rang)
        return self

    def _echo(self, text: str, cursor: int) -> None:
        print(text, end="", flush=True)
        self._written = cursor
        self._line_open = not text.endswith("\n")

    def _skip_unwatched(self) -> None:
        """Say how much output arrived while nobody waited, instead of writing it now.

        A build left in the background for minutes would otherwise come back as its
        whole log at once, cut short by the page and seldom the stretch wanted (D-033).
        """

        skipped, self._written = self._record.read_since(self._written)
        if skipped:
            lines = skipped.count("\n") + (not skipped.endswith("\n"))
            print(
                f"……没等着的时候到了 {lines} 行输出，全文在 shellwork.jobs[{self.number}].output",
                flush=True,
            )

    def _round_over(self, *, quiet: bool, waited: float, rang: str | None) -> None:
        if not quiet:
            self._write_ending()
        self._after_round(quiet=quiet, waited=waited, rang=rang)

    def _write_ending(self) -> None:
        """Write the line that ends a foreground wait, after the output it wrote (D-026, D-033).

        The output is already on the page, or the caller keeps it on the Job, so no
        last lines follow; a ``show`` given at start writes its text under the line.
        """

        lines = [self._describe()]
        show = self._show
        if show is not None and (shown := page.shown(lambda: show(self))):
            lines.append(shown)
        print(("\n" if self._line_open else "") + "\n".join(lines), flush=True)
        self._line_open = False
        self._said = self._here()
        # Captured output of an ended Job is still to be shown if it is a cell's last
        # expression; a running one shows only its lines, and show has said what to see.
        self._shown_whole = (
            not (self._capture and self._show is None and self.done) or self._record.output_end == 0
        )

    def _after_round(self, *, quiet: bool, waited: float, rang: str | None) -> None:
        if self.done:
            self._ending_shown()
            return
        if self._kept_by_caller:
            return
        if self._service:
            self._keep_as_service()
            if self._ready is not None and not quiet and not self._record.may_be_ending:
                self._say_whether_ready(self._ready, rang)
            return
        self._appoint(0)
        if self._watch is not None and not quiet:
            # 这一行只在交给了监视时写，宿主就是有 watches 的那一家：接着等的默认是它的 wait，主壳空着；
            # 在格子里等才用 .wait()，它占着主壳（D-037、loommux#053）。卡住的任务平常按 cancel：先请它停，
            # 宽限期到了补一刀；现成的动作给温和的那一个。为什么回来写在前面：下一次要改的就是那个数（shellwork#006）。
            why = "" if rang is None else f"{rang}，"
            lines = [
                f"→ %{self._record.number} {why}待处理：接着等用 wait · .wait(还要几秒) 在格子里等"
                " · .background(还要几秒) 放后台 · .cancel() 停掉"
            ]
            if (limit := self._record.timeout) is not None:
                # 照 subprocess 的手，timeout= 常被读成“等到这时”；这一格却已经交还了（shellwork#004、D-037）。
                lines.append(
                    f"  timeout={limit:g} 只管到点停掉，不管等多久；等多久写 done_within=，或写在格子上"
                    f"（这一次等了 {_duration(waited)}）"
                )
            self._say("\n".join(lines))

    def _say_whether_ready(self, ready: ReadyLine, rang: str | None) -> None:
        found = ready.look(self._record)
        if found is not None:
            self._say(f"→ %{self.number} 起好了：{page.one_line(found.string)}")
            return
        # 到了还没等到，多半是写错了那几个字，或者真的慢：两样都要看日志才知道（D-041）。
        why = "" if rang is None else f"{rang}，"
        self._say(
            f"→ %{self.number} {why}还没等到 {ready!r}：对一下日志里写的是什么（job.output）"
            " · .wait(还要几秒) 接着等它起好 · .cancel() 停掉"
        )

    def _keep_as_service(self) -> None:
        if self._watch is None:
            self._watch = hand_off(self, remind=None, service=True)

    def _ending_shown(self) -> None:
        """The ending is in front of the reader: a watch still following the Job sends no letter.

        Cancelling the watch is not enough on its own: the follower may already be past its
        last ``await`` when the cancel arrives, so it also checks ``_ending_seen`` (D-033).
        """

        self._ending_seen = True
        watch = self._watch
        if watch is not None and watch.status == "running":
            watch.cancel()
        self._watch = None

    def _appoint(self, seconds: float) -> None:
        watch = self._watch
        if watch is not None and watch.status == "running":
            watch.background(seconds)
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

        The call returns after recording the plan. Whoever of the task's group is still
        there after the non-negative finite ``grace`` receives SIGKILL: the Job is done
        as soon as its leader and its output are, and the deadline stands for the rest
        (design decision D-040). Repeated calls can shorten the established deadline,
        also then, and never postpone it.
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

    def poll(self) -> int | None:
        """Return :attr:`returncode`, as ``subprocess.Popen.poll`` does: ``None`` while it runs.

        The Job is done only when its output pipes have closed too, so a leader that
        has exited while a descendant still holds a pipe still reads ``None`` here.
        """

        return self.returncode

    def check_returncode(self) -> None:
        """Raise unless the Job ended with exit code 0, as ``CompletedProcess.check_returncode``.

        A nonzero exit raises ``subprocess.CalledProcessError`` with the output; a
        Job stopped by its ``timeout`` raises ``subprocess.TimeoutExpired``.  A Job
        still running has no verdict yet, so it raises ``subprocess.TimeoutExpired``
        too, and is not stopped.  These are the exceptions ``run(..., check=True)``
        raises (design decision D-033).
        """

        raise_unless_succeeded(self, waited=self.elapsed)

    def terminate(self) -> None:
        """Ask the whole group to end, once, with no deadline: ``Popen.terminate`` for the group.

        POSIX sends SIGTERM to the Job's own process group; what the task does
        with it is up to the task, and nothing follows.  :meth:`cancel` is the
        same request with a promise that it ends.  On Windows the whole process tree
        is ended, as ``shellwork.Popen.terminate`` does there.  The Job then counts
        as stopped by the caller, not as a failure.
        """

        self._record.request_termination()

    def send_signal(self, sig: int) -> None:
        """Send ``sig`` to the Job's own process group, with no deadline.

        The group is the one a cancel reaches, under the same reuse guard; a Job
        that has ended receives nothing.  On Windows it is the standard library's
        ``send_signal`` on the leader, as with ``shellwork.Popen``.
        """

        self._record.send_signal(sig)

    def __getattr__(self, name: str) -> object:
        advice = _POPEN_HABITS.get(name)
        if advice is None:
            # A property that raises AttributeError (``report``) also lands here; looking
            # it up again lets its own message through, and an unknown name gets Python's.
            return object.__getattribute__(self, name)
        raise AttributeError(f"Job 没有 {name}：{advice}", name=name, obj=self)

    def kill(self) -> None:
        """Terminate the task now, with no TERM request and no deadline.

        The third control action. An interrupt is a request the task may ignore,
        a cancel is a promise that it ends on a Supervisor-owned deadline, and
        this is the operator deciding not to wait any longer. No graceful request
        goes out first, so a task already unwinding from a TERM has that cleanup
        cut short by design; that is what the button means rather than a cost of
        its implementation. On a finished Job it ends whoever a cancel or a timeout still
        has to end by its deadline; otherwise it, like a repeated call, does nothing.
        """

        self._record.force_kill()

    def _here(self) -> tuple[object, ...]:
        """Name the page a line written now lands on, and what it can say."""

        return cell_clock.current(), threading.get_ident(), self.done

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
        """Return the lines under the first one on a page no foreground wait wrote to.

        That is a watch's letter, or the Job displayed in another cell (D-033).  Success
        needs only its ending.  A failure is what nearly every reader asks about next,
        so its last lines come along, as do those of a service: where it listens is
        why it was waited for.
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

        if cell_clock.current() is None:
            raise NotImplementedError
        # A watch handing the Job back: that letter is the reader's first sight of the ending.
        from_watch = self._returned
        here = self._here()
        if self._said != here:
            this_cell = self._said is not None and self._said[:2] == here[:2]
            if self._show is None and self.done:
                # The whole output follows, so its last lines are not written before it.
                print(self._describe())
                if this_cell and not self._capture:
                    # A wait in this cell wrote part of it already; only the rest follows.
                    rest, self._written = self._record.read_since(self._written)
                    if rest:
                        print(rest, end="" if rest.endswith("\n") else "\n")
                    self._said, self._shown_whole = here, True
                else:
                    self._said, self._shown_whole = here, self._record.output_end == 0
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
        if self.done and not from_watch:
            self._ending_shown()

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
                line = f"%{record.number} · {outcome} · 耗时 {elapsed}"
                # 两个预估的先验都在这一行上（D-037）；默认的十秒以内就做完的，下一次不用写预估，写了只是噪声。
                if record.elapsed > DEFAULT_DONE_WITHIN:
                    line += f" · 最长安静 {_duration(record.longest_quiet)}"
                return line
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
