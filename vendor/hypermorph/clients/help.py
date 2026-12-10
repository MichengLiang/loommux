"""命令与对象的 help 文字：方法说明之后，补上描述里已有的公开值约束与命令语义；对象写出类说明的全文与字段上的话。

模型在 IPython 里读 ``help(planter.water)`` 决定怎么调用；界面从同一份描述把
约束画成输入的上下界。只给模型方法说明，它就要试了才知道 7 毫升不行、
``to`` 只能是空位、收获撤不回来——界面早已知道的事，模型却要碰钉子才学到
（见 :ref:`反向推导：开发者希望写出的代码`）。这里把描述里的事实写成 help 的一节，动态句柄
与生成的类型化句柄共用这一份文字。

只写描述里有的事实：JSON Schema 关键字、``OptionsFrom`` 的来源字段、
``irreversible``、``modifies`` 与调用者参数，以及声明处为人与模型多说的话——标题、解释、单位、文法、
每个取值的标题与解释、应用自己造的标记（见 :ref:`带到：无头层交出什么` 的“说给模型的那一半”）。为屏幕多说的一句，
模型在这里同时读到；不认得的标记照实写出名字与字段，模型自己读得懂。对象的 help 另写出字段上的这些话与
字段的生命周期（``Kept``、``Resident``），看的人据此知道关掉以后这个值还在不在、更早的条目去哪里找。
动态句柄的类是 ``ObjectHandle`` 本身，pydoc 照类写的 help 与对象无关，所以动态句柄带着 :func:`dynamic_handle_help` 写成的
实例说明（见 :ref:`公共投影：动态发现与静态开发`）。
此刻哪些命令不可用随状态变化，不属于静态的 help，见 ``snapshot().unavailable``。
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from inspect import Parameter, Signature
from typing import Any, cast

from hypermorph.objects.descriptors import CommandDescriptor, FieldDescriptor, ObjectDescriptor, ParameterDescriptor
from hypermorph.objects.fields import MULTILINE_FORMAT, UNSET
from hypermorph.objects.public_values import declared_layers, declared_marks, declared_text
from hypermorph.protocol.display import display_value

from .contracts import type_name

# 随 SDK 发的标记各有一句话；其余的照实写出名字与字段。
_WORDED_MARKS = frozenset({"Unit", "Language", "ValueTitles", "ValueDescriptions"})

# 解释是写的人的原话，自带句末标点时不再补。
_SENTENCE_ENDS = ("。", "！", "？", ".", "!", "?")


def object_help(descriptor: ObjectDescriptor) -> str:
    """返回对象的 help：类说明的全文，字段上声明过的话，再加上声明了留存的字段各活多久。

    生成句柄把它写成类的 docstring，MCP 投影把它交给宿主作 ``instructions``；动态句柄的实例说明以它开头。

    :param descriptor: 对象描述。
    :returns: 没有说明、字段上没有话、也没有留存的字段时为空字符串。
    """

    sections = [descriptor.docstring] if descriptor.docstring else []
    shared = descriptor.schema_definitions or {}
    worded = [line for field in descriptor.fields for line in _field_lines(field, shared)]
    if worded:
        sections.append("\n".join(["字段：", *worded]))
    kept = [f"    {field.name}: {text}" for field in descriptor.fields if (text := field_lifecycle(field))]
    if kept:
        sections.append("\n".join(["留存的字段：", *kept]))
    return "\n\n".join(sections)


def dynamic_handle_help(descriptor: ObjectDescriptor, members: frozenset[str]) -> str:
    """动态句柄的实例说明：:func:`object_help`，一份命令索引，末尾一行句柄自带的成员。

    pydoc 遇到实例自己带一份与类不同的说明时只印 repr 与这份说明，``help(句柄)`` 读到的就是这个对象；动态句柄的命令经
    ``__getattr__`` 反射，pydoc 列不出它们，所以索引写在说明里，每条一行签名与说明的首行，完整说明照旧由 ``help(句柄.命令)``
    给出。

    :param descriptor: 对象描述。
    :param members: 句柄自带的公开成员名：与它们同名的命令经属性取到的是句柄自己的成员，索引里指向 ``invoke_value``。
    """

    sections = [text] if (text := object_help(descriptor)) else []
    lines = []
    for command in descriptor.commands:
        line = f"    {command.name}{_listed_signature(command, descriptor.schema_definitions)}"
        if command.name in members:
            line += f"（与句柄成员同名：用 invoke_value({command.name!r}, …)；help(句柄.{command.name}) 看到的是句柄自己的）"
        lines.append(line)
        if command.description:
            lines.append("        " + ("撤不回来：" if command.irreversible else "") + command.description)
    if lines:
        sections.append("\n".join(["命令（每条的完整说明用 help(句柄.命令名) 看）：", *lines]))
    sections.append("句柄自带：await snapshot() 读当前状态；async with observe() 看状态变化；await invoke(命令名, …) 取完整提交结果。")
    return "\n\n".join(sections)


class Shown:
    """交给 ``Signature`` 的注解或默认值：已经是要显示的文字，``repr`` 原样交回，不再加一层引号。"""

    def __init__(self, text: str) -> None:
        self.text = text

    def __repr__(self) -> str:
        return self.text


def returned_annotation(command: CommandDescriptor, definitions: Mapping[str, Mapping[str, Any]] | None) -> object:
    """命令签名的返回该写什么：值到动态句柄手里的样子（:ref:`公共投影：动态发现与静态开发`）。

    同进程的描述带着真实类型，动态句柄交回领域值，返回就是那个类型；跨进程的描述只剩类型名（``return_type`` 是字符串），
    动态句柄交回线上形状，返回写成 ``线上形状（类型名）``，例如 ``dict（app.Started）``。线上形状从 ``return_schema`` 读；
    与类型名一样、或者读不出来时，只写类型名。

    :returns: 真实类型，或者交给 ``Signature`` 照原样显示的 :class:`Shown`。
    """

    if not isinstance(command.return_type, str):
        return command.return_type
    wire = None if command.return_schema is None else _wire_shape(command.return_schema, definitions or {})
    return Shown(command.return_type if wire is None or wire == command.return_type else f"{wire}（{command.return_type}）")


_WIRE_SCALARS = {"string": "str", "integer": "int", "number": "float", "boolean": "bool", "null": "None"}


def _wire_shape(schema: Mapping[str, Any], definitions: Mapping[str, Mapping[str, Any]]) -> str | None:
    """JSON Schema 描述的值经 JSON 解码以后在 Python 里的样子：对象是 ``dict``，数组是 ``list``；读不出来时为 ``None``。"""

    schema = _resolve(schema, definitions)
    if (alternatives := _wire_alternatives(schema)) is not None:
        return _wire_union([_wire_shape(alternative, definitions) for alternative in alternatives])
    kind = schema.get("type")
    if kind == "array":
        items = _wire_member(schema.get("items"), definitions)
        return "list" if items is None else f"list[{items}]"
    if kind == "object":
        # 有 properties 的是一条记录，成员各不相同，只说 dict；没有 properties、成员同一个样子的是映射。
        values = None if "properties" in schema else _wire_member(schema.get("additionalProperties"), definitions)
        return "dict" if values is None else f"dict[str, {values}]"
    return _WIRE_SCALARS.get(kind) if isinstance(kind, str) else None


def _wire_alternatives(schema: Mapping[str, Any]) -> list[Mapping[str, Any]] | None:
    """值可以是几种形状之一时（``anyOf``、``oneOf``、枚举取值、``type`` 是一个列表），每一种；只有一种时为 ``None``。"""

    options = schema.get("anyOf", schema.get("oneOf"))
    if isinstance(options, list):
        return cast(list[Mapping[str, Any]], options)
    values = schema["enum"] if "enum" in schema else [schema["const"]] if "const" in schema else None
    if isinstance(values, list):
        return [{"type": _json_type(value)} for value in values]
    kind = schema.get("type")
    return [{**schema, "type": one} for one in kind] if isinstance(kind, list) else None


def _wire_member(member: object, definitions: Mapping[str, Mapping[str, Any]]) -> str | None:
    """数组的元素、映射的值的线上形状；没有写明成员时为 ``None``。"""

    return _wire_shape(cast(Mapping[str, Any], member), definitions) if isinstance(member, Mapping) else None


def _wire_union(parts: list[str | None]) -> str | None:
    if any(part is None for part in parts):
        return None
    return " | ".join(dict.fromkeys(cast(list[str], parts)))


def _json_type(value: object) -> str:
    # bool 是 int 的子类，先认它。
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, int):
        return "integer"
    return "number" if isinstance(value, float) else "string"


def _listed_signature(command: CommandDescriptor, definitions: Mapping[str, Mapping[str, Any]] | None) -> str:
    # 参数照线上的样子写：本地描述手里是真实类型与默认值，跨进程只有类型名与显示值，两边读到同一段文字。返回写值到手里的样子。
    returned = returned_annotation(command, definitions)
    return str(
        Signature(
            [
                Parameter(
                    p.name,
                    getattr(Parameter, p.kind.upper()),
                    default=Shown(repr(display_value(p.default))) if p.default is not UNSET else Parameter.empty,
                    annotation=Shown(type_name(p.type_hint)),
                )
                for p in command.parameters
            ],
            return_annotation=returned if isinstance(returned, Shown) else Shown(type_name(returned)),
        )
    )


def parameter_help(parameter: ParameterDescriptor, definitions: Mapping[str, Mapping[str, Any]] | None) -> str | None:
    """一个参数上声明过的话写成一句：标题、解释、取值约束、单位、文法、取值的话与标记。

    命令行每个选项的说明用它（:ref:`从对象描述到终端命令`）：与命令 help 的“取值约束”一节说的是同一份事实，选项旁没有
    docstring，所以解释也写进来。

    :returns: 什么都没有声明时为 ``None``。
    """

    # 与命令 help 的“取值约束”那一行同一份事实（_parameter_parts）：终端的帮助不写那一节，参数的话全在这里，
    # “或者 None”这类只在那一行里说的也要在。
    shared = definitions or {}
    title = declared_text(parameter.value_schema, shared, "title")
    description, facts = _parameter_parts(parameter, shared, described=True)
    rest = _said(description, facts)
    if title and rest:
        return f"{title}：{rest}"
    return title or rest or None


def field_lifecycle(field: FieldDescriptor) -> str | None:
    """一个字段的生命周期写成一句人话，例如“活过进程，最多丢最近 2 秒；内存里只留最后 100 条”。

    :returns: 字段没有声明 ``Kept`` 时为 ``None``：它只活在这一次打开里。
    """

    if field.kept is None:
        return None
    death = "活过断电" if field.kept.survives == "power" else "活过进程"
    loss = "看见就写" if field.kept.may_lose == 0 else f"最多丢最近 {field.kept.may_lose:g} 秒"
    text = f"{death}，{loss}"
    if field.resident is not None:
        text += f"；内存里只留最后 {field.resident.last} 条"
    return text


def command_help(command: CommandDescriptor, definitions: Mapping[str, Mapping[str, Any]] | None) -> str:
    """返回命令的完整 help：方法说明、参数约束、改动的字段与不可撤回的陈述。

    :param command: 命令描述。
    :param definitions: 对象描述的共享 schema 定义，参数里的 ``$ref`` 指向它们；
        ``None`` 表示没有共享定义。
    :returns: 没有任何约束与语义时就是方法说明本身。
    """

    shared = definitions or {}
    docstring = command.docstring or ""
    if command.caller is not None:
        docstring = _without_parameter_fields(docstring, command.caller.name)
    sections = [docstring] if docstring else []
    constraints = [line for parameter in command.parameters if (line := _parameter_line(parameter, shared, docstring))]
    if constraints:
        sections.append("\n".join(["取值约束：", *constraints]))
    sections.extend(_command_semantics(command, shared))
    return "\n\n".join(sections)


def terminal_help(command: CommandDescriptor, definitions: Mapping[str, Mapping[str, Any]] | None) -> str:
    """参数各有一格的终端读到的命令说明：摘要、解释、交回什么、会抛出什么，与命令语义。

    参数的话与取值约束已经在各个选项旁边（:func:`parameter_help`），这里不再写一遍；说明的每一段照原文
    （:ref:`说明有结构：切一次，原样交出`）。Typer 投影与一次性终端共用这一份。

    异常名对 Python 的读者是合同，在终端上只是一个名字，所以“会抛出”一节的段首说出被拒时命令行怎样结束：声明的异常是
    执行中由守卫或领域抛出的拒绝，两种终端都以退出码 1 结束，原因在 stderr 那一行诊断里（typer 参考的“退出结果”）。
    """

    sections = [text for text in (command.description, command.explanation) if text]
    if command.returns:
        sections.append(f"交回：{command.returns}")
    if command.raises:
        lines = [f"    {item.type}: {item.description}" if item.type else f"    {item.description}" for item in command.raises]
        heading = "会抛出（被拒时退出码为 1，stderr 那一行诊断的 identifier 与 message 说出是哪一种、为什么）："
        sections.append("\n".join([heading, *(line.replace("\n", "\n        ") for line in lines)]))
    sections.extend(_command_semantics(command, definitions or {}))
    return "\n\n".join(sections)


def terminal_object_help(descriptor: ObjectDescriptor) -> str | None:
    """终端的命令组读到的对象说明：摘要与解释的原文；对象没有说明时为 ``None``。"""

    return "\n\n".join(text for text in (descriptor.description, descriptor.explanation) if text) or None


def _command_semantics(command: CommandDescriptor, shared: Mapping[str, Mapping[str, Any]]) -> list[str]:
    """命令 help 末尾的几句：谁按的、改动什么、撤不撤得回来。读全文与终端的读者读同一份。"""

    sections: list[str] = []
    if command.caller is not None:
        # 签名里没有这个参数，模型只读签名会以为没有人被记下，或者想自己把名字传进去。
        rule = _said(*_parameter_parts(command.caller, shared, described=False))
        sections.append(f"这条命令记下是谁按的：{command.caller.name} 由连接声明的调用者填入，不在参数里传" + (f"（{rule}）" if rule else "") + "。")
    if command.modifies is not None:
        # 模型据此知道做完以后去看哪一项；声明由 Runtime 检查，所以可以照它判断。
        sections.append("这条命令只改动 " + "、".join(command.modifies) + "。" if command.modifies else "这条命令不改动对象的状态。")
    if command.irreversible:
        sections.append("这条命令撤不回来：执行以前先确认。")
    return sections


def _without_parameter_fields(docstring: str, name: str) -> str:
    """去掉 docstring 字段列表里描述参数 ``name`` 的项（``:param``、``:type``），连同它们的续行。

    领域方法的 docstring 没有错：服务端的方法确实收调用者参数。签名里拿掉它的是投影，
    这份说明也就由投影跟着拿掉，否则 help 前面写着 ``:param by:``、后面又说 by 不在参数里传。
    其余行原样保留，不重排。
    """

    field = re.compile(rf"(\s*):(?:param|type)\s+(?:[^:]*\s)?{re.escape(name)}:(?:\s|$)")
    lines = docstring.splitlines()
    kept: list[str] = []
    index = 0
    while index < len(lines):
        match = field.match(lines[index])
        if match is None:
            kept.append(lines[index])
            index += 1
            continue
        index = _field_end(lines, index, len(match.group(1)))
        # 这一项独占两段空行之间时，拿掉以后会剩两行连着的空行。
        if (not kept or not kept[-1].strip()) and index < len(lines) and not lines[index].strip():
            index += 1
    return "\n".join(kept).strip()


def _field_end(lines: list[str], start: int, indent: int) -> int:
    """字段 ``lines[start]`` 之后最后一行续行的下一行：续行比字段缩进得深，中间可以隔着空行。"""

    end = probe = start + 1
    while probe < len(lines) and (not lines[probe].strip() or len(lines[probe]) - len(lines[probe].lstrip()) > indent):
        probe += 1
        if lines[probe - 1].strip():
            end = probe
    return end


def _parameter_line(parameter: ParameterDescriptor, definitions: Mapping[str, Mapping[str, Any]], docstring: str) -> str | None:
    # :param: 的那一句已经在上面的 docstring 里；注解里写的解释不在那里，才写进这一行。参数的说明是 :param 的全文，
    # 续行去掉了缩进，所以比较前两边的空白都并成一个空格。
    described = parameter.description is not None and _spaced(parameter.description) not in _spaced(docstring)
    title = declared_text(parameter.value_schema, definitions, "title")
    return _line("    ", parameter.name, title, *_parameter_parts(parameter, definitions, described=described))


def _spaced(text: str) -> str:
    return " ".join(text.split())


def _parameter_parts(parameter: ParameterDescriptor, definitions: Mapping[str, Mapping[str, Any]], *, described: bool) -> tuple[str | None, list[str]]:
    schema = parameter.value_schema or {}
    description, facts = _declared_parts(parameter.name, schema, definitions, described=described)
    if parameter.options_from is not None:
        # 取值集合随状态变化，help 只说来源；当前取值在 Snapshot 的这个字段里。
        source = f"取值来自状态字段 {parameter.options_from}"
        # None 表示不选，Runtime 不拿它比较集合；不说出来，模型会以为必须选一个。
        # 内层另有约束时，上面已经写过“可以是 None”。
        if _admits_null(schema, definitions) and "可以是 None" not in facts:
            source += "，或者 None"
        facts.append(source)
    return description, facts


def _value_words(name: str, schema: Mapping[str, Any] | None, definitions: Mapping[str, Mapping[str, Any]]) -> tuple[str | None, str | None, list[str]]:
    """一处值的标题、解释，与写在解释后面的各项事实：约束、单位、文法、取值的话、标记。"""

    return declared_text(schema, definitions, "title"), *_declared_parts(name, schema or {}, definitions, described=True)


def _declared_parts(name: str, schema: Mapping[str, Any], definitions: Mapping[str, Mapping[str, Any]], *, described: bool) -> tuple[str | None, list[str]]:
    """一处值的解释（``described`` 为假或没写时为 ``None``），与各项事实：约束、单位、文法、取值的话、标记。"""

    # 页面的展签与命令按钮说来历时念的是同一套句子（javascript/registry/live/provenance.ts），这里与 _said、_type_name、
    # _mapping_key、field_lifecycle、command_help 的措辞改一处要改那一处。
    marks = declared_marks(schema, definitions)
    words = {str(mark["mark"]): cast(Mapping[str, str], mark.get("values", {})) for mark in marks if mark.get("mark") in ("ValueTitles", "ValueDescriptions")}
    description = declared_text(schema, definitions, "description") if described else None
    facts = _schema_constraints(name, schema, definitions, words)
    if (keyed := _mapping_key(schema, definitions)) is not None:
        facts.append(keyed)
    for mark in marks:
        match mark.get("mark"):
            case "Unit":
                facts.append(f"单位 {mark['unit']}")
            case "Language":
                facts.append(f"用 {mark['name']} 写")
            case kind if kind not in _WORDED_MARKS:
                fields = ", ".join(f"{key}={value!r}" for key, value in mark.items() if key != "mark")
                facts.append(f"{kind}({fields})")
            case _:
                pass
    return description or None, facts


def _said(description: str | None, facts: list[str]) -> str:
    """解释与事实连成一段：解释是写的人的一句原话，事实之间用“；”。解释没有句末标点时补一个“。”再接事实。"""

    rest = "；".join(facts)
    if not description or not rest:
        return description or rest
    return description + ("" if description.endswith(_SENTENCE_ENDS) else "。") + rest


def _line(indent: str, name: str, title: str | None, description: str | None, facts: list[str]) -> str | None:
    said = _said(description, facts)
    if not title and not said:
        return None
    label = f"{name}（{title}）" if title else name
    return f"{indent}{label}: {said}" if said else f"{indent}{label}"


def _field_lines(field: FieldDescriptor, definitions: Mapping[str, Mapping[str, Any]]) -> list[str]:
    """字段那一行（标题、类型的名字、其余的话），与它的记录里有话可说的字段，缩进一级。

    命令的参数在签名里写着类型，字段没有签名，所以类型的名字写在字段这一行。记录只展开一级：再往下由那个类型自己的
    字段说明，读者照名字去找。
    """

    schema = field.value_schema or {}
    title, description, facts = _value_words(field.name, schema, definitions)
    if (named := _type_name(schema, definitions)) is not None:
        facts.insert(0, named)
    head = _line("    ", field.name, title, description, facts)
    nested = [line for name, child in _record_fields(schema, definitions) if (line := _line("        ", name, *_value_words(name, child, definitions)))]
    if head is None and not nested:
        return []
    return [head or f"    {field.name}", *nested]


def _type_name(schema: Mapping[str, Any], definitions: Mapping[str, Mapping[str, Any]]) -> str | None:
    """值的类型在领域里叫什么：起了名字的类型就是它；成员起了名字的集合与映射说“X 的列表”“X 的映射”。"""

    for layer in declared_layers(schema, definitions, through_references=False):
        if (name := _defined_name(layer, definitions)) is not None:
            return name
        if layer.get("type") == "array" and (name := _defined_name(layer.get("items"), definitions)) is not None:
            return f"{name} 的列表"
        if layer.get("type") == "object" and (name := _defined_name(layer.get("additionalProperties"), definitions)) is not None:
            return f"{name} 的映射"
    return None


def _defined_name(schema: object, definitions: Mapping[str, Mapping[str, Any]]) -> str | None:
    if not isinstance(schema, Mapping):
        return None
    reference = cast(Mapping[str, Any], schema).get("$ref")
    if not isinstance(reference, str):
        return None
    name = definitions.get(reference.removeprefix("#/$defs/"), {}).get("name")
    return name if isinstance(name, str) else None


def _mapping_key(schema: Mapping[str, Any], definitions: Mapping[str, Mapping[str, Any]]) -> str | None:
    """映射的键叫什么：键上声明过标题时说“键是 编号”；没说时不猜，什么也不说。"""

    for layer in declared_layers(schema, definitions):
        keys = layer.get("propertyNames")
        if layer.get("type") == "object" and isinstance(keys, Mapping):
            title = declared_text(cast(Mapping[str, Any], keys), definitions, "title")
            return None if title is None else f"键是 {title}"
    return None


def _record_fields(schema: Mapping[str, Any], definitions: Mapping[str, Mapping[str, Any]]) -> list[tuple[str, Mapping[str, Any]]]:
    """值是记录、记录的集合或映射时，记录的各个字段；不是时为空。"""

    for layer in declared_layers(schema, definitions):
        properties = layer.get("properties")
        if isinstance(properties, Mapping):
            return list(cast(Mapping[str, Mapping[str, Any]], properties).items())
        member = layer.get("items") if layer.get("type") == "array" else layer.get("additionalProperties")
        if isinstance(member, Mapping):
            return _record_fields(cast(Mapping[str, Any], member), definitions)
    return []


def _admits_null(schema: Mapping[str, Any], definitions: Mapping[str, Mapping[str, Any]]) -> bool:
    options = _resolve(schema, definitions).get("anyOf")
    return isinstance(options, list) and {"type": "null"} in options


def _schema_constraints(
    name: str,
    schema: Mapping[str, Any],
    definitions: Mapping[str, Mapping[str, Any]],
    words: Mapping[str, Mapping[str, str]] | None = None,
) -> list[str]:
    schema = _resolve(schema, definitions)
    options = schema.get("anyOf")
    if isinstance(options, list):
        return _optional_constraints(name, options, definitions, words)
    keywords = [
        _bounds(name, schema),
        _range_text("长度", schema.get("minLength"), schema.get("maxLength")),
        _range_text("元素个数", schema.get("minItems"), schema.get("maxItems")),
        f"是 {schema['multipleOf']} 的倍数" if "multipleOf" in schema else None,
        f"匹配 {schema['pattern']}" if "pattern" in schema else None,
        "可以分行" if schema.get("format") == MULTILINE_FORMAT else None,
        _choices(schema, words or {}),
    ]
    return [text for text in keywords if text is not None]


def _optional_constraints(
    name: str,
    options: list[Mapping[str, Any]],
    definitions: Mapping[str, Mapping[str, Any]],
    words: Mapping[str, Mapping[str, str]] | None,
) -> list[str]:
    present = [_resolve(option, definitions) for option in options if option != {"type": "null"}]
    if len(present) != 1 or len(present) == len(options):
        return []
    # 签名已经写着 ``X | None``；只有内层另有约束时，才需要说明 None 不受它约束。
    inner = _schema_constraints(name, present[0], definitions, words)
    return [*inner, "可以是 None"] if inner else []


def _choices(schema: Mapping[str, Any], words: Mapping[str, Mapping[str, str]]) -> str | None:
    """取值的列表；取值声明过标题与解释时跟在各自后面：``'auto' 自动（按湿度自己浇）``。"""

    values = schema["enum"] if "enum" in schema else [schema["const"]] if "const" in schema else None
    if values is None:
        return None
    titles, explanations = words.get("ValueTitles", {}), words.get("ValueDescriptions", {})

    def worded(value: object) -> str:
        # ValueTitles 的键按 JSON 对象的键写：Literal[1, 2] 的键是 "1"、"2"。
        key = value if isinstance(value, str) else json.dumps(value)
        text = repr(value) + (f" {titles[key]}" if key in titles else "")
        return text + (f"（{explanations[key]}）" if key in explanations else "")

    return "取值 " + " | ".join(worded(value) for value in values)


def _resolve(schema: Mapping[str, Any], definitions: Mapping[str, Mapping[str, Any]]) -> Mapping[str, Any]:
    reference = schema.get("$ref")
    if isinstance(reference, str) and reference.startswith("#/$defs/"):
        return definitions.get(reference.removeprefix("#/$defs/"), schema)
    return schema


def _bounds(name: str, schema: Mapping[str, Any]) -> str | None:
    lower = f"{schema['minimum']} ≤ " if "minimum" in schema else f"{schema['exclusiveMinimum']} < " if "exclusiveMinimum" in schema else ""
    upper = f" ≤ {schema['maximum']}" if "maximum" in schema else f" < {schema['exclusiveMaximum']}" if "exclusiveMaximum" in schema else ""
    return f"{lower}{name}{upper}" if lower or upper else None


def _range_text(label: str, low: object, high: object) -> str | None:
    if low is not None and high is not None:
        return f"{label} {low} 到 {high}"
    if low is not None:
        return f"{label}至少 {low}"
    if high is not None:
        return f"{label}至多 {high}"
    return None
