"""按参数名给值：值的 JSON Schema，与照 Python 的绑定规则把值排成一条命令的位置参数与关键字参数。

按名字给值的有两处：逐命令路由（``POST /objects/{object_id}/commands/{name}``）的请求体，与协议信封的 ``values``
形式（页面、Node 与生成的 TypeScript 句柄发的就是它）。规则只住在这里（:ref:`裸 HTTP：/docs 也从描述生成`）：空位补的是
描述里 Python 的默认值，客户端不再各自排位。“省略”是这个键不在；``null`` 是一个值，照传。
MCP 与 Typer 同样按名字收参数，经句柄的 ``invoke_named`` 保留显式值与省略，交到执行的一侧再排。
排位要真实的描述与真实的默认值，拥有这两样的是 Runtime，所以规则住在这里（:ref:`子包之间的方向`）：HTTP 的服务端与
``LocalTransport`` 都拿 Runtime 的描述来用它；线上描述的默认值只是展示，不参与执行。
"""

from collections.abc import Callable, Mapping
from typing import Any, cast

from hypermorph.objects.descriptors import CommandDescriptor, ParameterDescriptor
from hypermorph.objects.display import display_value

from .lifecycle import CommandArgumentsError

type Refer = Callable[[Mapping[str, Any] | None], dict[str, Any]]


def _as_is(schema: Mapping[str, Any] | None) -> dict[str, Any]:
    return dict(schema or {})


def arguments_schema(command: CommandDescriptor, refer: Refer = _as_is) -> dict[str, Any]:
    """按参数名写的值的 JSON Schema：一个对象，每个参数一项，不收参数表之外的名字。

    描述里可变参数的 schema 说的是单个元素；按名字给值时可变位置参数给一个数组、可变关键字参数给一个对象，
    与 :func:`command_arguments` 收的形状相同。没有默认值的普通参数必填。

    :param refer: 取一个参数 schema 的写法。描述里的引用写成 ``#/$defs/X``；读者把共享定义放在别处时（OpenAPI 的
        组件）由它改写引用，默认原样复制，读者在这份 schema 的根上带 ``$defs``。
    """

    return {
        "type": "object",
        "properties": {parameter.name: _parameter_schema(parameter, refer) for parameter in command.parameters},
        "required": [parameter.name for parameter in command.parameters if parameter.required],
        "additionalProperties": False,
    }


def _parameter_schema(parameter: ParameterDescriptor, refer: Refer) -> dict[str, Any]:
    schema = refer(parameter.value_schema)
    if parameter.kind == "var_positional":
        schema = {"type": "array", "items": schema}
    elif parameter.kind == "var_keyword":
        schema = {"type": "object", "additionalProperties": schema}
    elif parameter.has_default:
        schema = {**schema, "default": display_value(parameter.default)}
    if parameter.description:
        schema = {**schema, "description": parameter.description}
    return schema


def command_arguments(command: CommandDescriptor, values: Mapping[str, object]) -> tuple[tuple[object, ...], dict[str, object]]:
    """排好位置：只能按位置传的参数按位置；填写了可变位置参数时，它前面的普通参数也按位置；其余按关键字。

    按位置传的参数不能留空位：空位后面的值会落进空位里那个参数，所以前面省略的补上描述里的默认值，没有默认值时拒绝。
    参数表里没有的名字同样拒绝，写错的名字不能悄悄丢掉。可变位置参数给一个数组，可变关键字参数给一个对象。

    :raises CommandArgumentsError: 名字不在参数表里、空位没有默认值，或可变参数给的不是数组、对象（映射为 400）。
    """

    parameters = command.parameters
    known = {parameter.name for parameter in parameters}
    stray = [name for name in values if name not in known]
    if stray:
        raise CommandArgumentsError(f"{command.name} has no parameter {', '.join(stray)}")

    items = _variadic_items(command, values)
    by_position = [parameter for parameter in parameters if parameter.kind == "positional_only" or (items and parameter.kind == "positional_or_keyword")]
    return (*_positional(command, values, by_position, items), *items), _keywords(command, values, by_position)


def _positional(command: CommandDescriptor, values: Mapping[str, object], by_position: list[ParameterDescriptor], items: list[object]) -> list[object]:
    # 填写了可变位置参数时，它前面的每一个位置都要有值；否则排到最后一个给了值的位置为止。
    filled = len(by_position) if items else max((index + 1 for index, parameter in enumerate(by_position) if parameter.name in values), default=0)
    args: list[object] = []
    for parameter in by_position[:filled]:
        if parameter.name in values:
            args.append(values[parameter.name])
        elif parameter.has_default:
            args.append(parameter.default)
        else:
            raise CommandArgumentsError(f"{command.name} needs {parameter.name} before the values after it")
    return args


def _variadic_items(command: CommandDescriptor, values: Mapping[str, object]) -> list[object]:
    variadic = next((parameter for parameter in command.parameters if parameter.kind == "var_positional"), None)
    if variadic is None or variadic.name not in values:
        return []
    given = values[variadic.name]
    if not isinstance(given, list):
        raise CommandArgumentsError(f"{command.name}: {variadic.name} takes an array")
    return cast(list[object], given)


def _merge_variadic(command: CommandDescriptor, parameter: ParameterDescriptor, value: object, kwargs: dict[str, object], by_position: list[ParameterDescriptor]) -> None:
    if not isinstance(value, dict):
        raise CommandArgumentsError(f"{command.name}: {parameter.name} takes an object")
    # 普通参数被 *args 前的补位占住，也不能在 **kwargs 中再给；
    # 位置专用参数却允许同名键落进 **kwargs，Python 本身如此绑定。
    occupied = {item.name for item in by_position if item.kind != "positional_only"}
    duplicate = value.keys() & (kwargs.keys() | occupied)
    if duplicate:
        raise CommandArgumentsError(f"{command.name} got multiple values for {', '.join(sorted(duplicate))}")
    kwargs.update(cast(dict[str, object], value))


def _keywords(command: CommandDescriptor, values: Mapping[str, object], by_position: list[ParameterDescriptor]) -> dict[str, object]:
    kwargs: dict[str, object] = {}
    for parameter in command.parameters:
        if parameter.name not in values or parameter in by_position or parameter.kind == "var_positional":
            continue
        value = values[parameter.name]
        if parameter.kind == "var_keyword":
            _merge_variadic(command, parameter, value, kwargs, by_position)
        else:
            kwargs[parameter.name] = value
    return kwargs
