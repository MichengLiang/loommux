"""Start one tool's command with its reader."""

from __future__ import annotations

import os
import shlex
import shutil
import sys
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import TypedDict

from shellwork.api import refuse_told, run
from shellwork.job import Job
from shellwork.report import Reader

type Argument = str | os.PathLike[str]


class Options(TypedDict, total=False):
    """The options of :func:`shellwork.run` that a tool passes on; their meaning is there.

    No defaults are repeated here: ``run`` can tell a ``done_within`` that was written
    from one that was not.
    """

    cwd: str | os.PathLike[str] | None
    env: Mapping[str, str] | None
    timeout: float | None
    done_within: float
    longest_quiet: float | None
    background: bool
    check: bool


def start(
    command: Sequence[Argument],
    arguments: Sequence[Argument],
    reader: Reader,
    options: Options,
) -> Job:
    """Run ``command``; the Job is known by the tool's name and the caller's ``arguments``."""

    # 选项原样转给 run()：写错的词由它拒，可拒收要说调用者写的那个工具（git status 写作 git_status）。
    refuse_told(reader.name.replace(" ", "_"), options)
    reader.command = shlex.join([*reader.name.split(), *(os.fspath(word) for word in arguments)])
    return run(command, show=reader, **options)


def program(name: str) -> str:
    """Prefer the tool installed beside this interpreter, whatever ``cwd`` belongs to."""

    # ``which`` knows that the file is called ruff.exe on Windows.
    return shutil.which(name, path=str(Path(sys.executable).parent)) or name


def base(options: Options) -> Path:
    return Path(options.get("cwd") or Path.cwd()).absolute()


def relative(path: str, root: Path) -> str:
    if not os.path.isabs(path):
        return path
    try:
        return os.path.relpath(path, root)
    except ValueError:
        # On Windows there is no way from one drive to another.
        return path


def refuse(arguments: Iterable[Argument], words: Mapping[str, str]) -> None:
    """Reject options that would change the output into something the reader cannot read."""

    for argument in arguments:
        text = os.fspath(argument)
        if text == "--":
            return
        advice = words.get(text.partition("=")[0])
        if advice is not None:
            raise ValueError(f"{text}：{advice}")
