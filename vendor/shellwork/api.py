"""Public task creation entry point and its session configuration."""

from __future__ import annotations

import functools
import os
import re
import time
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path

from shellwork._runtime.foreground import (
    DEFAULT_DONE_WITHIN,
    set_alarms,
    validate_plan,
    validate_show,
)
from shellwork._runtime.ready import ready_line
from shellwork._runtime.session import get_default_session
from shellwork._runtime.task import _validate_timeout
from shellwork.engine import ExecutionEngine
from shellwork.job import Job, Show, raise_unless_succeeded
from shellwork.report import Reader

_CAPTURED = (
    "输出总收在 Job 上，是 UTF-8 文字：job.output、job.stdout、job.stderr；"
    "不想写上页面就写 capture_output=True；删掉这个参数"
)
# subprocess.run 的词，任何值在这里都对不上的（D-028、D-033）。照 subprocess 写的人一次会带上好几个，所以报错把写了的都说完。
# capture_output、text、universal_newlines、shell、check 按值收下，在 run() 的参数里。
_HABITS = {
    "encoding": _CAPTURED,
    "errors": _CAPTURED,
    "stdout": _CAPTURED,
    "stderr": _CAPTURED,
    "stdin": "交数据用 input=",
}
# Shellwork 自己的旧名字：它们说的是观察的一方能忍多久，改成对工作的预估（D-037）。不兼容，拒收时说出新写法。
_RENAMED = {
    "wait": "写 done_within=：预计多少秒内做完，前台最多等到那时",
    "silence": "写 longest_quiet=：健康地跑着时两次输出之间最长安静多久",
}
_TOLD = _HABITS | _RENAMED


def refuse_told(entry: str, written: Mapping[str, object]) -> None:
    """Answer ``subprocess.run`` keywords and old names that mean nothing here with what to write.

    ``entry`` is the function the caller wrote: a tool passes its options on to
    ``run()``, but the refusal names the tool.
    """

    habits = [name for name in written if name in _TOLD]
    if habits:
        told: dict[str, list[str]] = {}
        for name in habits:
            told.setdefault(_TOLD[name], []).append(f"{name}=")
        lines = [f"{'、'.join(names)}：{advice}" for advice, names in told.items()]
        raise TypeError(f"{entry}() 不收这些参数。" + "；".join(lines))


def _points_the_way[**P, R](entry: Callable[P, R]) -> Callable[P, R]:
    @functools.wraps(entry)
    def guarded(*args: P.args, **kwargs: P.kwargs) -> R:
        refuse_told(entry.__name__, kwargs)
        return entry(*args, **kwargs)

    return guarded


def _snapshot_args(args: Sequence[str | os.PathLike[str]]) -> tuple[str, ...]:
    """Copy argv while preserving each operating-system argument boundary."""

    if isinstance(args, (str, bytes)) or not isinstance(args, Sequence):
        raise TypeError('command 是一整段 shell 文字，或一列参数，如 ["git", "status"]')
    if not args:
        raise ValueError("一列参数不能是空的：第一个是程序")

    normalized: list[str] = []
    for argument in args:
        if not isinstance(argument, (str, os.PathLike)):
            raise TypeError("each argv element must be str or os.PathLike[str]")
        text = os.fspath(argument)
        if not isinstance(text, str):
            raise TypeError("argv path-like values must resolve to text, not bytes")
        normalized.append(text)
    return tuple(normalized)


def _snapshot_cwd(cwd: str | os.PathLike[str] | None) -> str:
    """Fix the task working directory as an absolute path at admission time."""

    if cwd is None:
        return os.getcwd()
    if not isinstance(cwd, (str, os.PathLike)):
        raise TypeError("cwd must be str, os.PathLike[str], or None")

    text = os.fspath(cwd)
    if not isinstance(text, str):
        raise TypeError("cwd path-like values must resolve to text, not bytes")
    return str(Path(text).absolute())


def _snapshot_env(env: Mapping[str, str] | None) -> dict[str, str]:
    """Copy the task environment so later mapping changes cannot affect it."""

    source = os.environ if env is None else env
    if not isinstance(source, Mapping):
        raise TypeError("env must be a mapping of str keys to str values or None")

    snapshot = dict(source)
    if any(
        not isinstance(key, str) or not isinstance(value, str) for key, value in snapshot.items()
    ):
        raise TypeError("env keys and values must be str")
    return snapshot


def _snapshot_input(data: str | None) -> bytes | None:
    """Fix the standard-input data as UTF-8 bytes at admission time.

    ``None`` and the empty string both mean "no data": the command's standard
    input is then the null device, and nothing is handed to the Supervisor.
    """

    if data is None:
        return None
    if not isinstance(data, str):
        raise TypeError(f"input must be str or None, not {type(data).__name__}")
    return data.encode("utf-8") or None


