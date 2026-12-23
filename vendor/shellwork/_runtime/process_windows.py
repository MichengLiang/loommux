"""Windows subprocess creation and process-tree control boundary.

Windows does not provide the POSIX session and process-group contract used by
the sibling backend.  This module therefore owns the Windows-native boundary:
each accepted leader is placed in a Job Object when the host permits it, and
the Job Object becomes the control unit for ordinary descendants.

The Job Object is deliberately best effort at admission.  A Python process
may already belong to an externally managed Job Object, or a host policy may
deny nested assignment.  Shellwork still runs and observes the leader in that
case; its descendants are then found by who started whom, as are the ones a
Job Object never holds (:class:`ProcessTree`).
"""

from __future__ import annotations

import ctypes
import signal
import subprocess
import time
from ctypes import wintypes
from threading import RLock
from typing import IO, Any

from shellwork._runtime.leader import Leader
from shellwork._runtime.output import CHANNELS, Channel

# What ``Popen`` is given: an argv for it to join, or a whole line that is already joined.
type Launch = str | tuple[str, ...]

_PROCESS_TERMINATE = 0x0001
_PROCESS_SET_QUOTA = 0x0100
_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
_SYNCHRONIZE = 0x00100000
_WAIT_TIMEOUT = 0x102
_GONE_WITHIN = 0.2
_SNAPSHOT_PROCESSES = 0x2
_INVALID_HANDLE = ctypes.c_void_p(-1).value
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


class _ProcessEntry(ctypes.Structure):
    _fields_ = [
        ("dwSize", wintypes.DWORD),
        ("cntUsage", wintypes.DWORD),
        ("th32ProcessID", wintypes.DWORD),
        ("th32DefaultHeapID", ctypes.c_size_t),
        ("th32ModuleID", wintypes.DWORD),
        ("cntThreads", wintypes.DWORD),
        ("th32ParentProcessID", wintypes.DWORD),
        ("pcPriClassBase", wintypes.LONG),
        ("dwFlags", wintypes.DWORD),
        ("szExeFile", wintypes.WCHAR * 260),
    ]


