"""``python -m hypermorph.store <命令> 模块:名字``：Alembic 的日常命令，接上应用模块里的那一份存储说明。

命令转给 :mod:`hypermorph.store.alembic` 的同名函数；库的路径、管哪几个类、迁移在哪里都从存储说明来，不另写
``alembic.ini``（:ref:`跨版本：库活过程序的版本` 的“迁移目录与命令”）。``backup`` 在服务没开时拷出一份，转给
:func:`~hypermorph.store.database.backup_database`（:ref:`存储对象::拷走一份`）。预期的失败（比较出差异、库被攥着、
迁移目录或备份目标已经存在、库文件不在、版本写错）写一句话到标准错误，以 1 退出。
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from alembic.util import CommandError

from hypermorph._references import resolve
from hypermorph.content import ContentLockedError

from .alembic import check, downgrade, history, init, revision, stamp, upgrade
from .database import backup_database
from .errors import StoreLockedError, StoreUnversionedError
from .spec import StoreSpec


def resolve_spec(reference: str) -> StoreSpec:
    """按 ``模块:名字`` 找到存储说明，例如 ``hypermorph.examples.on_call.application:STORE``。

    :raises ValueError: 写法不对，或那个名字不是 :class:`~hypermorph.store.spec.StoreSpec`。
    """

    return resolve(reference, StoreSpec, what="store spec", example="my_app.application:STORE")


def main(argv: list[str] | None = None) -> int:
    arguments = _parser().parse_args(argv)
    try:
        _run(arguments)
    except (CommandError, StoreLockedError, StoreUnversionedError, ContentLockedError, FileExistsError, FileNotFoundError, ValueError) as error:
        print(f"error: {error}", file=sys.stderr)
        if isinstance(error, StoreLockedError) and arguments.command == "backup":
            # 在线存储持有生命周期租约时，由存储对象在服务进程内完成一致备份。
            print("if a running service holds it, press backup on that service's store object instead", file=sys.stderr)
        return 1
    return 0


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m hypermorph.store", description="Alembic 的日常命令，接上一份存储说明。")
    commands = parser.add_subparsers(dest="command", required=True)
    for name, text in (
        ("init", "建迁移目录：env.py、script.py.mako 与 versions/"),
        ("revision", "在临时空库上把迁移升到最新，与类比较，生成下一份迁移脚本"),
        ("upgrade", "先备份，再把库升到目标版本（默认 head）"),
        ("downgrade", "先备份，再把库降到目标版本"),
        ("stamp", "只在库里记下版本（默认 head），不动表与行：由人确认已有的表就是那一版迁移建出来的样子"),
        ("check", "迁移脚本与类是否一致"),
        ("history", "迁移历史"),
        ("backup", "服务没开时把库拷成一个独立的文件；服务开着时按它的存储对象的 backup"),
    ):
        sub = commands.add_parser(name, help=text)
        sub.add_argument("spec", help="存储说明，写作 模块:名字")
        if name == "revision":
            sub.add_argument("-m", "--message", default=None)
            sub.add_argument("--rev-id", default=None)
        if name in ("upgrade", "stamp"):
            sub.add_argument("target", nargs="?", default="head")
        if name == "downgrade":
            sub.add_argument("target")
        if name == "backup":
            sub.add_argument("destination", help="备份文件的路径；已经在了就拒绝")
            sub.add_argument("--contents", type=Path, default=None, help="内容仓的根目录：行里引用了内容时必须给，字节拷进 目标.content/")
    return parser


def _run(arguments: argparse.Namespace) -> None:
    spec = resolve_spec(arguments.spec)
    match arguments.command:
        case "init":
            print(f"建好了迁移目录 {init(spec.migrations)}")
        case "revision":
            print(f"生成了 {revision(spec, arguments.message, rev_id=arguments.rev_id)}，请读一遍再升级")
        case "upgrade" | "downgrade" | "stamp":
            step = {"upgrade": upgrade, "downgrade": downgrade, "stamp": stamp}[arguments.command]
            saved = step(spec, arguments.target)
            print(f"库在 {arguments.target}" + ("" if saved is None else f"；改之前的备份：{saved}"))
        case "check":
            check(spec)
            print("迁移脚本与类一致")
        case "history":
            history(spec)
        case "backup":
            contents = None if arguments.contents is None else arguments.contents.absolute()
            print(f"备份写在 {backup_database(spec, Path(arguments.destination).absolute(), contents=contents)}")


if __name__ == "__main__":
    sys.exit(main())