@_points_the_way
def run(
    command: str | Sequence[str | os.PathLike[str]],
    *,
    cwd: str | os.PathLike[str] | None = None,
    env: Mapping[str, str] | None = None,
    engine: ExecutionEngine | None = None,
    # Named after subprocess.run(input=...): data for stdin, not a handle (D-027).
    input: str | None = None,  # noqa: A002
    timeout: float | None = None,
    done_within: float = DEFAULT_DONE_WITHIN,
    longest_quiet: float | None = None,
    show: Show | None = None,
    background: bool = False,
    service: bool = False,
    ready: str | re.Pattern[str] | None = None,
    capture_output: bool = False,
    text: bool | None = None,
    universal_newlines: bool | None = None,
    shell: bool | None = None,
    check: bool = False,
) -> Job:
    """Start an external command as a supervised Job, wait for it here, and return the Job.

    ``command`` is written the way ``subprocess.run`` takes it, and its type says
    whether a shell reads it.  A string is a whole piece of shell source:
    ``/bin/bash -c`` on POSIX, ``%COMSPEC% /d /s /c`` on Windows, or ``engine`` /
    the session default when configured.  A sequence is argv: each element stays
    one operating-system argument, with no splitting, expansion, or quoting, and
    ``engine`` does not apply.

    After the task is accepted and registered in ``jobs``, the call waits on the
    caller's thread until the task ends or ``done_within`` seconds pass, whichever
    comes first, and returns the Job.  ``done_within`` is your expectation of the
    work: it should be done within that many seconds, an upper bound with your own
    margin, taken from how long it took last time (the ending line says).
    ``longest_quiet`` is the longest stretch it stays quiet when healthy; after that
    many seconds without new output the call comes back early.  Neither touches the
    task.  ``done_within=0`` returns at once and writes nothing.  A
    ``KeyboardInterrupt`` ends only the wait.

    Unwritten, both follow the cell: in a kernel with the ``shellwork.ipython``
    extension whose host says what the cell expects (loommux does), the wait ends
    half a second before the cell's own deadline and before its quiet alarm, so the
    ending or the pending line lands on the same page; a task started after that
    deadline is handed over at once.  Without that, an unwritten ``done_within``
    ends 9.5 seconds after the cell began (ten seconds from the call outside a cell)
    and no quiet alarm is set.  A service's unwritten ``done_within`` collects its
    own startup log: with the host's deadline, ten seconds from the call, still
    ending half a second before that deadline.  The old names ``wait`` and
    ``silence`` are refused with the new ones.

    While the call waits, the output is written as it arrives, as an uncaptured
    ``subprocess.run`` child writes to the terminal; then one line, the job
    number, exit status and total time, or ``repr(job)`` while it still runs.  The
    output is also kept on the Job (``job.output``, ``job.stdout``,
    ``job.stderr``).  ``capture_output=True`` keeps it there only, as in
    ``subprocess.run``: the wait writes just that line, and later waits keep it
    too.  ``text=True``, ``universal_newlines=True`` and a ``shell`` that agrees
    with the command's type are accepted, because they say what happens anyway.
    Code that must act on output before the end, such as waiting for a line or
    forwarding a log, starts the task with ``done_within=0`` and reads
    :meth:`Job.read_since`.

    ``check=True`` checks before returning, with ``subprocess``'s own
    exceptions: a nonzero exit raises ``subprocess.CalledProcessError``; a task
    stopped by ``timeout``, and one still running when the wait ends, raise
    ``subprocess.TimeoutExpired``.  The running one is not stopped: it stays in
    ``jobs`` and, in a kernel with the extension, becomes pending like any other.

    ``timeout`` is the one limit that does touch the task, as in
    ``subprocess.run``: that many seconds after it started, its whole process
    group is stopped, whether or not anybody is waiting.  Nothing is raised; the
    ending line says so, ``job.timed_out`` is true and ``job.ok`` is false.  Unlike
    in ``subprocess.run``, it does not decide how long the call waits: that is
    ``done_within``, written here or on the cell.

    ``show`` decides what to look at, written once at start: a function that
    takes the Job and returns text, which the wait writes under that line
    instead of the output.  :meth:`Job.wait` keeps using it.

    ``background=True`` is the decision not to wait now: the task starts and the
    call returns, and the ``done_within`` written with it says when to look again;
    it must be written, and it is not combined with ``service`` or ``longest_quiet``.
    ``service=True`` marks something that never ends by itself, such as a
    development server: ``done_within`` is how long it is expected to take to come
    up, and its startup log is written as it arrives until then.
    ``ready`` says which line of that log means it is up: words as they stand in it,
    or a compiled pattern to take the address from.  The call then returns as soon as
    that line is there, with ``done_within`` still the limit; ``job.ready`` is its match,
    ``None`` when it has not come.
    In a kernel with the ``shellwork.ipython`` extension, a task still running after
    its wait, a background task and a service are handed to loommux watches named
    after the job number, which remind you on later pages; ``done_within=0`` hands
    nothing over, the calling code looks after the task.

    ``cwd`` and ``env`` are copied at admission time. A nonzero exit
    remains a normal Job result. Parameter errors and operating-system creation
    failures retain their standard Python exceptions and register no Job.

    ``input`` is the whole data for the command's standard input, fixed as
    UTF-8 at admission, written in the background and then closed, so the
    command reads EOF after it.  Writing never holds the call past its alarms
    and is not output.  Without ``input`` (or with an empty string) standard
    input is the null device, never this interpreter's own.  When the command
    exits or closes standard input early, or the task ends, the rest is
    dropped; that is a normal result.  Anything but ``str`` or ``None`` is a
    ``TypeError`` before admission.
    """

    source = command if isinstance(command, str) else _snapshot_args(command)
    if engine is not None and not isinstance(source, str):
        raise ValueError("engine 只管一整段 shell 文字；一列参数直接把程序写在第一个")
    _check_subprocess_words(
        source,
        capture_output=capture_output,
        text=text,
        universal_newlines=universal_newlines,
        shell=shell,
    )
    alarms = set_alarms(done_within, longest_quiet, service=service)
    later = validate_plan(done_within, longest_quiet, background=background, service=service)
    # 写下的 0 是“由启动它的代码照看”；格子的期限过了解析出的 0 不是，那只是不再等（D-036）。
    kept = done_within == 0
    _check_plan(check, kept_by_caller=kept, background=later, service=service)
    looked = validate_show(show)
    up = ready_line(ready, service=service)
    limit = None if timeout is None else _validate_timeout(timeout, name="timeout")
    fixed_cwd = _snapshot_cwd(cwd)
    fixed_env = _snapshot_env(env)
    fixed_input = _snapshot_input(input)
    session = get_default_session()
    if isinstance(source, str):
        job = session.accept_script(
            source,
            engine=engine,
            cwd=fixed_cwd,
            env=fixed_env,
            input_data=fixed_input,
            timeout=limit,
        )
    else:
        job = session.accept(
            source,
            cwd=fixed_cwd,
            env=fixed_env,
            input_data=fixed_input,
            timeout=limit,
            command=looked.command if isinstance(looked, Reader) else None,
        )
    if isinstance(looked, Reader):
        job._cmd = looked.command
    else:
        job._cmd = source if isinstance(source, str) else list(source)
    began = time.monotonic()
    job._start(
        alarms,
        show=looked,
        appointment=later,
        service=service,
        ready=up,
        kept_by_caller=kept,
        capture=capture_output,
    )
    if check:
        raise_unless_succeeded(job, waited=time.monotonic() - began)
    return job


