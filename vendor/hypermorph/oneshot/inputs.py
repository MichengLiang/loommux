"""终端的词法模式：一种参数形状从一条 shell 参数怎样输入，以及 JSON 输入的解码。

规则本身写在 docs/reference/typer.rst 的“词法输入模式”。

Typer 投影、一次性投影的生成器与运行器都从这里取规则，规则只有一份。只导入标准库：一次性的运行器每次调用都导入它
（docs/explanation/one-shot-terminal.rst）。规则只认 schema 字典，不认描述类型：运行器手里是线上描述的 JSON。
"""

from __future__ import annotations

import json
import math
from collections.abc import Mapping
from typing import Any, Literal, cast

type Mode = Literal["string", "integer", "number", "boolean", "JSON"]

_SCALARS: frozenset[str] = frozenset({"string", "integer", "number", "boolean"})


def _scalar(schema: Mapping[str, Any]) -> Mode | None:
    kind = schema.get("type")
    # type 也可以是一个数组（例如 ["string", "null"]），那是联合，按 JSON 处理。
    return cast(Mode, kind) if isinstance(kind, str) and kind in _SCALARS else None


def _dereference(schema: Mapping[str, Any], definitions: Mapping[str, Any] | None) -> Mapping[str, Any] | None:
    """沿 ``$ref`` 取到真正的形状；联合、递归或非本地引用交回 ``None``。"""
    seen: set[str] = set()
    while "$ref" in schema and not schema.keys() & {"anyOf", "oneOf"}:
        reference = schema["$ref"]
        if not isinstance(reference, str) or not reference.startswith("#/$defs/") or reference in seen:
            return None
        seen.add(reference)
        key = reference.removeprefix("#/$defs/").replace("~1", "/").replace("~0", "~")
        schema = (definitions or {}).get(key, {})
    return schema


def _nullable_scalar(schema: Mapping[str, Any], has_default: bool) -> Mode | None:
    """可空形状里只剩一种标量、且省略已经表达了 ``null`` 时，按那个标量输入。

    这是 ``--cwd /tmp`` 而不是 ``--cwd '"/tmp"'`` 的来路：剩下的唯一分支不会与另一种类型
    混淆。必填可空没有这个出口——那时 ``null`` 与省略分不开，仍要写完整 JSON。
    """
    if not has_default:
        return None
    branches = schema["anyOf"] if "anyOf" in schema else schema["oneOf"]
    remaining = [branch for branch in branches if branch.get("type") != "null"]
    return _scalar(remaining[0]) if len(remaining) == 1 else None


def input_mode(kind: str, schema: Mapping[str, Any] | None, *, has_default: bool, definitions: Mapping[str, Any] | None) -> Mode:
    """一个参数按哪种词法模式输入。

    :param kind: 参数种类的小写名称（``positional_or_keyword``、``var_positional`` ……）。
    :param schema: 参数的值 schema；可变参数是单个元素的。
    :param has_default: 调用方可不可以省略它。
    :param definitions: 描述的共享定义，``$ref`` 指向它们。
    """
    if kind in {"var_positional", "var_keyword"}:
        return "JSON"
    shape = _dereference(schema or {}, definitions)
    if shape is None:
        return "JSON"
    if "anyOf" in shape or "oneOf" in shape:
        return _nullable_scalar(shape, has_default) or "JSON"
    return _scalar(shape) or "JSON"


def _constant(value: str) -> object:
    raise ValueError(f"{value} is not a JSON value")


def _number(value: str) -> float:
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("JSON number must be finite")
    return number


def json_input(kind: str, text: str) -> object:
    """解码 JSON 模式的一个选项值：标准 JSON，不收 ``NaN``、``Infinity`` 与 Python 字面量；可变参数的外层形状在这里拒绝。"""
    value = json.loads(text, parse_constant=_constant, parse_float=_number)
    if kind == "var_positional" and not isinstance(value, list):
        raise ValueError("variadic positional input takes a JSON array")
    if kind == "var_keyword" and not isinstance(value, dict):
        raise ValueError("variadic keyword input takes a JSON object")
    return value
