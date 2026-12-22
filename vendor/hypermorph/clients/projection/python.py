"""Python 源码投影：一个应用的客户端模块，每个领域类一组状态类型与具体句柄。

生成的句柄就是契约（见 :ref:`具体句柄就是契约`），模块因此只用 Python 声明表达
领域事实，类型按真实名字从定义模块导入。模块不使用延迟注解：注解在导入时
求值，句柄读回的就是真实类型，导入不了的名字也在导入时报告。

Signature 负责参数分隔符，默认值生成器负责可执行表达式。两份职责分开，
因此领域对象的展示 repr 不会被误当成客户端模块中的 Python 程序。
"""

from __future__ import annotations

import inspect
import re
from dataclasses import fields, is_dataclass
from datetime import date, time
from decimal import Decimal
from enum import Enum
from typing import Any
from uuid import UUID

from hypermorph.objects.contracts import type_expression
from hypermorph.objects.descriptors import CommandDescriptor
from hypermorph.objects.help import command_help, object_help
from hypermorph.objects.live import LiveObject
from hypermorph.objects.reflection import describe_type

from ..handle import ObjectHandle
from .domains import handle_commands, projected_domains

# 生成物的格式归生成器：同一份文本在哪个项目里都一样，使用方的 lint 与格式化器不去改它、不去拦它（:ref:`生成物写在哪里、怎样核对`）。
# 写在模块说明之前：格式化器在说明后面留一个空行，豁免写在后面，那一处仍会被改。
_EXEMPTIONS = ("# ruff: noqa", "# fmt: off")
_BANNER = '"""领域类的具体句柄与状态类型；由 hypermorph.clients.python_projection 生成，领域改动后重新生成，不要手改。"""'
# 生成代码可能用到的导入头名字与所在模块；领域类型不能与它们同名。
_HEADER = {
    **dict.fromkeys(("Annotated", "Any", "Literal", "TypedDict", "cast"), "typing"),
    **dict.fromkeys(("ObjectHandle", "UpdateMode"), "hypermorph"),
}
_HANDLE_MEMBERS = frozenset(name for name in dir(ObjectHandle) if not name.startswith("_"))


class _PythonNames:
    """生成源码引用的类型；每个名字从定义它的模块导入一次。"""

    def __init__(self, reserved: frozenset[str]) -> None:
        self.imports: dict[str, set[str]] = {}
        self._sources = dict.fromkeys(reserved | _HEADER.keys(), "the generated module")

    def header(self, name: str) -> str:
        """登记一个导入头名字并原样返回，生成代码用到它时调用。"""

        self.imports.setdefault(_HEADER[name], set()).add(name)
        return name

    def annotation(self, value: object) -> str:
        rendered = type_expression(value, self._name)
        # type_expression 自己写出 Any 与 Literal，不经过 _name。
        for name in ("Any", "Literal"):
            if re.search(rf"\b{name}\b", rendered):
                self.header(name)
        return rendered

    def update_mode(self, annotation: str, mode: str) -> str:
        return f"{self.header('Annotated')}[{annotation}, {self.header('UpdateMode')}({mode!r})]"

    def _name(self, value: object) -> str:
        if isinstance(value, str):
            raise ValueError(f"resolve forward annotation before projection: {value}")
        module = getattr(value, "__module__", None)
        name = getattr(value, "__qualname__", getattr(value, "__name__", None))
        if module is None or name is None or "<locals>" in name:
            raise ValueError(f"projection requires an importable type: {value!r}")
        if module == "builtins":
            return name
        # 嵌套类经外层类访问，导入的是外层名字。
        imported = name.split(".", 1)[0]
        source = self._sources.setdefault(imported, module)
        if source != module:
            raise ValueError(f"projection would import {imported!r} from both {source} and {module}; rename one of them")
        self.imports.setdefault(module, set()).add(imported)
        return name

    def default(self, value: object) -> str:
        if isinstance(value, Enum):
            return f"{self.annotation(type(value))}.{value.name}"
        if isinstance(value, (date, time)):
            return f"{self.annotation(type(value))}.fromisoformat({value.isoformat()!r})"
        if isinstance(value, (Decimal, UUID)):
            return f"{self.annotation(type(value))}({str(value)!r})"
        if value is None or isinstance(value, (str, int, float, bool)):
            return repr(value)
        return self._compound_default(value)

    def _compound_default(self, value: object) -> str:
        if is_dataclass(value) and not isinstance(value, type):
            arguments = ", ".join(f"{f.name}={self.default(getattr(value, f.name))}" for f in fields(value) if f.init)
            return f"{self.annotation(type(value))}({arguments})"
        if isinstance(value, dict):
            items = ", ".join(f"{self.default(k)}: {self.default(v)}" for k, v in value.items())
            return "{" + items + "}"
        if isinstance(value, (list, tuple)):
            items = ", ".join(self.default(item) for item in value)
            if isinstance(value, list):
                return f"[{items}]"
            return f"({items}{',' if len(value) == 1 else ''})"
        raise ValueError(f"projection requires a representable default: {value!r}")


