"""Windows subprocess creation and process-tree control boundary.

Windows does not provide the POSIX session and process-group contract used by
the sibling backend.  This module therefore owns the Windows-native boundary:
each accepted leader is placed in a Job Object when the host permits it, and
the Job Object becomes the control unit for ordinary descendants.

The Job Object is deliberately best effort at admission.  A Python process
may already belong to an externally managed Job Object, or a host policy may
deny nested assignment.  Shellwork still preserves the caller's ability to
run and observe the leader in that case; cancellation falls back to the
leader's standard-library termination operation rather than pretending that a
tree was controlled.
"""

from __future__ import annotations

import ctypes
import signal
import subprocess
from ctypes import wintypes
from typing import IO, Any

from shellwork._runtime.leader import Leader
from shellwork._runtime.output import CHANNELS, Channel

_PROCESS_TERMINATE = 0x0001
_PROCESS_SET_QUOTA = 0x0100
_JOB_OBJECT_BASIC_ACCOUNTING_INFORMATION = 1
_JOB_OBJECT_EXTENDED_LIMIT_INFORMATION = 9
_JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x00002000
_CTRL_BREAK_EVENT = getattr(signal, "CTRL_BREAK_EVENT", 1)


def _handle_value(handle: wintypes.HANDLE) -> int:
    """Normalize ctypes handle results for the small internal handle record."""

    value = getattr(handle, "value", handle)
    if value is None:
        return 0
    return int(value)


class _JobObjectBasicLimitInformation(ctypes.Structure):
    _fields_ = [
        ("PerProcessUserTimeLimit", ctypes.c_longlong),
        ("PerJobUserTimeLimit", ctypes.c_longlong),
        ("LimitFlags", wintypes.DWORD),
        ("MinimumWorkingSetSize", ctypes.c_size_t),
        ("MaximumWorkingSetSize", ctypes.c_size_t),
        ("ActiveProcessLimit", wintypes.DWORD),
        ("Affinity", ctypes.c_size_t),
        ("PriorityClass", wintypes.DWORD),
        ("SchedulingClass", wintypes.DWORD),
    ]


class _IoCounters(ctypes.Structure):
    _fields_ = [
        ("ReadOperationCount", ctypes.c_ulonglong),
        ("WriteOperationCount", ctypes.c_ulonglong),
        ("OtherOperationCount", ctypes.c_ulonglong),
        ("ReadTransferCount", ctypes.c_ulonglong),
        ("WriteTransferCount", ctypes.c_ulonglong),
        ("OtherTransferCount", ctypes.c_ulonglong),
    ]


class _JobObjectExtendedLimitInformation(ctypes.Structure):
    _fields_ = [
        ("BasicLimitInformation", _JobObjectBasicLimitInformation),
        ("IoInfo", _IoCounters),
        ("ProcessMemoryLimit", ctypes.c_size_t),
        ("JobMemoryLimit", ctypes.c_size_t),
        ("PeakProcessMemoryUsed", ctypes.c_size_t),
        ("PeakJobMemoryUsed", ctypes.c_size_t),
    ]


class _JobObjectBasicAccountingInformation(ctypes.Structure):
    _fields_ = [
        ("TotalUserTime", ctypes.c_longlong),
        ("TotalKernelTime", ctypes.c_longlong),
        ("ThisPeriodTotalUserTime", ctypes.c_longlong),
        ("ThisPeriodTotalKernelTime", ctypes.c_longlong),
        ("TotalPageFaultCount", wintypes.DWORD),
        ("TotalProcesses", wintypes.DWORD),
        ("ActiveProcesses", wintypes.DWORD),
        ("TotalTerminatedProcesses", wintypes.DWORD),
    ]


