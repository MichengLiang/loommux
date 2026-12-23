"""POSIX subprocess creation and process-group control boundary."""

from __future__ import annotations

import os
import signal
import subprocess
from typing import IO, Any

from shellwork._runtime.leader import Leader
from shellwork._runtime.output import CHANNELS, Channel

# What ``Popen`` is given.  Never a str: here that would be the name of a program.
type Launch = tuple[str, ...]


class ProcessTree[L: Leader]:
    """The whole process group of one leader: what a Job and a ``Popen`` are stopped by.

    ``start_new_session`` makes the leader head a session and a process group
    of its own, so ``pid`` is also the group's number and the session's.
    """

    __slots__ = ("pid", "popen")

    def __init__(self, popen: L, pid: int) -> None:
        # killpg(0) is the caller's own group and killpg(1) becomes kill(-1), every process the caller may
        # signal.  No leader Shellwork starts has either number; one in a tree is a mistake that must stop
        # here rather than reach the whole session (design decision D-034).
        if pid <= 1:
            raise ValueError(f"process number {pid} names no single process group to signal")
        self.popen = popen
        self.pid = pid

    def alive(self) -> bool:
        """Return whether the leader or any ordinary descendant is still there."""

        # Signal 0 delivers nothing: it only asks whether a signal would land in this group.
        try:
            return self.signal(0)
        except PermissionError:
            # A member runs as another user (a setuid program such as sudo): it is still there.
            return True

    def close(self) -> None:
        """Release backend-owned process resources; POSIX holds none."""

    def request_termination(self) -> bool:
        """Request graceful termination of the original POSIX process group."""

        return self.signal(signal.SIGTERM)

    def request_interruption(self) -> bool:
        """Send SIGINT to the original POSIX process group.

        The signal carries no deadline of its own: an interrupted task may catch
        it, report, and keep running, so escalation stays a separate caller
        decision rather than a timer hidden in this backend.
        """

        return self.signal(signal.SIGINT)

    def force_termination(self) -> bool:
        """Force termination of the original POSIX process group."""

        return self.signal(signal.SIGKILL)

    def signal(self, signal_number: int) -> bool:
        """Signal this Job's process group, only while its number is still this group's.

        The only ``os.killpg`` in Shellwork: interrupts, termination requests,
        kills, the deadline's kill and interpreter shutdown all pass here, so
        they share one reuse guard.  A group that has vanished receives nothing.
        """

        if not self._number_is_ours():
            return False
        try:
            os.killpg(self.pid, signal_number)
        except ProcessLookupError:
            return False
        return True

    def _number_is_ours(self) -> bool:
        """Whether the group's number still names this group (design decision D-034).

        Shellwork is the leader's parent, and the leader's own ``Popen`` knows
        whether it has been reaped (polling first, as ``Popen.send_signal``
        does since bpo-38630).  Until then the leader holds the number.  Once
        reaped, Linux does not hand the number out again while any process of
        the group remains: if it now names a live task (a thread's ID counts),
        the group emptied long ago and the number is someone else's.  If it
        names no task, only members left behind can be holding it.

        Not covered: the microseconds between this check and the signal, and a
        group that emptied and whose number went to a new leader that built a
        group and exited before the next check.  Both need the PID space to
        wrap around first.
        """

        if self.popen.poll() is None:
            return True
        try:
            os.kill(self.pid, 0)
        except ProcessLookupError:
            return True
        except PermissionError:
            return False
        return False


class ProcessHandle(ProcessTree[subprocess.Popen[bytes]]):
    """Own the standard-library process object, its output pipes and stdin writer."""

    __slots__ = ("stderr", "stdin", "stdout")

    def __init__(
        self,
        popen: subprocess.Popen[bytes],
        stdout: IO[bytes],
        stderr: IO[bytes],
        stdin: IO[bytes] | None = None,
    ) -> None:
        super().__init__(popen, popen.pid)
        self.stdout = stdout
        self.stderr = stderr
        # Present only when the task was given input; otherwise stdin is the
        # null device and there is nothing to write or close.
        self.stdin = stdin

    def pipe(self, channel: Channel) -> IO[bytes]:
        return self.stdout if channel == "stdout" else self.stderr

    def poll(self) -> int | None:
        return self.popen.poll()

    def close_pipe(self, channel: Channel) -> None:
        self.pipe(channel).close()

    def close_stdin(self) -> None:
        if self.stdin is not None:
            self.stdin.close()

    def close_pipes(self) -> None:
        for channel in CHANNELS:
            self.close_pipe(channel)
        self.close_stdin()

    def abort_unaccepted(self) -> None:
        """Best-effort cleanup when admission fails after Popen succeeds."""

        try:
            self.force_termination()
        except OSError:
            pass
        try:
            self.popen.wait(timeout=0.5)
        except subprocess.TimeoutExpired:
            self.popen.kill()
            self.popen.wait()
        self.close_pipes()


def own_tree(options: dict[str, Any]) -> None:
    """Make ``Popen`` options put the leader in a process group of its own."""

    if options.get("process_group") is not None or not options.get("start_new_session", True):
        raise ValueError(
            "shellwork.Popen 总在自己的进程组里，整组停靠它；要留在当前进程组，用 subprocess.Popen"
        )
    options["start_new_session"] = True


def create_process(
    launch: Launch,
    *,
    cwd: str,
    env: dict[str, str],
    feeds_input: bool = False,
) -> ProcessHandle:
    """Create one leader in its own POSIX session with nonblocking pipes.

    Standard input is a nonblocking pipe when the task has input to write and
    the null device otherwise, so a task never reads the interpreter's own
    stdin, whatever the host connected it to (design decision D-027).
    """

    popen = subprocess.Popen(
        launch,
        cwd=cwd,
        env=env,
        stdin=subprocess.PIPE if feeds_input else subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=False,
        start_new_session=True,
        close_fds=True,
    )
    stdout = popen.stdout
    stderr = popen.stderr
    if stdout is None or stderr is None:
        # PIPE makes this unreachable under the documented subprocess
        # contract. Failing here is preferable to admitting an undrainable task.
        popen.kill()
        popen.wait()
        raise RuntimeError("subprocess output pipes were not created")

    os.set_blocking(stdout.fileno(), False)
    os.set_blocking(stderr.fileno(), False)
    stdin = popen.stdin
    if stdin is not None:
        os.set_blocking(stdin.fileno(), False)
    return ProcessHandle(popen, stdout, stderr, stdin)


__all__ = ["Launch", "ProcessHandle", "ProcessTree", "create_process", "own_tree"]
