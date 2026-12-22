"""公开值合同：注解怎样成为 schema 与解析器，值怎样跨过对象边界。

对象描述把值的形状交给界面与模型，Runtime 用同一份注解在参数、状态与返回值
三个口子上解析（见 :ref:`公开值：类型与交付阶段相接`）。两件事必须读同一份注解：描述说出的
约束若与解析时用的约束来自不同规则，界面拦下的值就可能从另一个入口进入对象。
因此“注解怎样变成适配器”“值的线上形状是什么”“怎样按注解解析一个值”都只在
这里定义一次。

解析总是先把值编码为线上形状，再按注解严格解析线上形状::

    本地调用方交来 WaterOrder(ml=7)
        → pydantic 对已经是该类型的实例默认不重新检查，严格模式也一样
        → 先编码为 {"ml": 7}，再严格解析，Ge(10) 才会拒绝它
    HTTP 调用方交来 {"ml": 7}
        → 已经是线上形状，编码不改变它，解析得出同一结论

这条路径同时让对象取得一份新构造的值：调用方在命令排队期间修改自己手里的
实例，不会影响已经接纳的命令，与 Snapshot 导出副本是同一项隔离。

``Annotated`` 中的 Hypermorph 元数据会原样交给 pydantic：``Multiline`` 与标记（:class:`~hypermorph.objects.fields.Mark`，
``Title``、``Description`` 也是）经 schema 钩子把自己写进 schema，不约束值；``UpdateMode`` 等它不认识的元数据被略过，
约束只来自 ``annotated-types`` 与 pydantic 自己的写法。
"""

from __future__ import annotations

import json
import math
from collections.abc import Collection, Container, Iterator, Mapping, Sequence
from dataclasses import dataclass
from functools import cache
from inspect import BoundArguments, Parameter, Signature
from types import UnionType
from typing import (
    TYPE_CHECKING,
    Annotated,
    Any,
    ForwardRef,
    Literal,
    NotRequired,
    ReadOnly,
    Required,
    Union,
    cast,
    get_args,
    get_origin,
    get_type_hints,
    is_typeddict,
)

from pydantic import TypeAdapter, ValidationError
from pydantic.errors import PydanticSchemaGenerationError, PydanticUserError
from pydantic.json_schema import GenerateJsonSchema, JsonSchemaMode, JsonSchemaValue

from .fields import Caller, Mark, Multiline, OptionsFrom, UpdateMode, read_field

if TYPE_CHECKING:
    # 生成器方法的参数类型；pydantic 自己也只在类型检查时从这里导入它。
    from pydantic._internal._core_utils import CoreSchemaOrField
    from pydantic_core import core_schema

    from .descriptors import CommandDescriptor, FieldDescriptor, ParameterDescriptor


class UnrepresentableValueError(TypeError):
    """公开值注解无法成为 JSON 合同，对象不能被描述。

    一项注解若生成不了 schema，同样无法在对象边界上被解析，公开值合同在这里
    不能成立；描述时就报告它，比让值在某个入口悄悄越过更容易修正。
    """


@dataclass(frozen=True, slots=True)
class Violation:
    """一个参数哪里不合注解：路径、JSON Schema 关键字与关键字的值，以及 Python 一侧的原话。

    页面在提交之前用描述里的 JSON Schema 检查同一个值（见 :ref:`表单：提交之前说出值哪里不对`），报错也是“关键字 + 关键字的值”；
    Runtime 拒绝时交出同一套结构，页面一个函数就能把两边写成同一句话。所以关键字与它的值沿用 JSON Schema 与 ajv 的
    叫法：``minimum``/``maximum``/``exclusiveMinimum``/``exclusiveMaximum``/``minLength``/``maxLength``/``minItems``/
    ``maxItems`` 的值是 ``{"limit": …}``，``pattern`` 是 ``{"pattern": …}``，``multipleOf`` 是 ``{"multipleOf": …}``，
    ``type`` 是 ``{"type": JSON Schema 类型名}``，``required`` 是 ``{"missingProperty": 字段名}``，``format`` 是
    ``{"format": …}``；``enum``（``Literal``、枚举、``OptionsFrom``）不带值。

    :ivar path: 从参数名起的路径；可变参数接着是下标或键，再往下是值内部的字段名、下标或键。
    :ivar keyword: JSON Schema 关键字；领域自己写的校验器与译不成关键字的失败为 ``None``，读者照 ``message`` 说。
    :ivar params: 关键字的值，已是线上形状。
    :ivar message: Python 一侧的原话；领域校验器抛出的就是领域作者写的那句。
    """

    path: tuple[str | int, ...]
    keyword: str | None
    params: Mapping[str, object]
    message: str


