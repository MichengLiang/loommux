"""basedpyright and its JSON report."""

from __future__ import annotations

import json
import os
import tomllib
from pathlib import Path
from typing import Any, Unpack

from shellwork.job import Job
from shellwork.report import Reader, Report
from shellwork.tools._start import Argument, Options, base, program, refuse, relative, start

_ORDER = {"error": 0, "warning": 1, "information": 2}
_REFUSED: dict[str, str] = dict.fromkeys(
    ("-w", "--watch"),
    '它不会结束，报告也就读不成；用 shellwork.run("basedpyright --watch", service=True)',
)


def basedpyright(*arguments: Argument, **options: Unpack[Options]) -> Job:
    """Run basedpyright with these arguments, and read its report.

    ``basedpyright(cwd=project)`` checks the whole project, ``basedpyright("src",
    cwd=project)`` a part of it.  ``cwd`` (or ``--project``) decides which
    configuration applies and where imports resolve, so it must carry one: a
    ``pyrightconfig.json`` or a ``[tool.basedpyright]`` in ``pyproject.toml``.
    Without it pyright walks up to some parent and checks far more, or nothing at
    all, without a word; that is refused here with a ``ValueError``.

    ``report.data`` is the ``--outputjson`` object: ``generalDiagnostics`` (``file``,
    ``severity``, ``message``, ``rule``, ``range`` counted from 0) and ``summary``.
    The rows shown count from 1, errors first.
    ``0 个文件`` in the first line means nothing was checked: a directory whose name
    starts with a dot is left out unless the project root is inside it.
    """

    root = base(options)
    refuse(arguments, _REFUSED)
    _require_configuration(_project(arguments, root))

    def parse(job: Job) -> Report:
        data = json.loads(job.stdout)
        count = data["summary"]
        found = sorted(
            data["generalDiagnostics"], key=lambda item: _ORDER.get(item["severity"], len(_ORDER))
        )
        return Report(
            f"basedpyright · 错误 {count['errorCount']} · 警告 {count['warningCount']}"
            f" · 检查了 {count['filesAnalyzed']} 个文件",
            data,
            [_row(item, root) for item in found],
        )

    command = [program("basedpyright"), "--outputjson", *arguments]
    return start(command, arguments, Reader("basedpyright", parse, ended=(0, 1)), options)


def _row(item: dict[str, Any], root: Path) -> str:
    at = item["range"]["start"] if "range" in item else {"line": 0, "character": 0}
    place = f"{relative(item['file'], root)}:{at['line'] + 1}:{at['character'] + 1}"
    # The lines after the first say why the types do not fit, indented with no-break spaces.
    message, *why = item["message"].replace("\xa0", " ").splitlines()
    first = " ".join(part for part in (place, item["severity"], item.get("rule"), message) if part)
    return "\n".join([first, *(f"    {line}" for line in why)])


def _project(arguments: tuple[Argument, ...], root: Path) -> Path:
    words = [os.fspath(argument) for argument in arguments]
    for index, word in enumerate(words):
        name, given, value = word.partition("=")
        if name in ("-p", "--project"):
            return root / (value if given else "".join(words[index + 1 : index + 2]))
    return root


def _require_configuration(project: Path) -> None:
    if project.is_file() or _configured(project):
        return
    landing = next((parent for parent in project.parents if _configured(parent)), None)
    where = f"会一路向上，按 {landing} 的配置检查" if landing else "会按默认配置检查"
    raise ValueError(
        f"{project} 没有 pyright 配置：basedpyright {where}，范围多半不是你要的。"
        "在这个目录里放一份 pyrightconfig.json，或者把 cwd 指到真正的项目根"
    )


def _configured(directory: Path) -> bool:
    if (directory / "pyrightconfig.json").is_file():
        return True
    try:
        written = tomllib.loads((directory / "pyproject.toml").read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError):
        return False
    tools = written.get("tool", {})
    return "basedpyright" in tools or "pyright" in tools
