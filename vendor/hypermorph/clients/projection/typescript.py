"""TypeScript 的领域值与调用形状：每条命令最多一个实参，是按参数名的对象。"""

from __future__ import annotations

import json
import re
import types
from collections.abc import Callable
from dataclasses import is_dataclass
from datetime import date, datetime, time
from decimal import Decimal
from enum import Enum
from importlib.resources import files
from typing import (
    Annotated,
    Literal,
    TypeAliasType,
    Union,
    get_args,
    get_origin,
    get_type_hints,
    is_typeddict,
)
from uuid import UUID

from hypermorph.clients.contracts import contract_id
from hypermorph.objects.descriptors import CommandDescriptor, ObjectDescriptor
from hypermorph.objects.live import LiveObject
from hypermorph.objects.reflection import describe_type

from .domains import handle_commands, projected_domains

_BANNER = "// 由 hypermorph.clients.typescript_projection 从领域类生成；领域改动后重新生成，不要手改。"
# 生成的代码自己要用的名字：导入的两个类型与 TypeScript 的全局类型。领域里同名的类型导出以后会在模块里遮住它们。
_USED = frozenset({"ObjectHandle", "HandleContract", "Array", "Promise"})
# 声明里起过的名字（类型的名字与标记的名字）的联合；前端那张表写成 Matching<DeclaredName>，键写错由 tsc 指出。
_DECLARED_NAME = "DeclaredName"
# 往下一层仍是 schema 的键，按 JSON Schema 的结构走。别的键装的是值（default、examples、enum……）或关键字的参数，
# 值里可以有任何键，包括同名的 marks；properties 的键是字段名，字段也可以叫 marks、default。
_SCHEMA_MAPS = frozenset({"properties", "patternProperties", "$defs"})
_SCHEMA = frozenset({"items", "additionalProperties", "not", "contains"})
_SCHEMA_LISTS = frozenset({"anyOf", "oneOf", "allOf", "prefixItems"})
# Node 句柄上命令不能用的名字。清单由 javascript/build.mjs 从运行时的 ObjectHandle 推出
# （node/index.js 的 handleMemberNames），build --check 守着它与代码一致；这里只读，不另写一份。
_NODE_HANDLE_MEMBERS = frozenset(json.loads(files("hypermorph").joinpath("javascript/node/handle-members.json").read_text(encoding="utf-8")))
# ECMAScript 的标识符：首字符是 Unicode 字母、$ 或 _，其后还可以是数字与组合字符。
_IDENTIFIER = re.compile(r"(?:[^\W\d]|\$)[\w$]*")