class PublicValueError(ValueError):
    """一个值没有满足公开值合同；``phase`` 指出它在哪个口子、哪个时刻失败。

    * ``input``：参数在接纳前解析失败，方法没有执行，对象状态不变；
    * ``execution``：方法已经执行，交出的状态或返回值不满足注解，或者改动了命令
      ``modifies`` 声明之外的字段，或者删掉了整个公开字段，事务回滚，公开状态仍是上一份提交；
    * ``delivery``：提交已经形成，结果在送往调用方的途中无法编码或解码。

    调用方据此判断是修正输入、修正领域方法，还是重新读取已经提交的状态。

    :ivar phase: 失败的阶段。
    :ivar executed: 方法是否执行过；只有 ``input`` 阶段没有执行。
    :ivar committed: 失败时对象是否已经提交了这次变化。
    :ivar violations: 参数不合注解时哪里不合（见 :class:`Violation`），只报第一个不合格的参数；随错误信封的
        ``data`` 交给远端，远端还原时带回。其他失败为空。
    """

    def __init__(
        self,
        message: str,
        *,
        phase: Literal["input", "execution", "delivery"],
        committed: bool,
        violations: Sequence[Violation] = (),
    ) -> None:
        super().__init__(message)
        self.phase = phase
        self.executed = phase != "input"
        self.committed = committed
        self.violations = tuple(violations)

    @property
    def defect(self) -> bool:
        """是不是缺陷：输入不合注解是调用方的错，预料之中的拒绝；别的阶段是领域交出的值不合它自己的声明。

        与 ``RuntimeBoundaryError.defect`` 同一个意思，同样不随实例过线。
        """

        return self.phase != "input"


def public_annotation(annotation: object, metadata: tuple[object, ...] = ()) -> object:
    """把去壳后的类型与元数据重新组合，缺失注解视为任意 JSON 值。"""

    if annotation is Parameter.empty or annotation is Signature.empty:
        annotation = Any
    return Annotated[(annotation, *metadata)] if metadata else annotation


def adapter(annotation: object) -> TypeAdapter[Any]:
    """取得一项公开注解的适配器；相同注解复用同一个适配器。

    建立适配器需要编译校验器，开销远大于一次解析；命令每次进入都要解析参数，
    所以可哈希的注解复用缓存。携带不可哈希元数据的注解每次单独建立。

    :param annotation: 已经由 :func:`public_annotation` 组合的注解。
    :raises UnrepresentableValueError: 注解是未解析的前向引用，或 pydantic 无法
        为它建立 JSON 合同。
    """

    if isinstance(annotation, str):
        raise UnrepresentableValueError(f"annotation {annotation!r} is an unresolved forward reference")
    try:
        hash(annotation)
    except TypeError:
        return _build(annotation)
    return _cached_build(annotation)


def _build(annotation: object) -> TypeAdapter[Any]:
    try:
        # pydantic 把参数声明为 TypeForm（PEP 747），注解却是运行时从使用者的类上取下的值，静态上只知道是 object。
        # 它是不是合格的类型表达式由 pydantic 在这里当场判定，判不过就成为下面的 UnrepresentableValueError。
        return TypeAdapter(cast(Any, annotation))
    except (PydanticSchemaGenerationError, PydanticUserError) as error:
        raise UnrepresentableValueError(f"{annotation!r}: {error}") from error


_cached_build = cache(_build)