def _check_subprocess_words(
    source: str | tuple[str, ...],
    *,
    capture_output: bool,
    text: bool | None,
    universal_newlines: bool | None,
    shell: bool | None,
) -> None:
    """Accept ``subprocess.run`` words whose value says what Shellwork does anyway (D-033)."""

    if not isinstance(capture_output, bool):
        raise TypeError("capture_output must be bool")
    for name, value in (("text", text), ("universal_newlines", universal_newlines)):
        if value is None or value is True:
            continue
        if value is False:
            raise TypeError(
                f"{name}=False：输出在这里总是 UTF-8 文字；要字节，用 shellwork.Popen（它就是 subprocess.Popen）"
            )
        raise TypeError(f"{name} must be bool or None")
    if shell is None:
        return
    if not isinstance(shell, bool):
        raise TypeError("shell must be bool or None")
    if shell and not isinstance(source, str):
        raise TypeError(
            "shell=True 配的是一段文字：一列参数在这里不经过 shell。要 shell，就把命令写成一段文字"
        )
    if not shell and isinstance(source, str):
        raise TypeError(
            '一段文字在这里经过 shell，与 shell=False 对不上；不经过 shell，写成一列参数，如 ["git", "status"]'
        )


def _check_plan(
    check: bool, *, kept_by_caller: bool, background: float | None, service: bool
) -> None:
    """``check`` asks for a verdict at return, so somebody has to be waiting then."""

    if not isinstance(check, bool):
        raise TypeError("check must be bool")
    if not check:
        return
    if background is not None or kept_by_caller:
        raise ValueError(
            "check 不与 background、done_within=0 同时给：此刻没有人等，成败无从查起；之后查用 job.check_returncode()"
        )
    if service:
        raise ValueError("check 不与 service 同时给：服务不会自己结束，等完总是还在跑")


def set_default_engine(engine: ExecutionEngine | None) -> None:
    """Set the current interpreter's future ``run()`` execution engine.

    ``None`` restores the host platform's original default engine.  The
    configuration is session-local and affects only tasks accepted afterward;
    an existing Job retains the argv fixed when it was created.
    """

    if engine is not None and not isinstance(engine, ExecutionEngine):
        raise TypeError("engine must be an ExecutionEngine or None")
    get_default_session().set_default_engine(engine)