class _TypeScriptTypes:
    """一个模块里的 TypeScript 类型：起了名字的类型写成同名的 ``export type``，用到的地方只写名字。

    起了名字的是 ``type`` 语句的别名、TypedDict、dataclass 与枚举，与描述里写进定义 ``name`` 键的是同一批
    （:ref:`起名字`）：前端那张表以这些名字为键，名字在生成的模块里是一个真实的类型。

    按名字引用，递归的别名（``type Fields = dict[str, FieldValue | list[FieldValue]]``、
    ``type FieldValue = str | Fields``）才写得完：展开到值里再继续投影，会沿着环一直展开下去。
    Python 投影同样按名字引用，两份句柄读起来一致。
    """

    def __init__(self, reserved: frozenset[str] = frozenset()) -> None:
        self._reserved = reserved
        self._named: dict[str, type | TypeAliasType] = {}
        self._declarations: dict[str, str] = {}

    @property
    def declarations(self) -> list[str]:
        return list(self._declarations.values())

    def of(self, annotation: object) -> str:
        if isinstance(annotation, TypeAliasType):
            return self._name(annotation, lambda: self.of(annotation.__value__))
        origin, arguments = get_origin(annotation), get_args(annotation)
        if origin is Annotated:
            # 约束是值的形状，不是 TypeScript 类型；与 Python 投影一样只写里面的类型。
            return self.of(arguments[0])
        if origin is not None:
            return self._generic(origin, arguments)
        if annotation is None or annotation is type(None):
            return "null"
        if annotation in {str, int, float, bool}:
            return {str: "string", int: "number", float: "number", bool: "boolean"}[annotation]
        if annotation in {date, datetime, time, Decimal, UUID}:
            return "string"
        if isinstance(annotation, type) and issubclass(annotation, Enum):
            return self._name(annotation, lambda: " | ".join(json.dumps(v.value, ensure_ascii=False) for v in annotation))
        if isinstance(annotation, type) and (is_typeddict(annotation) or is_dataclass(annotation)):
            return self._name(annotation, lambda: self._record(annotation))
        return "unknown"

    def _name(self, named: type | TypeAliasType, value: Callable[[], str]) -> str:
        name = named.__name__
        known = self._named.get(name)
        if known is not None:
            if known is not named:
                raise ValueError(f"projection needs one TypeScript name per type, found {name!r} from both {known.__module__} and {named.__module__}")
            return name
        if name in self._reserved:
            raise ValueError(f"type {named.__module__}.{name} collides with a name the generated module uses: {name!r}")
        # 先登记再投影它的值：值里引用回这个类型时（递归的别名、自己套自己的记录），直接写名字。
        self._named[name] = named
        self._declarations[name] = f"export type {name} = {value()};"
        return name

    def _record(self, annotation: object) -> str:
        optional = getattr(annotation, "__optional_keys__", ())
        return "{ " + "; ".join(f"{_property(name)}{'?' if name in optional else ''}: {self.of(value)}" for name, value in get_type_hints(annotation).items()) + " }"

    def _generic(self, origin: object, arguments: tuple[object, ...]) -> str:
        if origin in {Union, types.UnionType}:
            return " | ".join(self.of(a) for a in arguments)
        if origin is Literal:
            return " | ".join(json.dumps(a, ensure_ascii=False) for a in arguments)
        if origin in {list, tuple}:
            if origin is tuple and arguments and arguments[-1] is not Ellipsis:
                return "[" + ", ".join(self.of(a) for a in arguments) + "]"
            return f"Array<{self.of(arguments[0])}>" if arguments else "unknown[]"
        if origin is dict:
            # 索引签名而不是 Record<string, V>：Record 是映射类型的别名，递归的别名经过它会被 tsc 判为
            # 循环引用自己（TS2456）；索引签名的成员类型延迟求值，两者对读者是同一个意思。
            return f"{{ [key: string]: {self.of(arguments[1])} }}"
        return "unknown"


def _method(name: str) -> str:
    # 接口里 new(...) 是构造签名，不是叫 new 的方法；写成字符串字面量才是方法。别的名字作属性名都无妨。
    return json.dumps(name) if name == "new" else name


def _property(name: str) -> str:
    # TypedDict 的键可以不是 JavaScript 标识符（函数式写法里的 "a-b"）；这时写成字符串字面量。
    return name if _IDENTIFIER.fullmatch(name) else json.dumps(name, ensure_ascii=False)


def _parameters(command: CommandDescriptor, types_: _TypeScriptTypes) -> str:
    """命令的参数写成一个按参数名的对象，原样作为信封的 ``values`` 发出，由服务端照描述排位。

    按位置写，插进一个参数就让后面同型的参数悄悄错开一格，tsc 看不出来；JavaScript 没有关键字参数，
    按名字传就是一个对象。``*args`` 按名字给数组，``**kwargs`` 按名字给对象，与表单填值的写法相同。
    """

    if not command.parameters:
        return ""
    members, required = [], False
    for p in command.parameters:
        annotation = types_.of(p.type_hint)
        if p.kind == "var_positional":
            members.append(f"{_property(p.name)}?: Array<{annotation}>")
        elif p.kind == "var_keyword":
            members.append(f"{_property(p.name)}?: {{ [key: string]: {annotation} }}")
        else:
            members.append(f"{_property(p.name)}{'' if p.required else '?'}: {annotation}")
            required |= p.required
    return f"values{'' if required else '?'}: {{ {'; '.join(members)} }}"