class PublicSchemaGenerator(GenerateJsonSchema):
    """公开值的 schema 只写声明处说过的话，并把类型的名字写进它的定义。

    pydantic 默认替没写标题的字段按标识符补一个（``title`` 字段成了 ``"Title"``），给类与枚举补上类名。
    读者分不出哪些标题是声明处说的，界面就会把补出来的当成名字画（:ref:`不知道的不猜`），
    所以字段不补，等于类名的类标题拿掉。

    类型的名字（``type`` 别名与类的 ``__name__``）是前端那张表的键（:ref:`起名字`）。``$defs`` 的键
    不能当名字：两个模块里各有一个 ``Task`` 时 pydantic 把它写成 ``desk_a__Task``，泛型写成 ``Box_int_``。
    名字取自核心 schema 的 ``ref``（``模块.限定名:id``，泛型再跟 ``[参数]``），写进定义的 ``name`` 键。
    枚举的标题是 pydantic 在核心 schema 的 js 函数里补的，在 ``enum_schema`` 之后才出现，所以名字与标题都在
    ``generate_inner`` 里、定义存好以后处理。
    """

    def field_title_should_be_set(self, schema: CoreSchemaOrField) -> bool:
        return False

    def dict_schema(self, schema: core_schema.DictSchema) -> JsonSchemaValue:
        # pydantic 从键与值的 schema 上弹掉 title，为的是去掉它自己补的那种；这里一个都不补，留下的都是声明处说的（键叫
        # 什么、值叫什么），写回 propertyNames 与 additionalProperties。不然 dict[Annotated[str, Title("编号")], Task] 的
        # “编号”被悄悄丢掉，起了名字的键类型却留得下——同一种写法放在哪里效果都要一样（:ref:`给人读的话`）。
        generated = super().dict_schema(schema)
        for part, slot in (("keys_schema", "propertyNames"), ("values_schema", "additionalProperties")):
            title = self.generate_inner(schema[part]).get("title") if part in schema else None
            if isinstance(title, str):
                existing = generated.get(slot)
                generated[slot] = {**(existing if isinstance(existing, dict) else {}), "title": title}
        return generated

    def generate_inner(self, schema: CoreSchemaOrField) -> JsonSchemaValue:
        generated = super().generate_inner(schema)
        core = cast(Mapping[str, Any], schema)
        reference = core.get("ref")
        if reference is None:
            return generated
        defs_ref = self.core_to_defs_refs.get((reference, self.mode))
        definition = None if defs_ref is None else self.definitions.get(defs_ref)
        if definition is None:
            return generated
        definition.setdefault("name", reference.split(":", 1)[0].rsplit(".", 1)[-1])
        cls = core.get("cls")
        if cls is not None and definition.get("title") == cls.__name__:
            config = getattr(cls, "model_config", None) or getattr(cls, "__pydantic_config__", None) or {}
            if not config.get("title"):
                del definition["title"]
        return generated


