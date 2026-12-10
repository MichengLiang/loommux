"""将参数描述接入 Typer 的公开 Option、Signature 与 Context 接口。"""

from __future__ import annotations

import math
from collections.abc import Callable
from inspect import Parameter, Signature
from typing import Annotated, cast

import typer

from hypermorph.clients.help import parameter_help, terminal_help
from hypermorph.objects.descriptors import CommandDescriptor, ObjectDescriptor, ParameterDescriptor
from hypermorph.oneshot.inputs import json_input
from hypermorph.oneshot.names import WATCH_TIMEOUT_HELP, cli_name
from hypermorph.protocol.display import display_value

from ._execution import OpenObject, run_command, run_snapshot, run_watch
from ._inputs import input_mode


def _option(parameter: ParameterDescriptor, descriptor: ObjectDescriptor, index: int) -> Parameter:
    mode = input_mode(parameter, descriptor.schema_definitions)
    name = cli_name(parameter.name)
    declaration = f"--{name}/--no-{name}" if mode == "boolean" else f"--{name}"
    kind = {"string": str, "integer": int, "number": float, "boolean": bool, "JSON": str}[mode]
    info = typer.Option(
        declaration,
        help=parameter_help(parameter, descriptor.schema_definitions),
        show_default=str(display_value(parameter.default)) if parameter.has_default else False,
        metavar=mode.upper() if mode != "boolean" else None,
        allow_from_autoenv=False,
    )
    # CLI 的缺省值只供解析，绝不提交；required 布尔仍需要显式的正旗或反旗。
    return Parameter(
        f"value_{index}",
        Parameter.KEYWORD_ONLY,
        default=Parameter.empty if parameter.required else None,
        annotation=Annotated[kind, info],
    )


def _value(parameter: ParameterDescriptor, descriptor: ObjectDescriptor, value: object) -> object:
    if input_mode(parameter, descriptor.schema_definitions) != "JSON":
        return value
    try:
        # Typer 用 None 判断必填缺席；先保留原文字，再解码，显式 JSON null 才不被当成遗漏。
        return json_input(parameter.kind, cast(str, value))
    except ValueError as error:
        raise typer.BadParameter(str(error), param_hint=f"--{cli_name(parameter.name)}") from error


def kept_lines(text: str | None) -> str | None:
    """交给 click 的帮助：有分行的段落前面加一行 ``\\b``。

    click 把一段里的各行重新折成一行；段首单独一行 ``\\b`` 的段落照原样印（click 的写法）。说明里的列表、代码块与
    “会抛出”那一节的清单靠它保住分行。
    """

    if text is None:
        return None
    return "\n\n".join(f"\b\n{block}" if "\n" in block else block for block in text.split("\n\n"))


def command_callback(descriptor: ObjectDescriptor, command: CommandDescriptor, open_object: OpenObject) -> Callable[..., None]:
    def callback(**parsed: object) -> None:
        context = cast(typer.Context, parsed.pop("context"))
        values = {
            parameter.name: _value(parameter, descriptor, parsed[f"value_{index}"])
            for index, parameter in enumerate(command.parameters)
            if (source := context.get_parameter_source(f"value_{index}")) is not None and source.name == "COMMANDLINE"
        }
        run_command(descriptor, command, open_object, context, values)

    callback.__name__ = command.name
    callback.__doc__ = kept_lines(terminal_help(command, descriptor.schema_definitions))
    callback.__dict__["__signature__"] = Signature(
        [
            Parameter("context", Parameter.KEYWORD_ONLY, annotation=typer.Context),
            *(_option(parameter, descriptor, index) for index, parameter in enumerate(command.parameters)),
        ]
    )
    return callback


def snapshot_callback(descriptor: ObjectDescriptor, open_object: OpenObject) -> Callable[..., None]:
    def snapshot(context: typer.Context) -> None:
        run_snapshot(descriptor, open_object, context)

    return snapshot


def watch_callback(descriptor: ObjectDescriptor, open_object: OpenObject) -> Callable[..., None]:
    def watch(
        context: typer.Context,
        timeout: Annotated[float | None, typer.Option("--timeout", metavar="SECONDS", help=WATCH_TIMEOUT_HELP, show_default=False, allow_from_autoenv=False)] = None,
    ) -> None:
        if timeout is not None and (not math.isfinite(timeout) or timeout <= 0):
            raise typer.BadParameter("timeout must be a finite positive number of seconds", param_hint="--timeout")
        run_watch(descriptor, open_object, context, timeout)

    return watch
