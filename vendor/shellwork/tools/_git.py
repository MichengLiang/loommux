"""git's own machine formats: porcelain v2 for status, separated fields for log."""

from __future__ import annotations

import re
from collections.abc import Iterator
from typing import Any, Unpack

from shellwork.job import Job
from shellwork.report import Reader, Report
from shellwork.tools._start import Argument, Options, refuse, start

_LOG_TEXT = '要看它自己的文字，用 shellwork.run("git log …")'
_LOG_REFUSED: dict[str, str] = dict.fromkeys(
    (
        "--oneline",
        "--format",
        "--pretty",
        "--graph",
        "-p",
        "-u",
        "--patch",
        "--stat",
        "--numstat",
        "--shortstat",
        "--summary",
        "--raw",
        "--name-only",
        "--name-status",
        "-z",
    ),
    f"git_log() 自己定格式来读结构；{_LOG_TEXT}",
)
_STATUS_TEXT = '要看它自己的文字，用 shellwork.run("git status …")'
_STATUS_REFUSED: dict[str, str] = dict.fromkeys(
    ("-s", "-sb", "--short", "--porcelain", "--long", "-v", "--verbose"),
    f"git_status() 自己定格式来读结构；{_STATUS_TEXT}",
)
_HASH = re.compile(r"[0-9a-f]{40,64}")
_FIELDS = ("hash", "short", "author", "email", "date", "subject", "body", "trailers")
# 0x1f between fields, 0x1e after a commit: a message may hold any printable text, never these.
_FORMAT = "%H%x1f%h%x1f%an%x1f%ae%x1f%aI%x1f%s%x1f%b%x1f%(trailers:only,unfold)%x1e"


def git_status(*arguments: Argument, **options: Unpack[Options]) -> Job:
    """Run ``git status`` with these arguments, and read its report.

    In a repository shared by many projects, name yours: ``git_status("--", ".",
    cwd=project)``.  An untracked directory is one entry; ``-uall`` lists its files.

    ``report.data`` has ``branch`` (``head``, ``oid``, ``upstream``, ``ahead``,
    ``behind``) and ``entries``: ``kind`` (changed, renamed, unmerged, untracked,
    ignored), ``path`` from the repository root, and for the first three ``xy``, the
    index and then the work tree, ``.`` for unchanged.
    """

    refuse(arguments, _STATUS_REFUSED)
    command = ["git", "status", "--porcelain=v2", "-z", "--branch", *arguments]
    return start(command, arguments, Reader("git status", _status, ended=(0,)), options)


def git_log(*arguments: Argument, **options: Unpack[Options]) -> Job:
    """Run ``git log`` with these arguments, and read its report.

    ``git_log("-5", "--", "src", cwd=repo)``; without a limit it is the whole history.

    ``report.data`` is the list of commits in the order git gives them: ``hash``,
    ``short``, ``author``, ``email``, ``date`` (ISO 8601), ``subject``, ``body``
    (everything after the subject, not on the page) and ``trailers``, each key with a
    list, since a key may repeat.
    """

    refuse(arguments, _LOG_REFUSED)
    command = ["git", "log", f"--format={_FORMAT}", *arguments]
    return start(command, arguments, Reader("git log", _log, ended=(0,)), options)


def _status(job: Job) -> Report:
    branch: dict[str, Any] = {}
    entries: list[dict[str, str]] = []
    tokens = iter(job.stdout.split("\0"))
    for token in tokens:
        if token.startswith("# branch."):
            key, _, value = token.removeprefix("# branch.").partition(" ")
            branch[key] = value
        elif token and (entry := _entry(token, tokens)) is not None:
            entries.append(entry)
    # The lists above cannot name every spelling (-bs, -L1,9:file).  A changed format
    # read on as if it were ours would lose files or mix text into fields, unnoticed.
    if "oid" not in branch:
        raise ValueError(f"参数改了输出的格式；{_STATUS_TEXT}")
    if "ab" in branch:
        ahead, behind = branch["ab"].split()
        branch["ahead"], branch["behind"] = int(ahead), -int(behind)

    # An unmerged path has a letter on both sides and is neither staged nor unstaged.
    both = [entry["xy"] for entry in entries if entry["kind"] in ("changed", "renamed")]
    counts = {
        "已暂存": sum(xy[0] != "." for xy in both),
        "未暂存": sum(xy[1] != "." for xy in both),
        "未跟踪": sum(entry["kind"] == "untracked" for entry in entries),
        "冲突": sum(entry["kind"] == "unmerged" for entry in entries),
    }
    where = branch.get("head", "?")
    if branch.get("ahead") or branch.get("behind"):
        where += f"（领先 {branch['ahead']}，落后 {branch['behind']}）"
    tally = " · ".join(f"{name} {times}" for name, times in counts.items() if times)
    return Report(
        f"git status · {where} · {tally or '没有改动'}",
        {"branch": branch, "entries": entries},
        [_status_row(entry) for entry in entries],
    )


def _entry(token: str, rest: Iterator[str]) -> dict[str, str] | None:
    match token[0]:
        case "1":
            parts = token.split(" ", 8)
            return {"kind": "changed", "xy": parts[1], "path": parts[8]}
        case "2":
            # With -z the original path of a rename is the NUL-separated field after it.
            parts = token.split(" ", 9)
            return {
                "kind": "renamed",
                "xy": parts[1],
                "score": parts[8],
                "path": parts[9],
                "orig_path": next(rest),
            }
        case "u":
            parts = token.split(" ", 10)
            return {"kind": "unmerged", "xy": parts[1], "path": parts[10]}
        case "?":
            return {"kind": "untracked", "path": token[2:]}
        case "!":
            return {"kind": "ignored", "path": token[2:]}
    return None


def _status_row(entry: dict[str, str]) -> str:
    mark = {"untracked": "??", "ignored": "!!"}.get(entry["kind"]) or entry["xy"]
    moved = f"{entry['orig_path']} -> " if "orig_path" in entry else ""
    return f"{mark} {moved}{entry['path']}"


def _log(job: Job) -> Report:
    commits: list[dict[str, Any]] = []
    for written in job.stdout.split("\x1e"):
        record = written.lstrip("\n")
        if not record:
            continue
        fields = record.split("\x1f")
        if len(fields) != len(_FIELDS) or not _HASH.fullmatch(fields[0]):
            raise ValueError(f"提交之间夹着别的输出；{_LOG_TEXT}")
        commit: dict[str, Any] = dict(zip(_FIELDS, fields, strict=True))
        trailers: dict[str, list[str]] = {}
        for line in commit["trailers"].splitlines():
            key, found, value = line.partition(": ")
            if found:
                trailers.setdefault(key, []).append(value)
        commit["trailers"] = trailers
        commits.append(commit)
    # The order is the caller's (--reverse), and author dates need not follow it.
    days = [commit["date"][:10] for commit in commits]
    span = f"（{min(days)} 到 {max(days)}）" if days else ""
    return Report(
        f"git log · {len(commits)} 个提交{span}",
        commits,
        [f"{commit['short']} {commit['date'][:10]} {commit['subject']}" for commit in commits],
    )