def _typescript_domain(domain: type[LiveObject], types_: _TypeScriptTypes) -> list[str]:
    descriptor = describe_type(domain)
    state = f"{domain.__name__}State"
    lines = [
        f"export interface {state} {{",
        *[f"  {f.name}: {types_.of(f.type_hint)};" for f in descriptor.fields],
        "}",
        f"export interface {domain.__name__}Handle extends ObjectHandle<{state}> {{",
    ]
    for command in handle_commands(descriptor, _NODE_HANDLE_MEMBERS, "Node"):
        result = "void" if command.return_type in {None, type(None)} else types_.of(command.return_type)
        lines.append(f"  {_method(command.name)}({_parameters(command, types_)}): Promise<{result}>;")
    # 生成时的契约标识；Node 取得对象时与线上描述的 contract 比较字符串，规范化只在 Python。
    contract = json.dumps({"contract": contract_id(descriptor)}, ensure_ascii=False, indent=2)
    return [
        *lines,
        "}",
        f"export const {domain.__name__}Contract: HandleContract<{domain.__name__}Handle> = {contract};",
    ]


def _collect_marks(schema: object, names: dict[str, None]) -> None:
    if not isinstance(schema, dict):
        return
    for mark in schema.get("marks", ()):
        names.setdefault(mark["mark"])
    for key, item in schema.items():
        if key in _SCHEMA_MAPS:
            for child in item.values():
                _collect_marks(child, names)
        elif key in _SCHEMA:
            _collect_marks(item, names)
        elif key in _SCHEMA_LISTS:
            for child in item:
                _collect_marks(child, names)


def _declared_names(descriptors: list[ObjectDescriptor]) -> list[str]:
    """描述里起过的名字：先是定义的 ``name``（类型的名字），再是 ``marks`` 里每个标记的名字，各照首次出现的次序。

    取自描述而不是 Python 注解：前端查表时读到的 ``shape.name`` 与标记名就是这一份，两边不会各说各的。
    """

    names: dict[str, None] = {}
    for descriptor in descriptors:
        for definition in (descriptor.schema_definitions or {}).values():
            names.setdefault(definition["name"])
    for descriptor in descriptors:
        for definition in (descriptor.schema_definitions or {}).values():
            _collect_marks(definition, names)
        for schema in (
            *(field.value_schema for field in descriptor.fields),
            *(command.return_schema for command in descriptor.commands),
            *(parameter.value_schema for command in descriptor.commands for parameter in command.parameters),
        ):
            _collect_marks(schema, names)
    return list(names)


def typescript_projection(*domains: type[LiveObject]) -> str:
    """生成一个应用的 Node 模块：每个领域类一组状态、句柄与取得对象时的契约，起了名字的类型以原名导出。

    与 :func:`hypermorph.clients.python_projection` 相同，一个应用发布一份模块，
    全部领域类共享一行导入。另导出 ``DeclaredName``：这些领域类的声明里起过的类型名与标记名的联合，
    前端那张表写成 ``Matching<DeclaredName>`` 时，键由 tsc 核对（:ref:`带到：无头层交出什么`）。

    :param domains: 应用的领域类，至少一个；类名在模块里必须唯一。
    :raises ValueError: 没有领域类、类名重复，或两个模块的类型同名、类型与生成的名字同名。
    """

    projected = projected_domains(domains)
    generated = {f"{domain.__name__}{suffix}" for domain in projected for suffix in ("State", "Handle", "Contract")}
    types_ = _TypeScriptTypes(frozenset({*_USED, _DECLARED_NAME, *generated}))
    sections = [_typescript_domain(domain, types_) for domain in projected]
    declared = _declared_names([describe_type(domain) for domain in projected])
    return "\n".join(
        [
            'import type { ObjectHandle, HandleContract } from "@hypermorph/node";',
            # 说明写在 import 之后：shadcn add 会删掉第一条语句之前的注释，装进应用的那一份（托管看板的 types.ts）也要说得出它是生成的。
            _BANNER,
            *types_.declarations,
            f"export type {_DECLARED_NAME} = {' | '.join(json.dumps(name, ensure_ascii=False) for name in declared) or 'never'};",
            *[line for section in sections for line in section],
            "",
        ]
    )