class _WindowsApi:
    """Own the small Win32 API surface needed by one Shellwork process."""

    __slots__ = (
        "_assign_process_to_job_object",
        "_close_handle",
        "_create_job_object",
        "_create_snapshot",
        "_first_process",
        "_next_process",
        "_open_process",
        "_process_times",
        "_query_information_job_object",
        "_set_information_job_object",
        "_terminate_job_object",
        "_terminate_process",
        "_wait_for_object",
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

        self._create_snapshot = kernel32.CreateToolhelp32Snapshot
        self._create_snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
        self._create_snapshot.restype = wintypes.HANDLE

        # constraint: these two keep the GIL.  They only copy out of a snapshot already taken, and
        # a call that lets go of it has to queue for it again: with another thread computing, some
        # 400 of them took 0.5 to 2 seconds instead of 9 ms (measured 2026-12-23).
        holding = ctypes.PyDLL("kernel32")
        self._first_process = holding.Process32FirstW
        self._next_process = holding.Process32NextW
        for step in (self._first_process, self._next_process):
            step.argtypes = [wintypes.HANDLE, ctypes.POINTER(_ProcessEntry)]
            step.restype = wintypes.BOOL

        self._process_times = kernel32.GetProcessTimes
        self._process_times.argtypes = [
            wintypes.HANDLE,
            *[ctypes.POINTER(wintypes.FILETIME)] * 4,
        ]
        self._process_times.restype = wintypes.BOOL

        self._wait_for_object = kernel32.WaitForSingleObject
        self._wait_for_object.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        self._wait_for_object.restype = wintypes.DWORD

        self._terminate_process = kernel32.TerminateProcess
        self._terminate_process.argtypes = [wintypes.HANDLE, wintypes.UINT]
        self._terminate_process.restype = wintypes.BOOL

    def create_job(self) -> int | None:
        """Create a kill-on-close Job Object, or return ``None`` on denial."""

        handle = self._create_job_object(None, None)
        if not handle:
            return None

        if not self._limit(handle, _JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE):
            self.close_handle(handle)
            return None
        return _handle_value(handle)

    def _limit(self, job_handle: wintypes.HANDLE | int, flags: int) -> bool:
        limits = _JobObjectExtendedLimitInformation()
        limits.BasicLimitInformation.LimitFlags = flags
        return bool(
            self._set_information_job_object(
                job_handle,
                _JOB_OBJECT_EXTENDED_LIMIT_INFORMATION,
                ctypes.byref(limits),
                ctypes.sizeof(limits),
            )
        )

    def release_job(self, job_handle: int) -> None:
        """Close a Job Object without ending what is still in it.

        Kill-on-close is there for an interpreter that dies with tasks running.
        """

        self._limit(job_handle, 0)
        self.close_handle(job_handle)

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

    def children(self) -> dict[int, list[int]]:
        """Every process on the machine by the pid that started it, dead starters included."""

        snapshot = self._create_snapshot(_SNAPSHOT_PROCESSES, 0)
        found: dict[int, list[int]] = {}
        if snapshot in (None, _INVALID_HANDLE):
            return found
        entry = _ProcessEntry(dwSize=ctypes.sizeof(_ProcessEntry))
        more = self._first_process(snapshot, ctypes.byref(entry))
        while more:
            found.setdefault(entry.th32ParentProcessID, []).append(entry.th32ProcessID)
            more = self._next_process(snapshot, ctypes.byref(entry))
        self.close_handle(snapshot)
        return found

    def hold_process(self, pid: int) -> int | None:
        """Open a process; while the handle is open, Windows gives its pid to no other."""

        rights = _PROCESS_TERMINATE | _PROCESS_QUERY_LIMITED_INFORMATION | _SYNCHRONIZE
        return self._open_process(rights, False, pid) or None

    def born(self, process: int) -> int:
        """Return when a process was created, in the system's 100 ns ticks."""

        times = [wintypes.FILETIME() for _ in range(4)]
        self._process_times(process, *map(ctypes.byref, times))
        return times[0].dwHighDateTime << 32 | times[0].dwLowDateTime

    def running(self, process: int) -> bool:
        return self._wait_for_object(process, 0) == _WAIT_TIMEOUT

    def terminate_processes(self, processes: list[int]) -> None:
        """End these processes and give them a moment, one for all of them, to be gone.

        ``TerminateProcess`` only begins the end: until the process is gone, a start it
        was in the middle of can still go through.
        """

        for process in processes:
            self._terminate_process(process, 1)
        deadline = time.monotonic() + _GONE_WITHIN
        for process in processes:
            self._wait_for_object(process, max(0, int((deadline - time.monotonic()) * 1000)))

    def close_handle(self, handle: int) -> None:
        """Close one Win32 handle and tolerate an already-closed race."""

        self._close_handle(handle)


class ProcessTree[L: Leader]:
    """One leader and its descendants: the Job Object holds the ordinary ones, the rest are looked for.

    Windows puts a program from a Store package (``pwsh`` is one) in the package's
    own job instead of ours, and lets what it starts leave that job.  They are still
    descendants, so every question or order that concerns the whole tree first walks
    it from the leader down (design decision D-038).
    """

    __slots__ = ("_api", "_held", "_job_handle", "_lock", "pid", "popen")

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
        # The leader and the descendants seen so far, by pid.  The open handle keeps the pid
        # theirs after they exit, so what they started can still be traced to them.
        leader = api.hold_process(pid)
        self._held: dict[int, int] = {} if leader is None else {pid: leader}
        self._lock = RLock()

    def look(self) -> list[int]:
        """Walk the tree down from everyone seen so far; hold whoever is new and return those still running."""

        with self._lock:
            children = self._api.children() if self._held else {}
            waiting = list(self._held.items())
            while waiting:
                parent, process = waiting.pop()
                for pid in children.get(parent, ()):
                    if pid in self._held or (child := self._api.hold_process(pid)) is None:
                        continue
                    # An older process whose own starter had this pid before.
                    if self._api.born(child) < self._api.born(process):
                        self._api.close_handle(child)
                        continue
                    self._held[pid] = child
                    waiting.append((pid, child))
            return self._running()

    def _running(self) -> list[int]:
        return [process for process in self._held.values() if self._api.running(process)]

    def alive(self) -> bool:
        """Return whether the leader or any descendant is still there."""

        if self.popen.poll() is None:
            return True
        # The Job Object also knows the ones whose starter was gone before anybody looked.
        job_handle = self._job_handle
        if job_handle is not None and self._api.active_processes(job_handle) > 0:
            return True
        # Whoever is held and running answers it; walking the machine for the others takes some
        # 10 ms, and a deadline is asked about twenty times a second (D-040).
        with self._lock:
            return bool(self._running() or self.look())

    def request_termination(self) -> bool:
        """Request graceful termination using a Windows console control event.

        The event is unavailable to GUI, detached, or no-console processes, so
        this method immediately falls back to forced termination.  The caller
        therefore never waits through a grace period for a soft control request
        that Windows did not actually accept.
        """

        try:
            self.signal(_CTRL_BREAK_EVENT)
        except (OSError, ValueError):
            return self.force_termination()
        return True

    def signal(self, signal_number: int) -> bool:
        """Send the leader what the standard library's ``send_signal`` sends, the console's events above all."""

        # Whoever leaves on it may be the only link to what it started.
        self.look()
        self.popen.send_signal(signal_number)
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
            return self.signal(_CTRL_BREAK_EVENT)
        except (OSError, ValueError):
            return False

    def force_termination(self) -> bool:
        """End the leader and every descendant at once, inside the Job Object or not; return whether anyone was left."""

        with self._lock:
            ended = self.alive()
            # Known by name before the Job Object ends: their starters may be in it.
            self.look()
            if self._job_handle is not None:
                self._api.terminate_job(self._job_handle, 1)
            told: set[int] = set()
            # Something may be born between a walk and the end of its starter.  The next walk
            # finds it, and the starter can start no more, so this comes to an end.
            while strays := [process for process in self.look() if process not in told]:
                self._api.terminate_processes(strays)
                told.update(strays)
            if self.pid not in self._held and self.popen.poll() is None:
                # The leader could not be opened a second time; its own ``Popen`` has a handle.
                self.popen.terminate()
            return ended

    def close(self) -> None:
        """Let go of the tree: what a finished task left running is no longer ours, as on POSIX."""

        with self._lock:
            if self._job_handle is not None:
                self._api.release_job(self._job_handle)
                self._job_handle = None
            for process in self._held.values():
                self._api.close_handle(process)
            self._held.clear()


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
    launch: Launch,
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
            launch,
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


__all__ = ["Launch", "ProcessHandle", "ProcessTree", "create_process", "own_tree"]
