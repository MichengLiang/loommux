"""Interpreter-local task admission, registration, and shutdown owner."""

from __future__ import annotations

import atexit
import os
import shlex
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from threading import Condition, Lock
from typing import TYPE_CHECKING, Any

from shellwork._runtime import activity, cell_clock, handoff
from shellwork._runtime.engine import native_command
from shellwork._runtime.leader import Leader
from shellwork._runtime.process import Launch, ProcessTree, create_process
from shellwork._runtime.store import output_store
from shellwork._runtime.supervisor import Supervisor
from shellwork._runtime.task import TaskRecord, not_ours_to_end
from shellwork.engine import ExecutionEngine
from shellwork.job import Job
from shellwork.registry import Jobs, jobs

if TYPE_CHECKING:
    from shellwork.popen import Popen

type Opened = Popen[Any]

_SHUTDOWN_GRACE = 0.5
_SHUTDOWN_REAP = 0.5
_SHUTDOWN_JOIN = 0.25
_TREE_POLL = 0.01


class Session:
    """Compose admission, active ownership, registry, and supervision."""

    __slots__ = (
        "_accepting",
        "_admission_lock",
        "_active",
        "_active_condition",
        "_default_engine",
        "_last_number",
        "_opened",
        "_registry",
        "_shutdown_started",
        "_supervision_error",
        "_supervisor",
    )

    def __init__(self, *, registry: Jobs, register_atexit: bool = False) -> None:
        self._registry = registry
        self._default_engine: ExecutionEngine | None = None
        self._own_nothing()
        if register_atexit:
            atexit.register(self.shutdown)

    def _own_nothing(self) -> None:
        self._admission_lock = Lock()
        self._active_condition = Condition()
        self._active: set[TaskRecord] = set()
        self._last_number = 0
        # Popens whose process tree may still be there.  Held here, not only in
        # ``jobs``: a lost variable must not leave a process nobody stops at exit.
        self._opened: list[Opened] = []
        self._supervisor: Supervisor | None = None
        self._accepting = True
        self._shutdown_started = False
        self._supervision_error: BaseException | None = None

    def start_over(self) -> None:
        """In a forked child: own nothing of the parent's and begin anew.

        A child is an interpreter of its own.  It has no Supervisor thread, so a task
        it starts needs a new one; and what it inherited is the parent's to stop, or
        the child's exit would end the tasks the parent is still running.
        """

        self._own_nothing()
        self._registry._start_over()

    def accept(
        self,
        args: tuple[str, ...],
        *,
        cwd: str,
        env: dict[str, str],
        input_data: bytes | None = None,
        timeout: float | None = None,
        command: str | None = None,
    ) -> Job:
        """Create and register a process without an orphan admission window."""

        with self._admission_lock:
            self._require_accepting()

            return self._accept_locked(
                args,
                launch=args,
                command=shlex.join(args) if command is None else command,
                cwd=cwd,
                env=env,
                input_data=input_data,
                timeout=timeout,
            )

    def accept_script(
        self,
        script: str,
        *,
        engine: ExecutionEngine | None,
        cwd: str,
        env: dict[str, str],
        input_data: bytes | None = None,
        timeout: float | None = None,
    ) -> Job:
        """Accept shell source after atomically selecting its session engine."""

        if not isinstance(script, str):
            raise TypeError("script must be str")
        if engine is not None and not isinstance(engine, ExecutionEngine):
            raise TypeError("engine must be an ExecutionEngine or None")

        with self._admission_lock:
            self._require_accepting()
            selected = engine if engine is not None else self._default_engine
            launch: Launch
            if selected is None:
                args, launch = native_command(script)
            else:
                args = launch = selected.argv(script)
            return self._accept_locked(
                args,
                launch=launch,
                command=script,
                cwd=cwd,
                env=env,
                input_data=input_data,
                timeout=timeout,
            )

    def set_default_engine(self, engine: ExecutionEngine | None) -> None:
        """Configure the engine used by future shell-source admissions."""

        if engine is not None and not isinstance(engine, ExecutionEngine):
            raise TypeError("engine must be an ExecutionEngine or None")
        with self._admission_lock:
            self._require_accepting()
            self._default_engine = engine

    @contextmanager
    def admission(self) -> Iterator[Callable[[Opened], None]]:
        """Hold the admission gate while a ``Popen`` creates its process.

        The process is created inside the gate for the same reason a Job's is:
        shutdown closes the gate first, so no process appears behind its back.
        The yielded function takes the created object, numbers it and registers it.
        """

        def admit(opened: Opened) -> None:
            self._last_number += 1
            opened.number = self._last_number
            still: list[Opened] = []
            for earlier in self._opened:
                if earlier._tree.alive():
                    still.append(earlier)
                else:
                    # On Windows a tree holds a Job Object handle until it is closed.
                    earlier._tree.close()
            self._opened = [*still, opened]
            self._registry._append(opened)

        with self._admission_lock:
            self._require_accepting()
            yield admit

    def active_snapshot(self) -> tuple[TaskRecord, ...]:
        with self._active_condition:
            return tuple(self._active)

    def shutdown(
        self,
        *,
        grace: float = _SHUTDOWN_GRACE,
        reap: float = _SHUTDOWN_REAP,
        join: float = _SHUTDOWN_JOIN,
    ) -> None:
        """Stop admission and settle this interpreter's active process groups."""

        with self._admission_lock:
            if self._shutdown_started:
                return
            self._shutdown_started = True
            self._accepting = False

        # One timeline for Jobs and Popens alike: each stage asks all of them first
        # and then waits once, so the total does not grow with their number.
        trees = [opened._tree for opened in self._opened if opened._tree.alive()]
        grace_deadline = time.monotonic() + grace
        for tree in trees:
            with not_ours_to_end():
                tree.request_termination()
        for record in self.active_snapshot():
            remaining = max(0.0, grace_deadline - time.monotonic())
            with not_ours_to_end():
                record.request_cancel(remaining)
        self._wait_for_no_active(grace_deadline)
        _wait_for_trees(trees, grace_deadline)

        for record in self.active_snapshot():
            with not_ours_to_end():
                record.force_kill()
        for tree in trees:
            if tree.alive():
                with not_ours_to_end():
                    tree.force_termination()

        reap_deadline = time.monotonic() + reap
        self._wait_for_no_active(reap_deadline)
        _wait_for_trees(trees, reap_deadline)
        for opened in self._opened:
            opened._tree.close()
        supervisor = self._supervisor
        if supervisor is not None:
            supervisor.stop()
            supervisor.join(join)

    def _require_accepting(self) -> None:
        if self._accepting:
            return
        if self._supervision_error is not None:
            raise RuntimeError("Shellwork supervision has failed") from self._supervision_error
        raise RuntimeError("Shellwork session is shutting down")

    def _ensure_supervisor(self) -> Supervisor:
        supervisor = self._supervisor
        if supervisor is None:
            supervisor = Supervisor(
                task_finished=self._task_finished,
                failed=self._supervisor_failed,
            )
            try:
                supervisor.start()
            except BaseException:
                supervisor.abort_unstarted()
                raise
            self._supervisor = supervisor
        return supervisor

    def _accept_locked(
        self,
        args: tuple[str, ...],
        *,
        launch: Launch,
        command: str,
        cwd: str,
        env: dict[str, str],
        input_data: bytes | None,
        timeout: float | None,
    ) -> Job:
        """Create and register a process while the admission lock is held."""

        process = create_process(launch, cwd=cwd, env=env, feeds_input=input_data is not None)
        try:
            supervisor = self._ensure_supervisor()
        except BaseException:
            process.abort_unaccepted()
            raise
        # Numbered only once the process exists, so a creation failure leaves
        # no gap; numbers are never reused, even after ``jobs`` forgets a Job.
        self._last_number += 1
        record = TaskRecord(
            args,
            number=self._last_number,
            command=command,
            process=process,
            control_wakeup=supervisor.wake,
            timeout=timeout,
        )
        job = Job._from_record(record)
        with self._active_condition:
            self._active.add(record)
        # The bytes go to the Supervisor, not onto the record: the record stays
        # in ``jobs`` long after the data has been written (design D-027).
        supervisor.submit(record, input_data)
        self._registry._append(job)
        return job

    def _task_finished(self, record: TaskRecord) -> None:
        with self._active_condition:
            self._active.discard(record)
            self._active_condition.notify_all()

    def _supervisor_failed(self, error: BaseException) -> None:
        with self._admission_lock:
            self._accepting = False
            if self._supervision_error is None:
                self._supervision_error = error

        records = self.active_snapshot()
        for record in records:
            # A done task keeps its facts; it is still here only for the rest of its group.
            if not record.done:
                record.mark_supervision_failed(error)
        for record in records:
            try:
                record.force_kill()
            except (OSError, RuntimeError, ValueError):
                pass
            try:
                record.process.close_pipes()
            except OSError:
                pass

    def _wait_for_no_active(self, deadline: float) -> bool:
        with self._active_condition:
            while self._active:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return False
                self._active_condition.wait(remaining)
            return True


def _wait_for_trees(trees: list[ProcessTree[Leader]], deadline: float) -> None:
    while any(tree.alive() for tree in trees) and time.monotonic() < deadline:
        time.sleep(_TREE_POLL)


_default_session = Session(registry=jobs, register_atexit=True)


def _start_over_in_child() -> None:
    cell_clock.clear()
    activity.start_over()
    handoff.start_over()
    output_store.start_over()
    _default_session.start_over()


# Windows has no fork.
if hasattr(os, "register_at_fork"):
    os.register_at_fork(after_in_child=_start_over_in_child)


def get_default_session() -> Session:
    return _default_session