class _WindowsApi:
    """Own the small Win32 API surface needed by one Shellwork process."""

    __slots__ = (
        "_assign_process_to_job_object",
        "_close_handle",
        "_create_job_object",
        "_open_process",
        "_query_information_job_object",
        "_set_information_job_object",
        "_terminate_job_object",
    )

    def __init__(self) -> None:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

        self._create_job_object = kernel32.CreateJobObjectW
        self._create_job_object.argtypes = [wintypes.LPVOID, wintypes.LPCWSTR]
        self._create_job_object.restype = wintypes.HANDLE

        self._set_information_job_object = kernel32.SetInformationJobObject
        self._set_information_job_object.argtypes = [
            wintypes.HANDLE,
            wintypes.INT,
            wintypes.LPVOID,
            wintypes.DWORD,
        ]
        self._set_information_job_object.restype = wintypes.BOOL

        self._query_information_job_object = kernel32.QueryInformationJobObject
        self._query_information_job_object.argtypes = [
            wintypes.HANDLE,
            wintypes.INT,
            wintypes.LPVOID,
            wintypes.DWORD,
            wintypes.LPDWORD,
        ]
        self._query_information_job_object.restype = wintypes.BOOL

        self._assign_process_to_job_object = kernel32.AssignProcessToJobObject
        self._assign_process_to_job_object.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        self._assign_process_to_job_object.restype = wintypes.BOOL

        self._terminate_job_object = kernel32.TerminateJobObject
        self._terminate_job_object.argtypes = [wintypes.HANDLE, wintypes.UINT]
        self._terminate_job_object.restype = wintypes.BOOL

        self._open_process = kernel32.OpenProcess
        self._open_process.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        self._open_process.restype = wintypes.HANDLE

        self._close_handle = kernel32.CloseHandle
        self._close_handle.argtypes = [wintypes.HANDLE]
        self._close_handle.restype = wintypes.BOOL

    def create_job(self) -> int | None:
        """Create a kill-on-close Job Object, or return ``None`` on denial."""

        handle = self._create_job_object(None, None)
        if not handle:
            return None

        limits = _JobObjectExtendedLimitInformation()
        limits.BasicLimitInformation.LimitFlags = _JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        configured = self._set_information_job_object(
            handle,
            _JOB_OBJECT_EXTENDED_LIMIT_INFORMATION,
            ctypes.byref(limits),
            ctypes.sizeof(limits),
        )
        if not configured:
            self.close_handle(handle)
            return None
        return _handle_value(handle)

    def assign_process(self, job_handle: int, pid: int) -> bool:
        """Assign a leader to a Job Object using only required process rights."""

        process_handle = self._open_process(
            _PROCESS_TERMINATE | _PROCESS_SET_QUOTA,
            False,
            pid,
        )
        if not process_handle:
            return False
        try:
            return bool(self._assign_process_to_job_object(job_handle, process_handle))
        finally:
            self.close_handle(process_handle)

    def terminate_job(self, job_handle: int, exit_code: int) -> bool:
        """Terminate every process currently associated with a Job Object."""

        return bool(self._terminate_job_object(job_handle, exit_code))

    def active_processes(self, job_handle: int) -> int:
        """Return how many processes a Job Object still holds; 0 when it cannot say."""

        counts = _JobObjectBasicAccountingInformation()
        answered = self._query_information_job_object(
            job_handle,
            _JOB_OBJECT_BASIC_ACCOUNTING_INFORMATION,
            ctypes.byref(counts),
            ctypes.sizeof(counts),
            None,
        )
        return int(counts.ActiveProcesses) if answered else 0

    def close_handle(self, handle: int) -> None:
        """Close one Win32 handle and tolerate an already-closed race."""

        self._close_handle(handle)


class ProcessTree[L: Leader]:
    """One leader and, when the host permits, the Job Object holding its descendants."""

    __slots__ = ("_api", "_job_handle", "pid", "popen")

    def __init__(
        self,
        popen: L,
        pid: int,
        *,
        api: _WindowsApi | None = None,
        job_handle: int | None = None,
    ) -> None:
        """Take over a Job Object the leader is already in, or place the leader in a new one."""

        self.popen = popen
        self.pid = pid
        if api is None:
            api = _WindowsApi()
            job_handle = api.create_job()
            if job_handle is not None and not api.assign_process(job_handle, pid):
                api.close_handle(job_handle)
                job_handle = None
        self._api = api
        self._job_handle = job_handle

    @property
    def tree_controlled(self) -> bool:
        """Return whether ordinary descendants belong to our Job Object."""

        return self._job_handle is not None

    def alive(self) -> bool:
        """Return whether the leader or any ordinary descendant is still there."""

        if self.popen.poll() is None:
            return True
        job_handle = self._job_handle
        return job_handle is not None and self._api.active_processes(job_handle) > 0

    def request_termination(self) -> bool:
        """Request graceful termination using a Windows console control event.

        The event is unavailable to GUI, detached, or no-console processes, so
        this method immediately falls back to forced termination.  The caller
        therefore never waits through a grace period for a soft control request
        that Windows did not actually accept.
        """

        try:
            self.popen.send_signal(_CTRL_BREAK_EVENT)
        except (OSError, ValueError):
            return self.force_termination()
        return True

    def request_interruption(self) -> bool:
        """Deliver the Windows console interrupt event, with no kill fallback.

        Windows has no separate SIGINT channel into a process group.  A
        ``CTRL_C_EVENT`` aimed at a nonzero group id succeeds at the API level
        and is then never received by the group (``GenerateConsoleCtrlEvent``),
        which is precisely the shape this backend must not fake: the interruption
        would look delivered while the task kept running untouched.  The
        available console interrupt is ``CTRL_BREAK_EVENT`` -- the same event the
        graceful cancellation request sends -- and it always invokes handler
        functions.  So on Windows an interruption is indistinguishable from the
        first ``cancel()`` phase except that it never escalates to a kill.

        GUI, detached, and no-console children have no console to receive the
        event.  Returning ``False`` reports that nothing was delivered; upgrading
        to forced termination here would silently turn "interrupt" into "kill".
        """

        try:
            self.popen.send_signal(_CTRL_BREAK_EVENT)
        except (OSError, ValueError):
            return False
        return True

    def force_termination(self) -> bool:
        """Terminate the Job Object or leader using Windows-native controls."""

        job_handle = self._job_handle
        if job_handle is not None and self._api.terminate_job(job_handle, 1):
            return True
        if self.popen.poll() is not None:
            return False
        self.popen.terminate()
        return True

    def close(self) -> None:
        """Release the Job Object after process and output settlement."""

        job_handle = self._job_handle
        if job_handle is None:
            return
        self._job_handle = None
        self._api.close_handle(job_handle)


