"""pytest and the report it writes line by line."""

from __future__ import annotations

import json
import os
import re
import shutil
import sys
import sysconfig
import tempfile
import weakref
from collections import Counter
from collections.abc import Iterable
from pathlib import Path
from typing import Any, Unpack

from shellwork.job import Job
from shellwork.report import Reader, Report
from shellwork.tools._start import Argument, Options, base, refuse, relative, start

_COUNTED = ("通过", "失败", "错误", "收集错误", "跳过")
_NOTHING_COLLECTED = 5
_EXCEPTION = re.compile(r"[\w.]+(?=:|$)")
_LIBRARIES = tuple(Path(sysconfig.get_path(name)) for name in ("stdlib", "purelib", "platlib"))
_REFUSED: dict[str, str] = dict.fromkeys(
    ("--collect-only", "--co", "--fixtures", "--markers", "--version", "-V", "--help", "-h"),
    '它不跑测试，没有结果可读；要看它的文字，用 shellwork.run("python -m pytest …")',
) | {"--report-log": "报告就是从它读的，已经写好了；记录在 job.report.data"}


def pytest(*arguments: Argument, **options: Unpack[Options]) -> Job:
    """Run pytest in a process of its own with these arguments, and read its report.

    ``pytest("tests", "-x", cwd=project)`` is ``python -m pytest tests -x`` with this
    interpreter.  A kernel keeps the modules it imported, so tests run inside it
    would test the old code.  Options are those of :func:`shellwork.run`; a run that
    outlives its wait goes on, and ``report`` can be read while it does.

    The page has a line for each failure, one of every kind ahead of more of the
    same.  pytest's own words, tracebacks included, are in ``output``.

    ``report.data`` is what ``--report-log`` writes, one record each, told apart by
    ``$report_type``.  A TestReport has ``nodeid``, ``when``, ``outcome``,
    ``duration`` and ``longrepr``; for a failure ``longrepr.reprcrash`` has ``path``,
    ``lineno`` and the ``message`` with the assertion's difference.  Pick from it with
    jq: ``report.q('.[] | select(.outcome == "failed") | .nodeid')``.
    """

    refuse(arguments, _REFUSED)
    root = base(options)
    folder = Path(tempfile.mkdtemp(prefix="shellwork-pytest-"))
    log = folder / "report.jsonl"

    def parse(job: Job) -> Report:
        records = _records(log)
        counts = _counts(records)
        tally = " ".join(f"{counts[name]} {name}" for name in _COUNTED if counts[name])
        finished = any(record["$report_type"] == "SessionFinish" for record in records)
        if not job.done:
            tally = f"{tally or '还没有结果'} · 还在跑"
        elif not finished:
            tally = f"{tally or '没有结果'} · 没跑完就停了"
        elif not tally:
            tally = "没有收集到测试" if job.returncode == _NOTHING_COLLECTED else "没有结果"
        return Report(
            f"pytest · {tally}",
            records,
            _failures([record for record in records if record.get("outcome") == "failed"], root),
        )

    # 1 is failures, 2 a collection error, 5 nothing collected: all of them report.
    reader = Reader("pytest", parse, ended=(0, 1, 2, 5), live=True)
    # The Job keeps its reader, so the file lives exactly as long as it can be read.
    weakref.finalize(reader, shutil.rmtree, folder, ignore_errors=True)
    command = [sys.executable, "-m", "pytest", f"--report-log={log}", *arguments]
    return start(command, arguments, reader, options)


def _records(log: Path) -> list[dict[str, Any]]:
    try:
        written = log.read_text(encoding="utf-8")
    except FileNotFoundError:
        return []
    # A run in progress may be in the middle of a line.
    whole = written[: written.rfind("\n") + 1]
    return [json.loads(line) for line in whole.splitlines() if line.strip()]


def _counts(records: list[dict[str, Any]]) -> Counter[str]:
    counts: Counter[str] = Counter()
    for record in records:
        kind, outcome, when = record["$report_type"], record.get("outcome"), record.get("when")
        if kind == "CollectReport" and outcome == "failed":
            counts["收集错误"] += 1
        elif kind == "SubTestReport":
            # pytest counts a failed subtest as a failure, and not a passed one as a test.
            counts["失败"] += outcome == "failed"
        elif kind != "TestReport":
            continue
        elif outcome == "failed":
            counts["失败" if when == "call" else "错误"] += 1
        elif outcome == "skipped":
            counts["跳过"] += 1
        elif outcome == "passed" and when == "call":
            counts["通过"] += 1
    return counts


def _failures(records: list[dict[str, Any]], root: Path) -> list[str]:
    """One entry per failure: first the exceptions not seen yet, then the test functions.

    Forty cases of one parametrized test would otherwise push the one that breaks
    for another reason off the page.
    """

    seen: set[str] = set()
    ranked: list[tuple[int, str]] = []
    for record in records:
        reason, details = _reason(record.get("longrepr"), root)
        test = record.get("nodeid") or "（收集）"
        kinds = (_kind(reason), test.partition("[")[0])
        rank = next((rank for rank, kind in enumerate(kinds) if kind not in seen), len(kinds))
        ranked.append((rank, "\n".join([f"✗ {test}{_part(record)} · {reason}", *details])))
        seen.update(kinds)
    return [entry for _, entry in sorted(ranked, key=lambda pair: pair[0])]


def _part(record: dict[str, Any]) -> str:
    """Which part of the test it was: its setup or teardown, or one of its subtests."""

    if record.get("when") not in (None, "call"):
        return f" [{record['when']}]"
    context = record.get("_subtest.context") or {}
    words = [context["msg"]] if context.get("msg") else []
    words += [f"{name}={value}" for name, value in (context.get("kwargs") or {}).items()]
    return f" ({', '.join(words)})" if words else ""


def _kind(reason: str) -> str:
    named = _EXCEPTION.match(reason)
    if named:
        return named[0]
    word = reason.partition(" ")[0]
    # A bare assert reports itself as "assert 1 == 2", without the exception's name.
    return "AssertionError" if word == "assert" else word


def _reason(said: object, root: Path) -> tuple[str, list[str]]:
    """What went wrong in one line, and the place and the rest of it as details."""

    if isinstance(said, dict) and (crash := said.get("reprcrash")):
        reason, *rest = crash["message"].splitlines()
        return reason, _indented([_place(said, root), *rest])
    # What has no traceback of its own comes as text: a module that cannot be collected,
    # a fixture that is not there.  pytest marks the error itself with an E.
    lines = str(said).strip().splitlines()
    marked = [line for line in lines if line.startswith("E ")]
    chosen = marked[-1] if marked else lines[-1]
    return chosen.removeprefix("E ").strip(), _indented(line for line in lines if line != chosen)


def _indented(lines: Iterable[str]) -> list[str]:
    return [f"    {line}" for line in lines if line.strip()]


def _place(said: dict[str, Any], root: Path) -> str:
    """The last line of the project's own that was running, or where it was raised.

    ``assertEqual`` raises inside unittest and ``json.loads`` inside json: that line is
    not the one to change.
    """

    crash = said["reprcrash"]
    places = [entry["data"].get("reprfileloc") for entry in said["reprtraceback"]["reprentries"]]
    own = [place for place in (*places, crash) if place and not _in_library(place["path"], root)]
    last = own[-1] if own else crash
    return f"{relative(last['path'], root)}:{last['lineno']}"


def _in_library(path: str, root: Path) -> bool:
    # pytest writes a path relative to the directory it was started in when that is shorter.
    full = Path(os.path.abspath(root / path))
    return any(full.is_relative_to(library) for library in _LIBRARIES)