def _docstring(text: str, indent: str) -> list[str]:
    """把说明写成三引号字面量，``help()`` 与源码读到的是同一段文字。"""

    if not text:
        return []
    body = text.replace("\\", "\\\\").replace('"""', '\\"""')
    first, *rest = body.splitlines()
    if not rest and not first.endswith('"'):
        return [f'{indent}"""{first}"""']
    return [
        f'{indent}"""{first}',
        *(f"{indent}{line}" if line else "" for line in rest),
        f'{indent}"""',
    ]


class _Source:
    """一段源码表达式；Signature 用 ``repr`` 写出注解与默认值，原样交出这段源码。"""

    def __init__(self, text: str) -> None:
        self._text = text

    def __repr__(self) -> str:
        return self._text


def _signature(command: CommandDescriptor, receiver: str, names: _PythonNames) -> str:
    parameters = [inspect.Parameter(receiver, inspect.Parameter.POSITIONAL_ONLY)]
    for parameter in command.parameters:
        parameters.append(
            inspect.Parameter(
                parameter.name,
                getattr(inspect.Parameter, parameter.kind.upper()),
                default=_Source(names.default(parameter.default)) if parameter.has_default else inspect.Parameter.empty,
                annotation=_Source(names.annotation(parameter.type_hint)),
            )
        )
    return str(inspect.Signature(parameters))


def _method(command: CommandDescriptor, definitions: dict[str, Any] | None, names: _PythonNames) -> list[str]:
    receiver = "self"
    parameter_names = {p.name for p in command.parameters}
    while receiver in parameter_names:
        receiver = "_handle" if receiver == "self" else receiver + "_"
    arguments = []
    for parameter in command.parameters:
        name = parameter.name
        argument = {
            "var_positional": f"*{name}",
            "var_keyword": f"**{name}",
            "keyword_only": f"{name}={name}",
        }.get(parameter.kind, name)
        arguments.append(argument)
    signature = _signature(command, receiver, names)
    result = names.annotation(command.return_type)
    call = ", ".join([repr(command.name), *arguments])
    return [
        "",
        f"    async def {command.name}{signature} -> {result}:",
        *_docstring(command_help(command, definitions), "        "),
        f"        return {names.header('cast')}({result}, await {receiver}.invoke_value({call}))",
    ]


def _python_domain(domain: type[LiveObject], names: _PythonNames) -> list[str]:
    descriptor = describe_type(domain)
    commands = handle_commands(descriptor, _HANDLE_MEMBERS, "Python")
    state_name, handle_name = f"{domain.__name__}State", f"{domain.__name__}Handle"
    state = [f"class {state_name}({names.header('TypedDict')}):"]
    for field in descriptor.fields:
        annotation = names.annotation(field.type_hint)
        if field.update_mode != "replace":
            annotation = names.update_mode(annotation, field.update_mode)
        state.append(f"    {field.name}: {annotation}")
    if not descriptor.fields:
        state.append("    pass")
    body = _docstring(text, "    ") if (text := object_help(descriptor)) else []
    if domain.public_errors:
        errors = ", ".join(names.annotation(error) for error in domain.public_errors)
        body.append(f"    _public_errors = ({errors},)")
    for command in commands:
        body.extend(_method(command, descriptor.schema_definitions, names))
    handle = [
        f"class {handle_name}({names.header('ObjectHandle')}[{state_name}], domain={names.annotation(domain)}):",
        *(body or ["    pass"]),
    ]
    return [*state, "", "", *handle]


def python_projection(*domains: type[LiveObject]) -> str:
    """生成一个应用的客户端模块：每个领域类一组具体状态类型与句柄。

    许多小对象的应用里同一类型对应许多实例，所以一个应用发布一份模块；全部
    领域类共享一份导入头，同一个名字只导入一次。

    :param domains: 应用的领域类，至少一个；类名在模块里必须唯一。
    :raises ValueError: 没有领域类、类名重复、命令与句柄成员同名、两个模块的
        类型同名，或类型与默认值无法写成源码。
    """

    projected = projected_domains(domains)
    generated = {f"{domain.__name__}{kind}" for domain in projected for kind in ("State", "Handle")}
    names = _PythonNames(frozenset(generated))
    sections = [_python_domain(domain, names) for domain in projected]
    body = [line for section in sections for line in (*section, "", "")][:-2]
    imports = [f"from {module} import {', '.join(sorted(imported))}" for module, imported in names.imports.items()]
    return "\n".join([*_EXEMPTIONS, _BANNER, "", *imports, "", "", *body, ""])
