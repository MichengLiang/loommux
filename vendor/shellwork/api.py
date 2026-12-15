"""Public task creation entry point and its session configuration."""

from __future__ import annotations

import functools
import os
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path

from shellwork._runtime.engine import ExecutionEngine
from shellwork._runtime.foreground import (
    DEFAULT_WAIT,
    resolve_wait,
    validate_alarms,
    validate_plan,
    validate_show,
)
from shellwork._runtime.session import get_default_session
from shellwork._runtime.task import _validate_timeout
from shellwork.job import Job, Show
from shellwork.report import Reader

_CAPTURED = "输出本来就全留着，都是文字：job.output、job.stdout、job.stderr；删掉这个参数"
# subprocess.run 的词，意思在这里对不上的（D-028）。照 subprocess 写的人一次会带上好几个，所以报错把写了的都说完。
_HABITS = {
    "capture_output": _CAPTURED,
    "text": _CAPTURED,
    "encoding": _CAPTURED,
    "errors": _CAPTURED,
    "universal_newlines": _CAPTURED,
    "stdout": _CAPTURED,
    "stderr": _CAPTURED,
    "stdin": "交数据用 input=",
    "shell": "看命令的类型：文字经过 shell，一列参数不经过；删掉这个参数",
    # run() 可能在任务结束以前先回来，那时没有成败可查；收下 check 会让后面的代码以为已经成了。
    "check": "run() 可能在任务结束以前先回来，成败写 if job.ok:（没跑完是 None）",
}


def _points_the_way[**P, R](entry: Callable[P, R]) -> Callable[P, R]:
    """Answer ``subprocess.run`` keywords that mean nothing here with what to write instead."""

    @functools.wraps(entry)
    def guarded(*args: P.args, **kwargs: P.kwargs) -> R:
        habits = [name for name in kwargs if name in _HABITS]
        if habits:
            told: dict[str, list[str]] = {}
            for name in habits:
                told.setdefault(_HABITS[name], []).append(f"{name}=")
            lines = [f"{'、'.join(names)}：{advice}" for advice, names in told.items()]
            raise TypeError(f"{entry.__name__}() 不收这些参数。" + "；".join(lines))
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
    wait: float = DEFAULT_WAIT,
    silence: float | None = None,
    show: Show | None = None,
    background: float | None = None,
    service: bool = False,
) -> Job:
    """Start an external command as a supervised Job, wait for it here, and return the Job.

    ``command`` is written the way ``subprocess.run`` takes it, and its type says
    whether a shell reads it.  A string is a whole piece of shell source:
    ``/bin/bash -c`` on POSIX, ``%COMSPEC% /d /s /c`` on Windows, or ``engine`` /
    the session default when configured.  A sequence is argv: each element stays
    one operating-system argument, with no splitting, expansion, or quoting, and
    ``engine`` does not apply.

    After the task is accepted and registered in ``jobs``, the call waits on the
    caller's thread until the task ends or ``wait`` seconds pass, whichever comes
    first, and returns the Job.  A quiet task is waited for just as long; write
    ``silence`` to come back earlier, after that many seconds without new output.
    Neither alarm touches the task.  ``wait=0`` returns at once and writes nothing.
    A ``KeyboardInterrupt`` ends only the wait.

    The output stays on the Job, as with ``subprocess.run`` and its captured
    output: ``print(job.output)``, or the Job itself as a cell's last expression,
    shows it.  The wait writes one line, the job number, exit status and total
    time; under it the last lines of the output when the command failed, or where
    it has got to when it is still running.  Code that must act on output before
    the end, such as waiting for a line or forwarding a log, starts the task with
    ``wait=0`` and reads :meth:`Job.read_since`.

    ``timeout`` is the one limit that does touch the task, as in
    ``subprocess.run``: that many seconds after it started, its whole process
    group is stopped, whether or not anybody is waiting.  Nothing is raised; the
    ending line says so, ``job.timed_out`` is true and ``job.ok`` is false.

    ``show`` decides what to look at, written once at start: a function that
    takes the Job and returns text, which the wait writes under that line.
    :meth:`Job.wait` keeps using it.

    ``background`` starts the task without waiting and makes an appointment to
    look again in that many seconds; it is not combined with ``wait`` or
    ``service``.  ``service=True`` marks something that never ends by itself,
    such as a development server: ``wait`` is the time given to collect its
    startup log, whose last lines are written.  In a kernel with the ``shellwork.ipython`` extension, a task
    still running after its wait, a background task and a service are handed to
    loommux watches named after the job number, which remind you on later
    pages; ``wait=0`` hands nothing over, the calling code looks after the task.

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
    total, quiet = validate_alarms(resolve_wait(wait), silence)
    later = validate_plan(wait, background=background, service=service)
    looked = validate_show(show)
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
    return job._start(total, quiet, show=looked, background=later, service=service)


def set_default_engine(engine: ExecutionEngine | None) -> None:
    """Set the current interpreter's future ``run()`` execution engine.

    ``None`` restores the host platform's original default engine.  The
    configuration is session-local and affects only tasks accepted afterward;
    an existing Job retains the argv fixed when it was created.
    """

    if engine is not None and not isinstance(engine, ExecutionEngine):
        raise TypeError("engine must be an ExecutionEngine or None")
    get_default_session().set_default_engine(engine)