class ProcessHandle(ProcessTree[subprocess.Popen[bytes]]):
    """Own one Windows process, its pipes, and optional Job Object."""

    __slots__ = ("_closed_pipes", "stderr", "stdin", "stdout")

    def __init__(
        self,
        popen: subprocess.Popen[bytes],
        stdout: IO[bytes],
        stderr: IO[bytes],
        *,
        api: _WindowsApi,
        job_handle: int | None,
        stdin: IO[bytes] | None = None,
    ) -> None:
        super().__init__(popen, popen.pid, api=api, job_handle=job_handle)
        self.stdout = stdout
        self.stderr = stderr
        # Present only when the task was given input; otherwise stdin is NUL.
        self.stdin = stdin
        self._closed_pipes: set[Channel] = set()

    def pipe(self, channel: Channel) -> IO[bytes]:
        return self.stdout if channel == "stdout" else self.stderr

    def poll(self) -> int | None:
        return self.popen.poll()

    def close_pipe(self, channel: Channel) -> None:
        if channel in self._closed_pipes:
            return
        self._closed_pipes.add(channel)
        self.pipe(channel).close()

    def close_pipes(self) -> None:
        """Close stdout and stderr; stdin stays with its writer thread.

        ``Popen.stdin`` is a ``BufferedWriter`` whose ``close()`` takes the lock
        a blocked ``write()`` holds, so closing it from here would wait until a
        descendant that holds stdin unread exits (design decision D-027).
        """

        for channel in CHANNELS:
            self.close_pipe(channel)

    def close_stdin(self) -> None:
        if self.stdin is not None:
            self.stdin.close()

    def abort_unaccepted(self) -> None:
        """Force and reap a process after admission fails before registration."""

        self.force_termination()
        try:
            self.popen.wait(timeout=0.5)
        except subprocess.TimeoutExpired:
            self.popen.kill()
            self.popen.wait()
        self.close_pipes()
        # No writer thread exists before admission, so this path owns stdin.
        self.close_stdin()
        self.close()


def own_tree(options: dict[str, Any]) -> None:
    """Make ``Popen`` options put the leader in a process group of its own."""

    # CTRL_BREAK reaches only a leader created with its own console process group.
    flags = options.get("creationflags") or 0
    options["creationflags"] = flags | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)


def create_process(
    args: tuple[str, ...],
    *,
    cwd: str,
    env: dict[str, str],
    feeds_input: bool = False,
) -> ProcessHandle:
    """Create a Windows leader and attach it to a best-effort Job Object.

    Standard input is a pipe when the task has input to write and ``NUL``
    otherwise, never the interpreter's own console (design decision D-027).
    """

    api = _WindowsApi()
    job_handle = api.create_job()
    creationflags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    try:
        popen = subprocess.Popen(
            args,
            cwd=cwd,
            env=env,
            stdin=subprocess.PIPE if feeds_input else subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=False,
            creationflags=creationflags,
            close_fds=True,
        )
    except BaseException:
        if job_handle is not None:
            api.close_handle(job_handle)
        raise

    stdout = popen.stdout
    stderr = popen.stderr
    if stdout is None or stderr is None:
        popen.kill()
        popen.wait()
        if job_handle is not None:
            api.close_handle(job_handle)
        raise RuntimeError("subprocess output pipes were not created")

    try:
        if job_handle is not None and not api.assign_process(job_handle, popen.pid):
            api.close_handle(job_handle)
            job_handle = None
        return ProcessHandle(
            popen, stdout, stderr, api=api, job_handle=job_handle, stdin=popen.stdin
        )
    except BaseException:
        try:
            popen.kill()
            popen.wait(timeout=0.5)
        finally:
            if job_handle is not None:
                api.close_handle(job_handle)
            stdout.close()
            stderr.close()
            if popen.stdin is not None:
                popen.stdin.close()
        raise


__all__ = ["ProcessHandle", "ProcessTree", "create_process", "own_tree"]
