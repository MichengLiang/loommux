"""POSIX subprocess creation and process-group control boundary."""

from __future__ import annotations

import os
import signal
import subprocess
from pathlib import Path
from typing import IO, Any

from shellwork._runtime.leader import Leader
from shellwork._runtime.output import CHANNELS, Channel


class ProcessTree[L: Leader]:
    """The whole process group of one leader: what a Job and a ``Popen`` are stopped by."""

    __slots__ = ("pgid", "pid", "popen", "session_id")

    def __init__(self, popen: L, pid: int) -> None:
        self.popen = popen
        self.pid = pid
        # start_new_session makes the leader PID both the session ID and PGID.
        # Saving that creation fact avoids a racy lookup after a short process exits.
        self.session_id = pid
        self.pgid = pid

    def alive(self) -> bool:
        """Return whether the leader or any ordinary descendant is still there."""

        return self.popen.poll() is None or _process_group_belongs_to_session(
            pid=self.pid, pgid=self.pgid, session_id=self.session_id
        )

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
        """Signal the creation-time process group only while it still belongs here.

        Every outbound signal shares one reuse guard.  Once the original Job ends
        the host may hand the same numeric PGID to an unrelated group, and a
        signal aimed at a bare number would hit a stranger; the session witness
        in ``_process_group_belongs_to_session`` is what makes the number mean
        this Job's group rather than whatever inherited it.
        """

        if not _process_group_belongs_to_session(
            pid=self.pid,
            pgid=self.pgid,
            session_id=self.session_id,
        ):
            return False

        try:
            os.killpg(self.pgid, signal_number)
        except ProcessLookupError:
            return False
        return True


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
    args: tuple[str, ...],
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
        args,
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


def _process_group_belongs_to_session(
    *,
    pid: int,
    pgid: int,
    session_id: int,
) -> bool:
    """Confirm a numeric PGID still names the Job's original Linux session.

    The leader PID is the cheapest witness while it remains alive. After the
    leader exits, ordinary descendants can keep the process group and output
    pipe alive, so Linux /proc supplies a surviving member as the witness.
    This check prevents an old numeric PGID from being used against an unrelated
    group that appeared after the original Job ended.
    """

    try:
        if os.getpgid(pid) == pgid and os.getsid(pid) == session_id:
            return True
    except ProcessLookupError:
        pass

    proc = Path("/proc")
    try:
        entries = list(proc.iterdir())
    except OSError:
        return False

    for entry in entries:
        if not entry.name.isdigit():
            continue
        try:
            stat = (entry / "stat").read_bytes()
        except OSError:
            continue

        command_end = stat.rfind(b")")
        if command_end < 0:
            continue
        fields = stat[command_end + 2 :].split()
        if len(fields) < 4:
            continue
        try:
            member_pgid = int(fields[2])
            member_session = int(fields[3])
        except ValueError:
            continue
        if member_pgid == pgid and member_session == session_id:
            return True
    return False


__all__ = ["ProcessHandle", "ProcessTree", "create_process", "own_tree"]
