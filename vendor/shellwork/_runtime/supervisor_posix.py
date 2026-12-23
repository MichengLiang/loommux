"""Background output, process, and cancellation supervisor."""

from __future__ import annotations

import os
import selectors
import socket
import time
from collections import deque
from collections.abc import Callable
from threading import Event, Lock, Thread

from shellwork._runtime.output import CHANNELS, Channel
from shellwork._runtime.stragglers import Stragglers
from shellwork._runtime.task import TaskRecord

_READ_SIZE = 64 * 1024
_WRITE_SIZE = 64 * 1024
_PROCESS_OBSERVATION_INTERVAL = 0.05


class _InputWriter:
    """The stdin bytes one Job still has to receive and how far they got."""

    __slots__ = ("data", "fd", "offset", "record")

    def __init__(self, record: TaskRecord, fd: int, data: bytes) -> None:
        self.record = record
        self.fd = fd
        self.data = memoryview(data)
        self.offset = 0


class Supervisor:
    """Advance output and exit facts for every task owned by one Session."""

    __slots__ = (
        "_command_lock",
        "_failed",
        "_pending",
        "_resources_closed",
        "_selector",
        "_stop_requested",
        "_stragglers",
        "_task_finished",
        "_tasks",
        "_tasks_by_fd",
        "_thread",
        "_wakeup_reader",
        "_wakeup_writer",
        "_writers",
    )

    def __init__(
        self,
        *,
        task_finished: Callable[[TaskRecord], None],
        failed: Callable[[BaseException], None],
    ) -> None:
        self._selector = selectors.DefaultSelector()
        self._wakeup_reader, self._wakeup_writer = socket.socketpair()
        self._wakeup_reader.setblocking(False)
        self._wakeup_writer.setblocking(False)
        self._selector.register(self._wakeup_reader, selectors.EVENT_READ, None)
        self._command_lock = Lock()
        self._pending: deque[tuple[TaskRecord, bytes | None]] = deque()
        self._tasks: set[TaskRecord] = set()
        # Each pipe is its own selector key; the key carries which Job and which
        # pipe it belongs to, so one readable fd publishes into one channel.
        self._tasks_by_fd: dict[int, tuple[TaskRecord, Channel]] = {}
        # A writer is its own selector key too.  It lives apart from the read
        # channels: a write ends on completion, on a broken pipe, or when its
        # task is done, none of which publishes anything into the TaskRecord.
        self._writers: dict[TaskRecord, _InputWriter] = {}
        self._task_finished = task_finished
        self._stragglers = Stragglers(self._let_go)
        self._failed = failed
        self._stop_requested = False
        self._resources_closed = Event()
        self._thread = Thread(
            target=self._run_guarded,
            name="shellwork-supervisor",
            daemon=True,
        )

    def start(self) -> None:
        self._thread.start()

    def abort_unstarted(self) -> None:
        """Close selector resources when thread creation fails."""

        self._close_resources()
        self._resources_closed.set()

    def submit(self, record: TaskRecord, input_data: bytes | None = None) -> None:
        with self._command_lock:
            self._pending.append((record, input_data))
        self._wake()

    def wake(self) -> None:
        self._wake()

    def stop(self) -> None:
        with self._command_lock:
            self._stop_requested = True
        self._wake()

    def join(self, timeout: float) -> bool:
        self._thread.join(timeout)
        return not self._thread.is_alive()

    @property
    def resources_closed(self) -> bool:
        return self._resources_closed.is_set()

    def _wake(self) -> None:
        try:
            self._wakeup_writer.send(b"\0")
        except OSError:
            # One unread byte already guarantees that the selector will leave
            # its wait and drain the complete in-memory command queue. A closed
            # writer means shutdown or failure already owns further progress.
            pass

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

            events = self._selector.select(self._select_timeout())
            for key, _mask in events:
                data = key.data
                if data is None:
                    self._drain_wakeup()
                    self._accept_pending()
                elif isinstance(data, _InputWriter):
                    self._write_input(data)
                else:
                    record, channel = data
                    self._drain_output(record, channel)
            self._observe_processes()
            self._advance_cancellations()

    def _drain_wakeup(self) -> None:
        while True:
            try:
                if not self._wakeup_reader.recv(4096):
                    return
            except BlockingIOError:
                return

    def _accept_pending(self) -> None:
        with self._command_lock:
            pending = list(self._pending)
            self._pending.clear()

        for record, input_data in pending:
            self._tasks.add(record)
            for channel in CHANNELS:
                fd = record.process.pipe(channel).fileno()
                self._tasks_by_fd[fd] = (record, channel)
                self._selector.register(fd, selectors.EVENT_READ, (record, channel))
            stdin = record.process.stdin
            if input_data is not None and stdin is not None:
                writer = _InputWriter(record, stdin.fileno(), input_data)
                self._writers[record] = writer
                self._selector.register(writer.fd, selectors.EVENT_WRITE, writer)

    def _drain_output(self, record: TaskRecord, channel: Channel) -> None:
        fd = record.process.pipe(channel).fileno()
        while True:
            try:
                data = os.read(fd, _READ_SIZE)
            except BlockingIOError:
                return

            if data:
                record.append_output(channel, data)
                continue

            self._selector.unregister(fd)
            self._tasks_by_fd.pop(fd, None)
            record.process.close_pipe(channel)
            record.mark_output_eof(channel)
            return

    def _write_input(self, writer: _InputWriter) -> None:
        while writer.offset < len(writer.data):
            try:
                written = os.write(
                    writer.fd, writer.data[writer.offset : writer.offset + _WRITE_SIZE]
                )
            except BlockingIOError:
                return
            except BrokenPipeError:
                # Every reader closed stdin: the command finished with it early.
                # CPython ignores SIGPIPE, so this arrives as an exception; the
                # rest is dropped as a normal result, not a supervision failure.
                break
            writer.offset += written
        self._close_input(writer)

    def _close_input(self, writer: _InputWriter) -> None:
        self._writers.pop(writer.record, None)
        try:
            self._selector.unregister(writer.fd)
        except (KeyError, ValueError):
            pass
        writer.record.process.close_stdin()

    def _observe_processes(self) -> None:
        records = list(self._tasks)
        for record in records:
            returncode = record.process.poll()
            if returncode is not None:
                record.mark_process_exit(returncode)
            if record.done:
                self._tasks.discard(record)
                # The task's end is decided by the leader and the output pipes
                # alone; a descendant holding stdin unread must not keep it
                # going, so whatever is still unwritten is dropped here.
                writer = self._writers.get(record)
                if writer is not None:
                    self._close_input(writer)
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
        errors: list[Exception] = []
        for writer in list(self._writers.values()):
            try:
                self._close_input(writer)
            except OSError as error:
                errors.append(error)
        for fd, (record, channel) in list(self._tasks_by_fd.items()):
            try:
                self._selector.unregister(fd)
            except (KeyError, ValueError):
                pass
            try:
                record.process.close_pipe(channel)
            except OSError as error:
                errors.append(error)
            record.process.close()
        self._tasks_by_fd.clear()
        self._tasks.clear()
        self._stragglers.clear()
        for close in (
            self._selector.close,
            self._wakeup_reader.close,
            self._wakeup_writer.close,
        ):
            try:
                close()
            except OSError as error:
                errors.append(error)
        for error in errors:
            self._report_failure(error)

    def _report_failure(self, error: BaseException) -> None:
        try:
            self._failed(error)
        except BaseException:
            # A background thread has no safe textual error channel. Session
            # cleanup is best effort; suppressing a second failure prevents
            # Python's thread excepthook from leaking a traceback.
            pass
