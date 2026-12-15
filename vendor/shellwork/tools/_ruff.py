"""``ruff check`` and its JSON report."""

from __future__ import annotations

import json
from collections import Counter
from typing import Unpack

from shellwork.job import Job
from shellwork.report import Reader, Report
from shellwork.tools._start import Argument, Options, base, program, refuse, relative, start

_TEXT = '要看它自己的文字，用 shellwork.run("ruff check …")'
_REFUSED = {
    "--output-format": f"这里要用 JSON 读报告；{_TEXT}",
    "--statistics": '按规则计数写在报告的第一行；要看它自己的文字，用 shellwork.run("ruff check --statistics …")',
    "--diff": f"它不交报告；{_TEXT}",
    "--watch": f"它不会结束；{_TEXT}",
}


def ruff(*arguments: Argument, **options: Unpack[Options]) -> Job:
    """Run ``ruff check`` with these arguments, and read its report.

    ``ruff("src", "--select", "F", cwd=project)`` is ``ruff check src --select F``;
    writing the ``check`` yourself is fine too.  ``ruff format`` has no report: use
    ``shellwork.run``.  Options are those of :func:`shellwork.run`.

    ``report.data`` is the list ruff writes as JSON: ``code``, ``message``,
    ``filename`` (absolute), ``location`` and ``end_location`` (``row`` and
    ``column`` from 1), ``fix``, ``url``.

    As of ruff 0.17.7, a project that configures nothing gets some 400 rules across
    dozens of prefixes; of the E rules only ``E722`` and ``E902`` are among them.
    What you rely on belongs in ``select``.
    """

    words = list(arguments)
    if words and words[0] == "check":
        del words[0]
    if words and words[0] == "format":
        raise ValueError('ruff() 是 ruff check；格式化用 shellwork.run("ruff format …")')
    refuse(words, _REFUSED)
    root = base(options)

    def parse(job: Job) -> Report:
        found = json.loads(job.stdout)
        counts = Counter(item["code"] or "语法错误" for item in found)
        fixable = sum(1 for item in found if item.get("fix"))
        summary = f"ruff · {len(found)} 条" + (f"（{fixable} 条可自动修）" if fixable else "")
        top = " ".join(
            code if times == 1 else f"{code}×{times}" for code, times in counts.most_common()
        )
        return Report(
            f"{summary}：{top}" if found else "ruff · 没有问题",
            found,
            [
                f"{relative(item['filename'], root)}:{item['location']['row']}"
                f":{item['location']['column']} {item['code'] or '语法错误'} {item['message']}"
                for item in found
            ],
        )

    command = [program("ruff"), "check", "--output-format", "json", *words]
    return start(command, words, Reader("ruff", parse, ended=(0, 1)), options)
