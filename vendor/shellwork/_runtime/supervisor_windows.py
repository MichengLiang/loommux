"""Windows background output, process, and cancellation supervisor.

Windows anonymous pipes cannot participate in the Unix selector model used by
the POSIX sibling.  This backend gives each pipe of an accepted Job (stdout and
stderr) one daemon reader thread, gives a Job with input one daemon writer
thread for its stdin, and keeps one session-level thread for process polling
and cancellation deadlines.  The split preserves the same TaskRecord
publication rules without pretending that Windows pipe handles are file
descriptors suitable for ``selectors``.
"""

from __future__ import annotations

import errno
import time
from collections import deque
from collections.abc import Callable
from threading import Event, Lock, Thread
from typing import Protocol, cast

from shellwork._runtime.output import CHANNELS, Channel
from shellwork._runtime.stragglers import Stragglers
from shellwork._runtime.task import TaskRecord

_READ_SIZE = 64 * 1024
_PROCESS_OBSERVATION_INTERVAL = 0.05


class _ReadablePipe(Protocol):
    """The one buffered-pipe operation Windows needs for live snapshots."""

    def read1(self, size: int, /) -> bytes: ...


class Supervisor:
    """Advance Windows output and process facts for one interpreter Session."""

    __slots__ = (
        "_command_lock",
        "_failed",
        "_pending",
        "_readers",
        "_resources_closed",
        "_stop_requested",
        "_stragglers",
        "_task_finished",
        "_tasks",
        "_thread",
        "_wake_event",
        "_writers",
    )

    def __init__(
        self,
        *,
        task_finished: Callable[[TaskRecord], None],
        failed: Callable[[BaseException], None],
    ) -> None:
        self._command_lock = Lock()
        self._pending: deque[tuple[TaskRecord, bytes | None]] = deque()
        self._tasks: set[TaskRecord] = set()
        self._readers: dict[tuple[TaskRecord, Channel], Thread] = {}
        self._writers: dict[TaskRecord, Thread] = {}
        self._task_finished = task_finished
        self._stragglers = Stragglers(self._let_go)
        self._failed = failed
        self._stop_requested = False
        self._resources_closed = Event()
        self._wake_event = Event()
        self._thread = Thread(
            target=self._run_guarded,
            name="shellwork-supervisor",
            daemon=True,
        )

    def start(self) -> None:
        self._thread.start()

    def abort_unstarted(self) -> None:
        """Release the event state when thread creation fails."""

        self._resources_closed.set()

    def submit(self, record: TaskRecord, input_data: bytes | None = None) -> None:
        with self._command_lock:
            self._pending.append((record, input_data))
        self._wake_event.set()

    def wake(self) -> None:
        self._wake_event.set()

    def stop(self) -> None:
        with self._command_lock:
            self._stop_requested = True
        self._wake_event.set()

    def join(self, timeout: float) -> bool:
        self._thread.join(timeout)
        return not self._thread.is_alive()

    @property
    def resources_closed(self) -> bool:
        return self._resources_closed.is_set()

    def _run_guarded(self) -> None:
        try:
            self._run()
        except BaseException as error:
            self._report_failure(error)
        finally:
            try:
                self._close_resources()
            except BaseException as error:
                self._report_failure(error)
            finally:
                self._resources_closed.set()

    def _run(self) -> None:
        while True:
            self._accept_pending()
            with self._command_lock:
                if self._stop_requested:
                    return

            self._wake_event.wait(self._select_timeout())
            self._wake_event.clear()
            self._observe_processes()
            self._advance_cancellations()

    def _accept_pending(self) -> None:
        with self._command_lock:
            pending = list(self._pending)
            self._pending.clear()

        for record, input_data in pending:
            self._tasks.add(record)
            for channel in CHANNELS:
                reader = Thread(
                    target=self._read_output_guarded,
                    args=(record, channel),
                    name=f"shellwork-{channel}-{record.process.pid}",
                    daemon=True,
                )
                self._readers[record, channel] = reader
                try:
                    reader.start()
                except BaseException:
                    self._readers.pop((record, channel), None)
                    self._tasks.discard(record)
                    raise
            if input_data is not None:
                writer = Thread(
                    target=self._write_input_guarded,
                    args=(record, input_data),
                    name=f"shellwork-stdin-{record.process.pid}",
                    daemon=True,
                )
                self._writers[record] = writer
                writer.start()

    def _read_output_guarded(self, record: TaskRecord, channel: Channel) -> None:
        try:
            self._read_output(record, channel)
        except (OSError, ValueError) as error:
            if not self._stopping():
                self._report_failure(error)
        except BaseException as error:
            self._report_failure(error)

    def _read_output(self, record: TaskRecord, channel: Channel) -> None:
        readable = cast(_ReadablePipe, cast(object, record.process.pipe(channel)))
        while True:
            # ``BufferedReader.read(n)`` may wait for the requested amount on
            # Windows anonymous pipes.  A long-lived development server would
            # therefore hide already-written output until EOF.  ``read1``
            # performs one underlying pipe read and publishes available bytes
            # immediately, matching the incremental snapshot contract.
            data = readable.read1(_READ_SIZE)
            if not data:
                record.process.close_pipe(channel)
                record.mark_output_eof(channel)
                return
            record.append_output(channel, data)

    def _write_input_guarded(self, record: TaskRecord, data: bytes) -> None:
        try:
            self._write_input(record, data)
        except (OSError, ValueError) as error:
            if not self._stopping():
                self._report_failure(error)
        except BaseException as error:
            self._report_failure(error)

    def _write_input(self, record: TaskRecord, data: bytes) -> None:
        """Write all of ``data`` to stdin and close it, absorbing an early close.

        The blocking write cannot be interrupted from another thread, so DONE
        does not wait for this thread: a descendant that holds stdin unread
        keeps it in the write until that descendant exits or is ended with the
        tree (design decision D-027).
        """

        stdin = record.process.stdin
        if stdin is None:
            return
        try:
            stdin.write(data)
            stdin.close()
        except BrokenPipeError:
            pass
        except OSError as error:
            # Windows reports a pipe whose reader has gone as EINVAL rather
            # than EPIPE; ``subprocess.Popen.communicate`` absorbs it the same way.
            if error.errno != errno.EINVAL:
                raise
        finally:
            record.process.close_stdin()

    def _observe_processes(self) -> None:
        for record in list(self._tasks):
            returncode = record.process.poll()
            if returncode is not None:
                record.mark_process_exit(returncode)
            if record.done:
                self._tasks.discard(record)
                self._stragglers.take(record)

    def _select_timeout(self) -> float:
        deadlines = [
            deadline
            for record in (*self._tasks, *self._stragglers)
            if (deadline := record.cancel_deadline) is not None
        ]
        if not deadlines:
            return _PROCESS_OBSERVATION_INTERVAL
        return max(
            0.0,
            min(
                _PROCESS_OBSERVATION_INTERVAL,
                min(deadlines) - time.monotonic(),
            ),
        )

    def _advance_cancellations(self) -> None:
        now = time.monotonic()
        for record in list(self._tasks):
            record.stop_if_overdue(now)
            record.kill_if_due(now)
        self._stragglers.advance(now)

    def _let_go(self, record: TaskRecord) -> None:
        record.process.close()
        self._task_finished(record)

    def _close_resources(self) -> None:
        records = list(self._tasks)
        for record in records:
            # Whatever is still here never finished: nobody will be left to stop it.
            record.process.force_termination()
            try:
                record.process.close_pipes()
            except OSError:
                pass
            record.process.close()
        self._tasks.clear()
        self._stragglers.clear()
        for reader in list(self._readers.values()):
            if reader is not self._thread:
                reader.join(0.25)
        self._readers.clear()
        for writer in list(self._writers.values()):
            writer.join(0.25)
        self._writers.clear()

    def _stopping(self) -> bool:
        with self._command_lock:
            return self._stop_requested

    def _report_failure(self, error: BaseException) -> None:
        try:
            self._failed(error)
        except BaseException:
            # Supervisor failures have a separate Session error channel; a
            # second failure must not leak an unowned traceback from a daemon
            # thread during interpreter shutdown.
            pass


__all__ = ["Supervisor"]
