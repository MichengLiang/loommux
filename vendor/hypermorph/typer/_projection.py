"""``TyperProjection``：已知描述与按次借出对象的工厂，生成一份可挂接、无需连接的命令树。"""

import typer

from hypermorph.clients.help import terminal_object_help
from hypermorph.objects.descriptors import ObjectDescriptor
from hypermorph.oneshot.names import SNAPSHOT_HELP, WATCH_HELP, check_names, cli_name

from ._execution import OpenObject
from ._tree import command_callback, kept_lines, snapshot_callback, watch_callback


def _group() -> None:
    # 强制保留命令组：只有一条领域命令时，也不能让 Typer 把它折成根命令。
    pass


class TyperProjection:
    """已知描述与按次借出对象的工厂，生成一份可挂接、无需连接的命令树。"""

    def __init__(self, descriptor: ObjectDescriptor, *, open_object: OpenObject) -> None:
        check_names(descriptor)
        self._app = typer.Typer(callback=_group, help=kept_lines(terminal_object_help(descriptor)), no_args_is_help=True, rich_markup_mode=None)
        for command in descriptor.commands:
            self._app.command(name=cli_name(command.name))(command_callback(descriptor, command, open_object))
        self._app.command(name="snapshot", help=SNAPSHOT_HELP)(snapshot_callback(descriptor, open_object))
        self._app.command(name="watch", help=WATCH_HELP)(watch_callback(descriptor, open_object))

    @property
    def app(self) -> typer.Typer:
        """同一份 Typer 命令组，可由应用 add_typer 挂到自己的分组。"""
        return self._app
