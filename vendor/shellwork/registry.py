"""Interpreter-local public Job registry."""

from __future__ import annotations

import re
import weakref
from collections.abc import Collection, Iterator
from threading import Lock
from typing import TYPE_CHECKING, Any, Protocol, overload

from shellwork.job import Job

if TYPE_CHECKING:
    from shellwork.popen import Popen

# What ``jobs`` holds: everything this interpreter started, whoever reads its pipes.
type Started = Job | Popen[Any]

_SPEC_FORMS = "'%3'（作业号）、'%pnpm'（命令的开头）或 '%?dev'（命令里的字）"

# How many ended ones a display lists: what is looked for at a glance is what still
# runs and what has just ended; the rest is asked for by number.
_ENDED_SHOWN = 10


class _PrettyPrinter(Protocol):
    def text(self, value: str, /) -> None: ...


class Jobs(Collection[Started]):
    """Everything this interpreter started, by job number, for as long as it lives.

    ``jobs[8]`` is job 8, the one shown as ``%8``, the way ``Out[8]`` is the value of
    ``In [8]``; a number is never given out again.  Negative numbers count back from
    the most recent: ``jobs[-1]``, ``jobs[-3:]``.  ``jobs[:]`` is all of them.

    A string finds a Job the way bash job control does: ``jobs["%8"]`` by job
    number, ``jobs["%pnpm"]`` by the start of its command and ``jobs["%?dev"]``
    by text anywhere in it.  The command is the text ``run`` received, or
    the argv it received, joined.  When several match, the most recently started wins.

    Nothing has to be cleared: the output of a Job is on disk, not in memory.  A
    ``Popen`` has no output to look back at and holds the caller's pipes open, so an
    ended one that nobody else holds is let go.
    """

    __slots__ = ("_held", "_lock")

    def __init__(self) -> None:
        self._start_over()

    def _start_over(self) -> None:
        self._held: dict[int, Job | weakref.ref[Popen[Any]]] = {}
        self._lock = Lock()

    @overload
    def __getitem__(self, key: int) -> Started: ...

    @overload
    def __getitem__(self, key: slice) -> list[Started]: ...

    @overload
    def __getitem__(self, key: str) -> Started: ...

    def __getitem__(self, key: int | slice | str) -> Started | list[Started]:
        if isinstance(key, str):
            return self._find(key)
        if isinstance(key, slice):
            if any(end is not None and end >= 0 for end in (key.start, key.stop)):
                raise ValueError(
                    "方括号里的数是作业号，切片只从最近的往回数：jobs[-3:]；"
                    "要几个号，写 [jobs[n] for n in (2, 3, 4)]"
                )
            return self._all()[key]
        return self._all()[key] if key < 0 else self._numbered(key)

    def __len__(self) -> int:
        return len(self._all())

    def __iter__(self) -> Iterator[Started]:
        return iter(self._all())

    def __contains__(self, job: object) -> bool:
        return any(kept is job for kept in self._all())

    def _append(self, job: Started) -> None:
        number = job.number
        if isinstance(job, Job):
            held = job
        else:
            # While its processes run, the Session holds it.
            kept = self._held
            held = weakref.ref(job, lambda _: kept.pop(number, None))
        with self._lock:
            self._held[number] = held

    def _all(self) -> list[Started]:
        with self._lock:
            held = list(self._held.values())
        return [job for one in held if (job := _resolved(one)) is not None]

    def _numbered(self, number: int) -> Started:
        with self._lock:
            held = self._held.get(number)
        job = None if held is None else _resolved(held)
        if job is None:
            started = self._all()
            latest = f"最近的是 %{started[-1].number}" if started else "还没有起过任务"
            raise KeyError(f"jobs 里没有 %{number}：{latest}。结束了又没有人拿着的 Popen 不留下")
        return job

    def _find(self, spec: str) -> Started:
        if not spec.startswith("%"):
            raise KeyError(f"{spec!r} 不是找任务的写法：{_SPEC_FORMS}")
        body = spec[1:]
        if re.fullmatch(r"[0-9]+", body):
            return self._numbered(int(body))
        started = self._all()
        if body.startswith("?"):
            matches = [job for job in started if body[1:] in job._command]
        else:
            matches = [job for job in started if job._command.startswith(body)]
        if not matches:
            raise KeyError(f"没有哪个任务的命令对得上 {spec!r}；写法是 {_SPEC_FORMS}")
        return matches[-1]

    def __repr__(self) -> str:
        total, _, shown = self._glance()
        prefix = f"... {total - len(shown)} omitted, " if total > len(shown) else ""
        return f"jobs([{prefix}{', '.join(repr(job) for job in shown)}])"

    def _repr_pretty_(self, printer: _PrettyPrinter, cycle: bool) -> None:
        """Show one Job per line under a count when a workbench displays ``jobs``.

        ``repr(jobs)`` stays one line for exact debugging; this is the view a
        reader scans at the end of a cell (design decision D-011's display path),
        duck typed so Shellwork never imports IPython.
        """

        del cycle
        total, running, shown = self._glance()
        if not total:
            printer.text("jobs：空")
            return
        head = f"jobs：共 {total} 个"
        if total > len(shown):
            still = f"在跑的 {running} 个与" if running else ""
            head += f"，列出{still}最近结束的 {_ENDED_SHOWN} 个"
        printer.text("\n".join([head, *(repr(job) for job in shown)]))

    def _glance(self) -> tuple[int, int, list[Started]]:
        """Return how many there are, how many still run, and the ones worth a line.

        By the moment of ending, not of starting: a long task that has just ended
        is what its reader came for, however many short ones started after it.
        """

        started = self._all()
        ended = sorted((at, job.number) for job in started if (at := job._ended_at) is not None)
        left_out = {number for _, number in ended[:-_ENDED_SHOWN]}
        shown = [job for job in started if job.number not in left_out]
        return len(started), len(started) - len(ended), shown


def _resolved(held: Job | weakref.ref[Popen[Any]]) -> Started | None:
    return held() if isinstance(held, weakref.ref) else held


jobs = Jobs()