def schemas(
    requests: Sequence[tuple[object, JsonSchemaMode]],
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """为一组注解生成 schema，并让它们共享一组 ``$defs``。

    参数使用验证形状，描述调用方可以交来的值；状态与返回值使用序列化形状，
    描述对象交出的值。两种形状在默认值与计算字段上可以不同，所以模式随口子
    选择，而不是统一。

    :param requests: ``(注解, 模式)`` 序列，顺序即返回顺序。
    :returns: 每项注解的 schema，以及 ``$ref`` 指向的共享定义。
    :raises UnrepresentableValueError: 任一注解无法成为 JSON 合同。
    """

    keyed: list[tuple[int, JsonSchemaMode, TypeAdapter[Any]]] = [(index, mode, adapter(annotation)) for index, (annotation, mode) in enumerate(requests)]
    try:
        mapping, definitions = TypeAdapter.json_schemas(keyed, schema_generator=PublicSchemaGenerator)
    except (PydanticSchemaGenerationError, PydanticUserError) as error:
        raise UnrepresentableValueError(str(error)) from error
    ordered = [mapping[(index, mode)] for index, mode, _ in keyed]
    return ordered, definitions.get("$defs", {})


def declared_layers(
    schema: Mapping[str, Any] | None,
    definitions: Mapping[str, Any],
    *,
    through_references: bool = True,
) -> Iterator[Mapping[str, Any]]:
    """一处公开值上可能写着声明的各层，由外向里：这一层，可空外壳里的取值，引用的定义（含 ``type`` 别名）。

    同一句话可以写在引用旁、可空外壳上、取值上或别名里（:ref:`带得到，处处一样`），读者要得到同一个结果，所以各位
    读者按这一个次序合并，外面一层写了就是它；无头层（``@hypermorph/view``）照同一个次序合并（:ref:`带到：无头层交出什么`）。

    :param through_references: 为假时只走这一处自己写下的（这一层与可空的取值），不进引用的类型。
    """

    node: object = schema
    followed: set[str] = set()
    while isinstance(node, Mapping):
        current = cast(Mapping[str, Any], node)
        yield current
        options = current.get("anyOf")
        present = [option for option in options if option != {"type": "null"}] if isinstance(options, list) else []
        reference = current.get("$ref")
        if isinstance(options, list) and len(options) == 2 and len(present) == 1:
            node = present[0]
        elif through_references and isinstance(reference, str) and reference not in followed:
            followed.add(reference)
            node = definitions.get(reference.removeprefix("#/$defs/"))
        else:
            return


def declared_text(
    schema: Mapping[str, Any] | None,
    definitions: Mapping[str, Any],
    key: Literal["title", "description"],
    *,
    through_references: bool = True,
) -> str | None:
    """一处公开值上声明过的标题或解释：按 :func:`declared_layers` 的次序，第一层写了的那一句。

    :param through_references: 为假时只看这一处自己写下的，不读引用的类型自己的说明。
    """

    for layer in declared_layers(schema, definitions, through_references=through_references):
        if isinstance(text := layer.get(key), str):
            return text
    return None


def declared_marks(schema: Mapping[str, Any] | None, definitions: Mapping[str, Any]) -> tuple[Mapping[str, Any], ...]:
    """一处公开值上的标记，按 :func:`declared_layers` 的次序合并：外层的在前，同名的标记外层盖过内层。

    与标题“外面一层生效”同理：``type Celsius = Annotated[float, Unit("°C")]`` 的字段再写一个 ``Unit``，读者读到外面那个。
    同一层里同名的几个（``Tag("a"), Tag("b")``）照声明的顺序都留下。
    """

    merged: list[Mapping[str, Any]] = []
    covered: set[str] = set()
    for layer in declared_layers(schema, definitions):
        marks = [mark for mark in layer.get("marks", ()) if isinstance(mark, Mapping) and mark.get("mark") not in covered]
        merged.extend(cast(list[Mapping[str, Any]], marks))
        covered.update(cast(Mapping[str, Any], mark)["mark"] for mark in marks)
    return tuple(merged)


def carries_format(schema: object, definitions: Mapping[str, Any], wanted: str) -> bool:
    """一份 schema（顺着 ``$ref`` 进共享定义）里有没有带这个 ``format`` 的位置。

    两处用它：``bytes`` 在 pydantic 里写成 ``"format": "binary"``，线上是 JSON，装不下任意字节，所以描述时就点名拒绝
    （大的二进制住在内容仓里，值是 :class:`~hypermorph.content.Content`）；``Content`` 的定义带 ``"format": "content"``，
    回收据此跳过不引用内容的字段（见 :ref:`二进制的值：大的挪到行外`）。
    """

    pending: list[object] = [schema]
    followed: set[str] = set()
    while pending:
        node = pending.pop()
        if isinstance(node, list):
            pending.extend(cast(list[object], node))
        elif isinstance(node, dict):
            mapping = cast(dict[str, object], node)
            if mapping.get("format") == wanted:
                return True
            pending.extend(mapping.values())
            # 递归的定义会指回自己：每个引用只跟一次。
            reference = mapping.get("$ref")
            if isinstance(reference, str) and reference not in followed:
                followed.add(reference)
                pending.append(definitions.get(reference.removeprefix("#/$defs/")))
    return False


@cache
def _any_value() -> TypeAdapter[Any]:
    # 第一次编码时才建：只导入、不编码的使用者（读描述的、一次性的命令）不付它
    # （docs/explanation/infrastructure.rst 的“导入：包根是目录”）。
    return TypeAdapter(object)


def wire_value(value: object) -> object:
    """把一个值编码为线上形状：只含 JSON 标量、列表与字典的 Python 值。

    编码按值的实际类型进行（dataclass、枚举、日期等），不按注解，因此它也是
    “这个值能否成为公开值”的检查。JSON 没有 NaN 与无穷大，pydantic 把它们编码
    为 ``null``；注解为 ``float`` 的值因此在 :func:`parse` 中被拒绝。

    :raises ValueError: 值的类型无法编码（pydantic 的
        ``PydanticSerializationError`` 是 ``ValueError``）。
    """

    return _any_value().dump_python(value, mode="json")


def wire_json(value: object) -> bytes:
    """把一个值一遍编码为紧凑的 UTF-8 JSON 字节，与 ``wire_value`` 是同一个序列化器、同一个结论。

    传输交出的是字节：先 ``wire_value`` 成线上形状、再交给 JSON 编码器，会把整份值多走一遍。

    :raises ValueError: 值的类型无法编码。
    """

    return _any_value().dump_json(value)


def parse(annotation: object, value: object) -> object:
    """按注解解析一个值，返回新构造的结果；本地值与线上值得出同一结论。

    :param annotation: 已经由 :func:`public_annotation` 组合的注解。
    :param value: 本地 Python 值或线上形状。
    :raises UnrepresentableValueError: 注解无法成为 JSON 合同。
    :raises ValueError: 值无法编码，或不满足注解（pydantic 的
        ``ValidationError`` 是 ``ValueError``）。
    """

    encoded = json.dumps(wire_value(value), ensure_ascii=False)
    return adapter(annotation).validate_json(encoded, strict=True)


def parse_arguments(command: CommandDescriptor, bound: BoundArguments) -> BoundArguments:
    """按命令描述解析已经绑定的参数，失败以 ``input`` 阶段交付。

    可变参数逐项按参数注解解析，描述里的参数 schema 也描述单个元素。调用方
    省略、由默认值补齐的参数不在 ``bound.arguments`` 里，默认值属于领域定义，
    不经过解析。调用者参数（见 :class:`~hypermorph.objects.fields.Caller`）按同样的
    规则解析：调用者不合格与参数不合格是同一种失败。

    :param command: 被调用命令的描述。
    :param bound: 已经按方法真实签名绑定成功的参数。
    :returns: 参数替换为解析结果的同一个绑定对象。
    :raises PublicValueError: 某个参数不满足注解，带着这个参数的违规。
    """

    for parameter in (*command.parameters, *(() if command.caller is None else (command.caller,))):
        if parameter.name not in bound.arguments:
            continue
        bound.arguments[parameter.name] = _parse_parameter(command, parameter, bound.arguments[parameter.name])
    return bound


def _parse_parameter(command: CommandDescriptor, parameter: ParameterDescriptor, value: object) -> object:
    """解析一个参数；可变参数逐项解析，违规的路径接着写下标或键。"""

    annotation = public_annotation(parameter.type_hint, parameter.metadata)

    def one(path: tuple[str | int, ...], item: object) -> object:
        try:
            return parse(annotation, item)
        except ValueError as error:
            raise PublicValueError(
                f"argument {parameter.name!r} of {command.name!r}: {explained(error, at=path[1:])}",
                phase="input",
                committed=False,
                violations=violations_of(path, error),
            ) from error

    if parameter.kind == "var_positional":
        return tuple(one((parameter.name, index), item) for index, item in enumerate(cast(tuple[object, ...], value)))
    if parameter.kind == "var_keyword":
        return {key: one((parameter.name, key), item) for key, item in cast(dict[str, object], value).items()}
    return one((parameter.name,), value)


# pydantic 的错误类型 → (JSON Schema 关键字, ctx 里关键字的值, 交出时的键)。只有这里认识 pydantic 的错误词汇。
_BOUNDS: dict[str, tuple[str, str, str]] = {
    "greater_than_equal": ("minimum", "ge", "limit"),
    "greater_than": ("exclusiveMinimum", "gt", "limit"),
    "less_than_equal": ("maximum", "le", "limit"),
    "less_than": ("exclusiveMaximum", "lt", "limit"),
    "string_too_short": ("minLength", "min_length", "limit"),
    "string_too_long": ("maxLength", "max_length", "limit"),
    "too_short": ("minItems", "min_length", "limit"),
    "too_long": ("maxItems", "max_length", "limit"),
    "string_pattern_mismatch": ("pattern", "pattern", "pattern"),
    "multiple_of": ("multipleOf", "multiple_of", "multipleOf"),
}
_TYPES = {
    "int_type": "integer",
    "int_from_float": "integer",
    "float_type": "number",
    "string_type": "string",
    "bool_type": "boolean",
    "none_required": "null",
    "list_type": "array",
    "tuple_type": "array",
    "set_type": "array",
    "frozen_set_type": "array",
    "dict_type": "object",
    "dataclass_type": "object",
    "model_type": "object",
    "model_attributes_type": "object",
}
_FORMATS = {
    "date_parsing": "date",
    "date_type": "date",
    "datetime_parsing": "date-time",
    "datetime_type": "date-time",
    "time_parsing": "time",
    "time_type": "time",
    "time_delta_parsing": "duration",
    "uuid_parsing": "uuid",
    "uuid_type": "uuid",
    "url_parsing": "uri",
    "url_type": "uri",
}


def violations_of(path: tuple[str | int, ...], error: ValueError) -> tuple[Violation, ...]:
    """把一个值的解析失败译成违规；``path`` 是这个值在参数里的位置。

    只有 pydantic 的校验失败有结构；值本身编码不了（不是公开值）没有可指的关键字，交出空的。
    联合类型（``int | str``）每个分支各报一条，pydantic 把分支的标签写进路径，那一节不是值里的字段；
    可以是 ``None`` 的类型不是这样，只报一条。
    """

    if not isinstance(error, ValidationError):
        return ()
    return tuple(_violation((*path, *item["loc"]), item["type"], item.get("ctx") or {}, item["msg"]) for item in error.errors(include_url=False))


def explained(error: Exception, *, at: tuple[str | int, ...] = ()) -> str:
    """把一个值的解析失败说给人听：每一条不合格是值里的路径与那句话，与 :func:`violations_of` 出自同一处翻译。

    pydantic 的 ``str()`` 写给调试 pydantic 的人：标题是内部的模式名，每条挂着 ``[type=…, input_value=…]`` 与文档网址；
    按命令的人与模型读的是这里交出的话（见 :ref:`公开值：类型与交付阶段相接`）。不是校验失败的（值编码不了）照原话。

    :param at: 这个值在外层里的位置，写在每条路径前面；可变参数的一项是它的下标或键。
    """

    if not isinstance(error, ValidationError):
        return str(error)
    said = []
    for item in error.errors(include_url=False):
        path = (*at, *item["loc"])
        sentence = _sentence(item["type"], item.get("ctx") or {}, item["msg"])
        said.append(f"{'.'.join(map(str, path))}: {sentence}" if path else sentence)
    return "; ".join(said)


def _sentence(kind: str, context: Mapping[str, object], message: str) -> str:
    # 领域的校验器（AfterValidator 等）抛出的话在 ctx 的 error 里；msg 前面还有 pydantic 加的 "Value error, "。
    if kind in {"value_error", "assertion_error"} and "error" in context:
        return str(context["error"])
    return message


def _violation(path: tuple[str | int, ...], kind: str, context: Mapping[str, object], message: str) -> Violation:
    if kind in _BOUNDS:
        keyword, source, key = _BOUNDS[kind]
        return Violation(path, keyword, {key: wire_value(context[source])}, message)
    if kind in _TYPES:
        return Violation(path, "type", {"type": _TYPES[kind]}, message)
    if kind in _FORMATS:
        return Violation(path, "format", {"format": _FORMATS[kind]}, message)
    if kind in {"literal_error", "enum"}:
        return Violation(path, "enum", {}, message)
    # 缺的是对象的字段时，JSON Schema 把它说成那个对象缺了 required 里的一项；缺的是元组的一项，路径末尾是
    # 下标，说不成 required，照原话。
    if kind == "missing" and isinstance(path[-1], str):
        return Violation(path[:-1], "required", {"missingProperty": path[-1]}, message)
    if kind == "extra_forbidden":
        return Violation(path[:-1], "additionalProperties", {"additionalProperty": path[-1]}, message)
    return Violation(path, None, {}, _sentence(kind, context, message))


def check_state(
    fields: Sequence[FieldDescriptor],
    state: Mapping[str, object],
    names: frozenset[str],
    points: Mapping[str, Collection[tuple[str, ...]]] | None = None,
) -> None:
    """检查状态中指定字段满足各自的注解；未改变的字段已在上一次提交时检查过。

    状态保留领域对象自己的值，不替换为解析结果：本地读取与快照仍看到领域
    方法写入的那份值。

    检查只要结论，不要解析出的新值，所以先试一条不经 JSON 的路：值已经是线上形状、
    严格 Python 校验又接受它，就是合格。拒绝一律交给 :func:`parse`，错误消息与它相同。
    给出改动点的字段先试更窄的一条：只检查改到的子树（见 :func:`accepted_at`）。
    公开字段的集合由类的注解决定：改动以后整个字段不在状态里，与值不满足注解是同一种不合格。

    :param points: 字段名到改动点的表，改动点是字段内部的路径；只经原生操作改动的字段有它。
    :raises PublicValueError: 某个字段不满足注解或整个缺失，``execution`` 阶段、未提交。
    """

    for field in fields:
        if field.name not in names:
            continue
        if field.name not in state:
            raise PublicValueError(f"state field {field.name!r} is missing: a public field cannot be removed", phase="execution", committed=False)
        annotation = public_annotation(field.type_hint, field.metadata)
        value = state[field.name]
        if points is not None and field.name in points and accepted_at(annotation, value, points[field.name]):
            continue
        if _accepted_as_is(annotation, value):
            continue
        try:
            parse(annotation, value)
        except ValueError as error:
            raise PublicValueError(f"state field {field.name!r}: {explained(error)}", phase="execution", committed=False) from error


def _accepted_as_is(annotation: object, value: object) -> bool:
    """值是线上形状、且严格 Python 校验接受它时为真：这时 JSON 往返必然也接受。

    :func:`parse` 先编码再按 JSON 严格解析，是因为 pydantic 对已经是目标类型的实例
    （dataclass、模型）不重新检查约束。线上形状只含内建的 JSON 类型，没有这样的实例，
    严格 Python 校验对每个节点都检查；而线上形状的值经 JSON 往返原样回来，JSON 校验
    看到的是同一个值。所以只在“接受”这一方向走捷径；不接受时不下结论，由 :func:`parse`
    给出结论与错误。
    """

    if not _wire_shaped(value):
        return False
    try:
        adapter(annotation).validate_python(value, strict=True)
    except ValueError:
        return False
    return True


def _wire_shaped(value: object) -> bool:
    """值经 JSON 编码再解码，类型与值都原样回来：精确的 dict（键为 str）、list、str、有限的 float、int、bool 与 None。

    子类、tuple、枚举、日期、dataclass 都不算。"""

    try:
        return _wire_node(value)
    except RecursionError:
        # 有环或嵌套极深：这里只遍历内建容器，不会吞掉领域代码的错误；交给 parse 下结论。
        return False


def _wire_node(value: object) -> bool:
    kind = type(value)
    if kind is str:
        return _encodable(cast(str, value))
    if kind is dict:
        for key, item in cast(dict[object, object], value).items():
            if type(key) is not str or not _encodable(key) or not _wire_node(item):
                return False
        return True
    if kind is list:
        return all(_wire_node(item) for item in cast(list[object], value))
    if kind is float:
        return math.isfinite(cast(float, value))
    return kind is int or kind is bool or value is None


def _encodable(text: str) -> bool:
    # 孤立的代理字符（"\ud800"）严格 Python 校验接受，JSON 却编码不出来、parse 拒绝它。
    # ASCII 文本由 isascii 立刻判定；其余编码一次 UTF-8 找代理字符，40 MB 约十几毫秒，
    # 远小于一次 JSON 往返。
    if text.isascii():
        return True
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


# 注解里属于 Hypermorph 自己的元数据：只是描述与提交方式，不约束值；标记（含 Title、Description）只管带到。
_OWN_METADATA = (UpdateMode, OptionsFrom, Multiline, Caller, Mark)
_MISSING = object()

# TypedDict 成员的限定：说这个键可不可省、能不能写，不改变值的类型。``get_type_hints(include_extras=True)`` 把它们留在
# 成员的注解上；读成员的值是什么类型（检查、追加声明）的地方都先剥掉它们，pydantic 不收单独一个 ``ReadOnly[...]``。
MEMBER_QUALIFIERS = frozenset({Required, NotRequired, ReadOnly})


def without_member_qualifiers(annotation: object) -> object:
    """TypedDict 成员注解去掉限定以后的样子，元数据原样留着：``NotRequired[Annotated[str, m]]`` 与 ``Annotated[NotRequired[str], m]`` 都得 ``Annotated[str, m]``（PEP 655 允许两者按任意次序套）。"""

    metadata: list[object] = []
    current = annotation
    while True:
        origin = get_origin(current)
        if origin in MEMBER_QUALIFIERS:
            current = get_args(current)[0]
        elif origin is Annotated:
            current, *layer = get_args(current)
            metadata.extend(layer)
        else:
            return Annotated[current, *metadata] if metadata else current


def accepted_at(annotation: object, value: object, points: Collection[tuple[str, ...]]) -> bool:
    """只看改动点证明整个字段合格：每个改动点上的新子值满足沿路径取出的子注解时为真。

    字段的旧值通过过上一次检查。路径上的容器若是 ``dict[str, V]``、``list[T]`` 或 TypedDict，
    且不带 Hypermorph 以外的元数据，它的合格就是每个元素各自合格，不随别的元素变化；
    改动之外的子树没有变，所以检查改到的子树就够了。容器上带约束（``MaxLen`` 加一个键就可能
    越界）、多分支 union、取不出子注解的类型（dataclass、tuple、``Any``、别名……）都证明不了，
    返回假，交给整字段检查。与 :func:`_accepted_as_is` 一样只在“接受”方向下结论：
    不合格的值返回假，拒绝与它的消息仍由整字段检查给出。

    :param points: 字段内部的路径（不含字段名）：操作改到的子树的根
        （:func:`~hypermorph.state.patch.changed_points`），或者推导出的操作写入的位置——推导只在
        已经存在的父位置下写，新值落在最终位置上，写入的位置就是改到的子树。
    """

    return all(_accepted_point(annotation, value, point) for point in points)


def _accepted_point(annotation: object, value: object, point: tuple[str, ...]) -> bool:
    if not point:
        return False
    node_annotation, node = annotation, value
    for depth, key in enumerate(point):
        container = _bare_container(node_annotation)
        child_annotation = None if container is None else _child_annotation(container, key)
        if container is None or child_annotation is None:
            return False
        child = _child(node, key)
        if child is _MISSING:
            # 只有末端会缺失（删掉了它）；要证明的是删掉以后父节点仍然合格。
            return depth == len(point) - 1 and _removal_accepted(container, node_annotation, node)
        node_annotation, node = child_annotation, child
    return _accepted_as_is(node_annotation, node)


def _bare_container(annotation: object) -> object | None:
    """去掉不约束值的外壳，得到可以逐元素下降的容器注解；证明不了时为 ``None``。"""

    current = annotation
    while (inner := _inside_shell(current)) is not current:
        if inner is None:
            return None
        current = inner
    if get_origin(current) in (dict, list):
        return current
    # TypedDict 上的 pydantic 配置（``str_max_length`` 等）作用于它的每个值，单独检查一个值会漏掉。
    if is_typeddict(current) and not hasattr(current, "__pydantic_config__"):
        return current
    return None


def _inside_shell(annotation: object) -> object | None:
    """剥掉一层不约束值的外壳；不是外壳时原样返回，外壳里有约束或多个分支时为 ``None``。"""

    origin = get_origin(annotation)
    if origin is Annotated:
        base, *metadata = get_args(annotation)
        return base if all(isinstance(item, _OWN_METADATA) for item in metadata) else None
    if origin in MEMBER_QUALIFIERS:
        return get_args(annotation)[0]
    if origin in (Union, UnionType):
        # 下降经过的节点都存在、不是 None，可空的 union 只剩一个分支时就是它。
        present = [member for member in get_args(annotation) if member is not type(None)]
        return present[0] if len(present) == 1 else None
    return annotation


def _child_annotation(container: object, key: str) -> object | None:
    origin = get_origin(container)
    if origin is dict:
        key_type, value_type = get_args(container)
        child = value_type if key_type is str else None
    elif origin is list:
        child = get_args(container)[0] if key.isdigit() else None
    else:
        try:
            child = get_type_hints(container, include_extras=True).get(key)
        except NameError:
            return None
        child = without_member_qualifiers(child)
    return None if isinstance(child, (str, ForwardRef)) else child


def _child(node: object, key: str) -> object:
    if type(node) is dict:
        return cast(dict[str, object], node).get(key, _MISSING)
    if type(node) is list and key.isdigit() and int(key) < len(cast(list[object], node)):
        return cast(list[object], node)[int(key)]
    # 不是精确的 dict 或 list：要么下标越界，要么值不是线上形状，都交给整字段检查。
    return _MISSING


def _removal_accepted(container: object, annotation: object, node: object) -> bool:
    """删掉一个键或元素以后父节点仍然合格：``dict[str, V]`` 与 ``list[T]`` 本来就允许，TypedDict 要看缺的是不是必需键。"""

    if get_origin(container) is dict:
        return type(node) is dict
    if get_origin(container) is list:
        return type(node) is list
    return is_typeddict(container) and _accepted_as_is(annotation, node)


def parse_result(command: CommandDescriptor, value: object) -> object:
    """按返回注解解析命令结果；违反注解说明方法本身出错，按执行失败交付。

    :raises PublicValueError: 返回值不满足注解，``execution`` 阶段、未提交。
    """

    try:
        return parse(public_annotation(command.return_type, command.return_metadata), value)
    except ValueError as error:
        raise PublicValueError(f"result of {command.name!r}: {explained(error)}", phase="execution", committed=False) from error


def check_options(command: CommandDescriptor, arguments: Mapping[str, object], owner: object) -> None:
    """检查声明了 ``OptionsFrom`` 的参数取自当前状态给出的集合。

    取值集合在对象锁内、方法执行之前从当前状态读取：命令排队期间，别的命令
    可能已经占用或删除了某个取值，接纳时的集合不能代表执行时的集合。mapping
    字段提供键，集合字段提供成员；可变参数逐项检查。这是 SDK 的读取，不算这条
    事务碰过来源字段（见 :func:`~hypermorph.objects.fields.read_field`）。

    :param command: 被调用命令的描述。
    :param arguments: 已经解析的绑定参数，按参数名索引。
    :param owner: 持有状态字段的对象实例。
    :raises PublicValueError: 取值不在集合里，``input`` 阶段、方法未执行，违规的关键字是 ``enum``。
    """

    for parameter in command.parameters:
        source = parameter.options_from
        if source is None or parameter.name not in arguments:
            continue
        current = read_field(owner, source)
        # 反射只接受 mapping 或集合字段作来源，所以这里一定是容器。
        options = current.keys() if isinstance(current, Mapping) else cast(Container[object], current)
        for item in _chosen(parameter, arguments[parameter.name]):
            if item not in options:
                reason = f"{item!r} is not one of the current {source!r}"
                raise PublicValueError(
                    f"argument {parameter.name!r} of {command.name!r}: {reason}",
                    phase="input",
                    committed=False,
                    violations=(Violation((parameter.name,), "enum", {}, reason),),
                )


def _chosen(parameter: ParameterDescriptor, value: object) -> Sequence[object]:
    """取出参数这一次选中的取值；可变参数逐项展开。

    参数类型允许 ``None`` 时，``None`` 表示不选，不算一个取值：生成的句柄把省略的
    可选参数写成它的默认值 ``None`` 再交来，“省略”和“明确不选”必须得出同一个结论。
    """

    if parameter.kind == "var_positional":
        items: Sequence[object] = cast(tuple[object, ...], value)
    elif parameter.kind == "var_keyword":
        items = list(cast(dict[str, object], value).values())
    else:
        items = [value]
    if admits_none(parameter.type_hint):
        return [item for item in items if item is not None]
    return items


def admits_none(annotation: object) -> bool:
    """判断注解是不是一个含有 ``None`` 的 union，例如 ``str | None``。"""

    return get_origin(annotation) in {Union, UnionType} and type(None) in get_args(annotation)
