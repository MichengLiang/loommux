"""``python -m hypermorph.clients.projection write|check 模块:名字 …``：写出或核对应用发布的投影。

每个 ``模块:名字`` 指向应用模块里的一份 :class:`~hypermorph.clients.projection.spec.ProjectionSpec`；一次可以给几份，门禁一步
核对全部应用（:ref:`生成物写在哪里、怎样核对`）。预期的失败（写法不对、取不到、两份写同一个文件、``check`` 比出过期的文件）
写一句话到标准错误，以 1 退出。说明的类住在 ``spec`` 里而不在这里：``python -m`` 执行的是本模块的新副本，类若住在这里，
应用模块导入到的与这里认得的是两个同名的类。
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from hypermorph._references import resolve

from .spec import ProjectionSpec, _stale, _write


def main(argv: list[str] | None = None) -> int:
    arguments = _parser().parse_args(argv)
    try:
        files = _files(arguments.specs)
    except ValueError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    if arguments.command == "check":
        if outdated := _stale(files):
            print(f"error: generated from older domain classes: {', '.join(map(str, outdated))}", file=sys.stderr)
            print(f"run: python -m hypermorph.clients.projection write {' '.join(arguments.specs)}", file=sys.stderr)
            return 1
        print(f"{len(files)} generated files match their domain classes")
        return 0
    for path in _write(files):
        print(f"wrote {path}")
    return 0


def _files(references: list[str]) -> dict[Path, str]:
    files: dict[Path, str] = {}
    for reference in references:
        spec = resolve(reference, ProjectionSpec, what="projection spec", example="my_app.projection:PROJECTION")
        for path, text in spec.files().items():
            if path in files:
                raise ValueError(f"{reference}: {path} is written by two specs")
            files[path] = text
    return files


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m hypermorph.clients.projection", description="写出或核对应用发布的投影。")
    commands = parser.add_subparsers(dest="command", required=True)
    for name, text in (("write", "只写与领域类此刻生成的全文不同的文件"), ("check", "只核对、不写；有过期的文件时以 1 退出")):
        sub = commands.add_parser(name, help=text)
        sub.add_argument("specs", nargs="+", metavar="模块:名字", help="应用模块里的一份 ProjectionSpec")
    return parser


if __name__ == "__main__":
    sys.exit(main())
