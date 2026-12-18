"""Mutable lifecycle facts for one Shellwork Job."""

from __future__ import annotations

import math
import os
import shlex
import signal
import time
from collections.abc import Callable
from enum import Enum, auto
from numbers import Real
from threading import Condition
from typing import TYPE_CHECKING

from shellwork._runtime.output import CHANNELS, Channel, ChannelDecoder, OutputSnapshot
from shellwork._runtime.store import output_store

if TYPE_CHECKING:
    from shellwork._runtime.process import ProcessHandle


# Pieces read back for the last lines of a page; a piece is at most one read of a pipe.
_RECENT_PIECES = 256


class _TaskPhase(Enum):
    RUNNING = auto()
    DRAINING = auto()
    DONE = auto()


def _validate_timeout(
    timeout: float,
    *,
    name: str,
) -> float:
    if isinstance(timeout, bool) or not isinstance(timeout, Real):
        raise TypeError(f"{name} must be a non-negative finite real number")

    normalized = float(timeout)
    if normalized < 0 or not math.isfinite(normalized):
        raise ValueError(f"{name} must be a non-negative finite real number")
    return normalized


class TaskRecord:
    """Own all mutable facts for one accepted process task."""

    __slots__ = (
        "_accepted",
        "_asked_to_stop",
        "_condition",
        "_control_wakeup",
        "_cancel_deadline",
        "_decoders",
        "_finished",
        "_kill_sent",
        "_last_output",
        "_listeners",
        "_log",
        "_longest_gap",
        "_open_channels",
        "_phase",
        "_private_returncode",
        "_process",
        "_supervision_error",
        "_term_sent",
        "_timed_out",
        "args",
        "command",
        "number",
        "timeout",
    )

    def __init__(
        self,
        args: tuple[str, ...],
        *,
        number: int,
        command: str | None = None,
        process: ProcessHandle | None = None,
        control_wakeup: Callable[[], None] | None = None,
        timeout: float | None = None,
    ) -> None:
        if not args:
            raise ValueError("TaskRecord args must not be empty")

        self.args = args
        # The job number and the command text are how a caller finds the Job
        # again once its variable is gone (``jobs["%3"]``, ``jobs["%?dev"]``),
        # so they are fixed at admission like ``args``.  ``run`` passes its
        # script text: the shell and ``-c`` in ``args`` are not what the
        # caller typed and would make every prefix start with ``/bin/bash``.
        self.number = number
        self.command = shlex.join(args) if command is None else command
        # The caller's own limit on the task, written at start (design decision
        # D-028).  The two alarms never stop a task; this one does, because the
        # caller said so before the task began.
        self.timeout = timeout
        self._timed_out = False
        self._condition = Condition()
        # One decoder per pipe owns that pipe's decoding and line endings; the
        # log receives what they publish in the order the Supervisor read it
        # (design decision D-023).  Done needs EOF on every pipe.
        self._decoders: dict[Channel, ChannelDecoder] = {
            channel: ChannelDecoder() for channel in CHANNELS
        }
        self._open_channels: set[Channel] = set(CHANNELS)
        # The log takes its own turns: reading a long output back must not hold
        # this record's lock, which the Supervisor needs to publish more.
        self._log = output_store.open_log()
        self._private_returncode: int | None = None
        self._phase = _TaskPhase.RUNNING
        self._process = process
        self._control_wakeup = control_wakeup
        self._supervision_error: BaseException | None = None
        self._term_sent = False
        self._kill_sent = False
        # terminate() asked it to end without a cancel plan: it counts as stopped by the
        # caller, but its own timeout still applies, since nothing else will stop it.
        self._asked_to_stop = False
        self._cancel_deadline: float | None = None
        self._listeners: list[Callable[[], None]] = []
        # Three monotonic moments behind ``elapsed`` and ``since_output``.  The
        # reader of a Job works step by step and never watches time pass; these
        # are the numbers it judges by: longer than usual, still moving, kill or
        # wait (design decision D-019).  The record is built right after the
        # process is created, so construction is the moment of acceptance.
        self._accepted = time.monotonic()
        self._last_output: float | None = None
        self._finished: float | None = None
        # The longest stretch without output seen so far, start and end included: the
        # cell's quiet alarm counts the same stretches, so this is what the next
        # ``longest_quiet`` is written from (design decision D-037).
        self._longest_gap = 0.0

    @property
    def process(self) -> ProcessHandle:
        process = self._process
        if process is None:
            raise RuntimeError("TaskRecord has no process")
        return process

    @property
    def pid(self) -> int:
        return self.process.pid

    @property
    def done(self) -> bool:
        with self._condition:
            return self._phase is _TaskPhase.DONE

    @property
    def ended_at(self) -> float | None:
        """Return the monotonic moment the task became done, or ``None`` before that."""

        with self._condition:
            return self._finished if self._phase is _TaskPhase.DONE else None

    @property
    def ok(self) -> bool | None:
        with self._condition:
            if self._phase is not _TaskPhase.DONE:
                return None
            # A task may catch TERM and exit with 0; it still did not finish in time.
            return self._private_returncode == 0 and not self._timed_out

    @property
    def timed_out(self) -> bool:
        with self._condition:
            return self._timed_out

    @property
    def returncode(self) -> int | None:
        with self._condition:
            if self._phase is not _TaskPhase.DONE:
                return None
            return self._private_returncode

    @property
    def output(self) -> OutputSnapshot:
        return self._log.read()

    @property
    def stdout(self) -> OutputSnapshot:
        return self._log.read("stdout")

    @property
    def stderr(self) -> OutputSnapshot:
        return self._log.read("stderr")

    def read_since(self, offset: int) -> tuple[str, int]:
        """Return joined output published after ``offset`` plus the next cursor."""

        return self._log.read_since(offset)

    @property
    def output_end(self) -> int:
        """Return the cursor of the output published so far, without reading it."""

        return self._log.end()

    def recent_output(self) -> tuple[str, bool]:
        """Return the latest stretch of joined output, and whether any came before it."""

        first = max(0, self._log.end() - _RECENT_PIECES)
        return self._log.read_since(first)[0], first > 0

    @property
    def last_output_at(self) -> float | None:
        """Return the monotonic moment output last arrived, or ``None``."""

        with self._condition:
            return self._last_output

    def wait_for_news(self, offset: int, timeout: float) -> None:
        """Block until output past ``offset``, completion, failure or ``timeout``.

        The caller rereads every fact afterwards, so returning early on any
        notification is harmless; this only saves it from polling.
        """

        deadline = time.monotonic() + timeout
        with self._condition:
            while (
                self._phase is not _TaskPhase.DONE
                and self._supervision_error is None
                and self._log.end() <= offset
            ):
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return
                self._condition.wait(remaining)

    @property
    def cancel_deadline(self) -> float | None:
        with self._condition:
            return self._cancel_deadline

    @property
    def stopped_by_caller(self) -> bool:
        """Return whether the caller asked it to end, rather than its own ``timeout``."""

        with self._condition:
            return (
                self._term_sent or self._kill_sent or self._asked_to_stop
            ) and not self._timed_out

    @property
    def supervision_failed(self) -> bool:
        with self._condition:
            return self._supervision_error is not None

    @property
    def elapsed(self) -> float:
        with self._condition:
            return self._until() - self._accepted

    @property
    def since_output(self) -> float:
        with self._condition:
            last = self._accepted if self._last_output is None else self._last_output
            return self._until() - last

    @property
    def longest_quiet(self) -> float:
        """Return the longest stretch without output, the current one up to now or the end included."""

        with self._condition:
            last = self._accepted if self._last_output is None else self._last_output
            return max(self._longest_gap, self._until() - last)

    def append_output(self, channel: Channel, data: bytes) -> None:
        with self._condition:
            if data:
                now = time.monotonic()
                last = self._accepted if self._last_output is None else self._last_output
                self._longest_gap = max(self._longest_gap, now - last)
                self._last_output = now
            self._log.add(channel, self._decoders[channel].append(data))
            self._condition.notify_all()
        self._notify_listeners()

    def mark_output_eof(self, channel: Channel) -> None:
        with self._condition:
            if channel in self._open_channels:
                self._log.add(channel, self._decoders[channel].finalize())
                self._open_channels.discard(channel)
                self._advance_phase()
                self._condition.notify_all()
        self._notify_listeners()

    def mark_process_exit(self, returncode: int) -> None:
        if isinstance(returncode, bool) or not isinstance(returncode, int):
            raise TypeError("returncode must be int")

        with self._condition:
            if self._private_returncode is not None:
                if self._private_returncode != returncode:
                    raise RuntimeError("process returncode cannot change after observation")
                return

            self._private_returncode = returncode
            self._advance_phase()
            self._condition.notify_all()
        self._notify_listeners()

    def settled(self) -> bool:
        """Return whether the task is done, raising if supervision has failed."""

        with self._condition:
            self._raise_if_supervision_failed()
            return self._phase is _TaskPhase.DONE

    def add_listener(self, listener: Callable[[], None]) -> None:
        """Call ``listener`` from the publishing thread after every new fact.

        New output, output EOF, leader exit and supervision failure each call
        it once, after the lock is released.  It runs on the Supervisor thread,
        so it must return quickly and must not raise: an exception there would
        end supervision for every Job.  Observers on an event loop hand the
        wakeup over with ``call_soon_threadsafe`` and reread the facts there.
        """

        with self._condition:
            self._listeners.append(listener)

    def remove_listener(self, listener: Callable[[], None]) -> None:
        with self._condition:
            self._listeners.remove(listener)

    def request_cancel(self, grace: float = 3.0) -> None:
        normalized = _validate_timeout(grace, name="grace")
        now = time.monotonic()

        with self._condition:
            if self._phase is _TaskPhase.DONE:
                return

            send_term = not self._term_sent
            self._term_sent = True
            deadline = now + normalized
            if self._cancel_deadline is None or deadline < self._cancel_deadline:
                self._cancel_deadline = deadline
            wakeup = self._control_wakeup

        if send_term:
            self.process.request_termination()
        if wakeup is not None:
            wakeup()

    def request_termination(self) -> None:
        """Send the graceful termination request, with no deadline and no escalation.

        ``subprocess.Popen.terminate`` means exactly this; :meth:`request_cancel`
        adds the promise that the task ends.  The task counts as stopped by the
        caller, as after a cancel, and its own ``timeout`` still applies: nothing
        else will stop a task that ignores the request.  Repeating the call repeats the request.  On
        Windows, as with ``shellwork.Popen``, the standard meaning is to end the
        process outright, so the whole Job Object is ended.
        """

        if os.name == "nt":
            self.force_kill()
            return
        with self._condition:
            if self._phase is _TaskPhase.DONE:
                return
            self._asked_to_stop = True
        self.process.request_termination()

    def send_signal(self, signal_number: int) -> None:
        """Send ``signal_number`` with no deadline: to the whole group on POSIX.

        On Windows it is the standard library's ``send_signal`` on the leader, as
        with ``shellwork.Popen``.  A task that has ended receives nothing.
        """

        with self._condition:
            if self._phase is _TaskPhase.DONE:
                return
        if os.name != "nt":
            self.process.signal(signal_number)
        elif signal_number == signal.SIGTERM:
            # The standard Popen.send_signal turns SIGTERM into terminate(); shellwork.Popen
            # overrides that to end the whole Job Object, and so does a Job.
            self.request_termination()
        else:
            self.process.popen.send_signal(signal_number)

    def stop_if_overdue(self, now: float) -> None:
        """Stop the task once it has run past its own ``timeout``.

        A stop the caller already requested keeps its own reason: the ending
        then reports the signal, not a timeout that changed nothing.
        """

        with self._condition:
            if (
                self.timeout is None
                or now < self._accepted + self.timeout
                or self._phase is _TaskPhase.DONE
                or self._term_sent
                or self._kill_sent
            ):
                return
            self._timed_out = True
        self.request_cancel()

    def request_interrupt(self) -> None:
        """Submit one interrupt request without establishing any deadline.

        ``_cancel_deadline`` belongs to :meth:`request_cancel` alone.  An
        interrupt is a request the task may decline or ignore, so there is no
        escalation this record could justify and no deadline to record; the
        Supervisor is not woken because it only recomputes its select timeout
        when a deadline appears or tightens.  Repeating the call repeats the
        signal, exactly like an operator pressing Ctrl-C twice.
        """

        with self._condition:
            if self._phase is _TaskPhase.DONE:
                return

        self.process.request_interruption()

    def claim_kill_if_due(self, now: float) -> bool:
        with self._condition:
            deadline = self._cancel_deadline
            if (
                self._phase is _TaskPhase.DONE
                or deadline is None
                or now < deadline
                or self._kill_sent
            ):
                return False

            self._kill_sent = True
            return True

    def force_kill(self) -> None:
        with self._condition:
            if self._phase is _TaskPhase.DONE or self._kill_sent:
                return
            self._kill_sent = True
            wakeup = self._control_wakeup

        self.process.force_termination()
        if wakeup is not None:
            wakeup()

    def mark_supervision_failed(self, error: BaseException) -> None:
        with self._condition:
            if self._supervision_error is None:
                self._supervision_error = error
            # Nothing more will be observed for this task, so its time stops here.
            if self._finished is None:
                self._finished = time.monotonic()
            self._condition.notify_all()
        self._notify_listeners()

    def _notify_listeners(self) -> None:
        # Snapshot under the lock, call outside it: a listener reaches into
        # another thread's event loop, and holding this record's lock meanwhile
        # would make every reader of the record wait on that loop.
        with self._condition:
            listeners = tuple(self._listeners)
        for listener in listeners:
            listener()

    def _advance_phase(self) -> None:
        if self._private_returncode is not None and not self._open_channels:
            self._phase = _TaskPhase.DONE
            self._cancel_deadline = None
            if self._finished is None:
                self._finished = time.monotonic()
        elif self._private_returncode is not None:
            self._phase = _TaskPhase.DRAINING

    def _until(self) -> float:
        return time.monotonic() if self._finished is None else self._finished

    def _raise_if_supervision_failed(self) -> None:
        error = self._supervision_error
        if error is not None:
            raise RuntimeError("Shellwork supervision failed") from error
