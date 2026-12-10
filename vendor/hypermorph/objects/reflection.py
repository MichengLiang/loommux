"""从 Python 绑定、继承、注解和文档字符串生成对象描述。

描述同时携带值的 JSON Schema（见 :mod:`hypermorph.objects.public_values`）。类在运行
期间不改变，而 Runtime 每次提交都要读取描述，所以描述按类缓存。
"""

from __future__ import annotations

import sys
from collections.abc import Callable, Mapping, MutableMapping
from dataclasses import Field, is_dataclass, replace
from dataclasses import fields as dataclass_fields
from functools import cache
from inspect import Parameter, Signature, cleandoc, get_annotations, getdoc, iscoroutinefunction, isfunction, signature
from types import MethodType, NoneType, UnionType
from typing import (
    Annotated,
    ClassVar,
    TypeAliasType,
    Union,
    cast,
    get_args,
    get_origin,
    get_type_hints,
    is_typeddict,
)

from pydantic import BaseModel
from pydantic.json_schema import JsonSchemaMode

from hypermorph.state.patch import Appends

from .descriptors import (
    CommandDescriptor,
    FieldDescriptor,
    GuardDescriptor,
    ObjectDescriptor,
    ParameterDescriptor,
)
from .docstrings import Explained, explain
from .fields import SHAPE_KINDS, UNSET, Caller, Kept, OptionsFrom, PublicField, Resident, StateField, UpdateMode
from .public_values import UnrepresentableValueError, admits_none, carries_format, declared_text, public_annotation, schemas, without_member_qualifiers
from .semantics import COLD_ATTRIBUTE, GUARD_ATTRIBUTE, IRREVERSIBLE_ATTRIBUTE, MODIFIES_ATTRIBUTE

# LiveObject 自身的公开方法服务于对象内部与 Runtime，不属于领域控制面，领域子类也不能占用
# （LiveObject.__init_subclass__ 在 class 语句处拒绝）。send 尤其不能成为远程命令：客户端会
# 因此能以任意对象的名义发出消息。
RESERVED_PUBLIC_METHODS = frozenset({"snapshot", "describe", "send"})

_PRIVATE_JUDGEMENTS = ((GUARD_ATTRIBUTE, "guards are private methods"), (COLD_ATTRIBUTE, "a @cold judgement is a private method"))


def _require_private_judgement(cls: type[object], name: str, raw: object) -> None:
    """守卫与 ``@cold`` 只读对象自己的状态、在提交物化时求值；公开了就会同时成为一条命令，客户端就能直接调用规则本身。"""

    for marker, rule in _PRIVATE_JUDGEMENTS:
        if hasattr(raw, marker):
            raise TypeError(f"{cls.__qualname__}.{name}: {rule}, name it _{name}")


def _unwrap_annotated(annotation: object) -> tuple[object, tuple[object, ...]]:
    """分离基础类型和元数据，同时保留嵌套的 ``Annotated`` 信息。"""

    metadata: list[object] = []
    current = annotation
    while get_origin(current) is Annotated:
        args = get_args(current)
        current = args[0]
        metadata.extend(args[1:])
    return current, tuple(metadata)


def _declared(annotation: object, metadata: tuple[object, ...]) -> tuple[object, ...]:
    """一项注解声明的全部元数据：外层 ``Annotated`` 的，再加上 ``type`` 语句别名里面的。

    ``type Signer = Annotated[Person, Caller()]`` 把元数据放进别名的值里，``get_type_hints``
    不展开别名，只看外层会悄悄丢掉 Hypermorph 的词汇：调用者参数成了一个普通参数，
    ``OptionsFrom`` 不再检查，追加字段退回整体替换，描述也不见了。``metadata`` 仍只是外层的
    那一份：解析与 schema 按别名本身交给 pydantic，它自己展开别名，再叠一遍会重复约束。
    外层的排在前面，同一种词汇先于别名里的生效。
    """

    declared = list(metadata)
    current = annotation
    while isinstance(current, TypeAliasType):
        current, inner = _unwrap_annotated(current.__value__)
        declared.extend(inner)
    return tuple(declared)


def _class_docstring(cls: type[object]) -> str | None:
    """领域类的说明：它自己的，没有就取领域父类的；都没写就没有说明。

    ``inspect.getdoc`` 沿继承链一直找到 ``LiveObject``，没写 docstring 的类就拿到 SDK 基类那一句，随描述上线，
    检查器卡片的标题、help 与 ``/docs`` 都把它当成这个对象的说明。所以只看 ``LiveObject`` 的子类：领域父类写的
    说明仍是领域的话，照旧继承；``LiveObject`` 自己与混入的非领域类（``Generic`` 之类）的说明不算。
    """

    from .live import LiveObject  # live 在顶层导入本模块，这里只能延迟导入。

    for owner in cls.__mro__:
        if owner is not LiveObject and issubclass(owner, LiveObject) and (doc := owner.__dict__.get("__doc__")):
            return cleandoc(doc).strip() or None
    return None


def _metadata_options_from(annotation: object, metadata: tuple[object, ...]) -> str | None:
    """读取第一个 OptionsFrom 指向的字段名。

    可空参数有两种自然写法：``Annotated[str | None, OptionsFrom("slots")]`` 把它挂在
    整个参数上，``Annotated[str, OptionsFrom("slots")] | None`` 挂在取值本身上。后一种
    的元数据在 union 里面，只看最外层就会悄悄丢掉一项声明了的检查。
    """

    for item in metadata:
        if isinstance(item, OptionsFrom):
            return item.field
    if admits_none(annotation):
        present = [member for member in get_args(annotation) if member is not type(None)]
        if len(present) == 1:
            inner, inner_metadata = _unwrap_annotated(present[0])
            return _metadata_options_from(inner, _declared(inner, inner_metadata))
    return None


def _metadata_update_mode(metadata: tuple[object, ...]) -> str:
    """读取第一个 UpdateMode；未声明时使用 replace。"""

    for item in metadata:
        if isinstance(item, UpdateMode):
            return item.value
    return "replace"


def _lifecycle_metadata(annotation: object, metadata: tuple[object, ...]) -> tuple[object, ...]:
    """生命周期声明可能写在的全部位置：整个值上，或可空值的取值上。

    ``Annotated[str, Kept()] | None`` 与 ``OptionsFrom`` 的那种写法一样自然；只看最外层，
    声明了留存的字段会悄悄只活在这一次打开里，什么也不报。外面一层排在前面。
    """

    if not admits_none(annotation):
        return metadata
    present = [member for member in get_args(annotation) if member is not type(None)]
    if len(present) != 1:
        return metadata
    inner, inner_metadata = _unwrap_annotated(present[0])
    return (*metadata, *_declared(inner, inner_metadata))


def _first[T](metadata: tuple[object, ...], kind: type[T]) -> T | None:
    return next((item for item in metadata if isinstance(item, kind)), None)


def _underlying(annotation: object) -> object:
    """剥去 ``Annotated`` 外壳与 ``type`` 别名以后的类型。"""

    current = annotation
    while True:
        current, _ = _unwrap_annotated(current)
        if not isinstance(current, TypeAliasType):
            return current
        current = current.__value__


def _require_lifecycle(where: str, annotation: object, update_mode: str, kept: Kept | None, resident: Resident | None) -> None:
    """生命周期的声明自洽，否则在描述时报告，而不是等存储第一次写入、或进程退出以后才发现。

    取值在这里检查而不在 ``__post_init__``：注解里的构造在 ``get_type_hints`` 求值时执行，
    那里抛出的 ``TypeError`` 会被 :func:`_safe_type_hints` 当作前向引用未解析吞掉。
    理由见 :ref:`生命周期的声明` 的“说得不自洽时”。
    """

    if kept is not None:
        if kept.survives not in ("process", "power"):
            raise TypeError(f"{where}: Kept(survives={kept.survives!r}) names no death; use 'process' or 'power'")
        if isinstance(kept.may_lose, bool) or not isinstance(kept.may_lose, (int, float)) or not kept.may_lose >= 0:
            raise TypeError(f"{where}: Kept(may_lose={kept.may_lose!r}) is how many seconds may be lost, at least 0")
    if resident is None:
        return
    if isinstance(resident.last, bool) or not isinstance(resident.last, int) or resident.last < 1:
        raise TypeError(f"{where}: Resident(last={resident.last!r}) keeps at least one entry in memory")
    if kept is None:
        raise TypeError(f"{where}: Resident() needs Kept(): entries leaving memory must have somewhere to go")
    underlying = _underlying(annotation)
    if (get_origin(underlying) or underlying) is not list or update_mode != "append":
        raise TypeError(f"{where}: Resident() belongs on a list declared UpdateMode('append'), a record that only grows at its end")


_MAPPINGS = frozenset({dict, Mapping, MutableMapping})


def _appends(where: str, annotation: object) -> Appends | None:
    """字段的值里声明了追加的位置，Runtime 推导更新时照它走（见 :ref:`普通 Python 与 self.state`）。

    ``UpdateMode`` 写在哪一层都读：字段上、TypedDict 的成员上、mapping 的值上、列表的元素上、``type`` 别名里，外层的
    先于里层的生效（与 ``update_mode`` 读字段一级的次序相同）。dataclass 在状态里是实例本身，变了就整个替换，推导不走进
    它的成员；写在里面的追加声明兑现不了，所以拒绝，而不是收下不兑现。

    :raises TypeError: 追加声明挂在既不是文字也不是列表的值上，或写在 dataclass 里面。
    """

    builder = _AppendsBuilder(where)
    return builder.pruned(builder.position(annotation))


class _AppendsBuilder:
    """从一个字段的类型建 :class:`~hypermorph.state.patch.Appends`：TypedDict、别名与 dataclass 按类型记住，递归的类型成环。"""

    def __init__(self, where: str) -> None:
        self.where = where
        self.shapes: dict[object, Appends] = {}

    def position(self, annotation: object) -> Appends:
        """一处值：这一层的 ``Annotated`` 说了就照它，没说就看类型本身。

        TypedDict 成员的限定（``NotRequired`` 等）先剥掉：声明可以写在它里面，不剥就读不到，追加静默退化成整段替换。
        """

        base, metadata = _unwrap_annotated(without_member_qualifiers(annotation))
        mode = _first(metadata, UpdateMode)
        inner = self.shape(base)
        if mode is None:
            return inner
        here = mode.value == "append"
        if here:
            self.require_material(base)
        return inner if here == inner.here else Appends(here, inner.members, inner.entries)

    def shape(self, base: object) -> Appends:
        if isinstance(base, TypeAliasType) or is_typeddict(base) or _instance_record(base):
            return self.named(base)
        origin = get_origin(base)
        if origin is Union or origin is UnionType:
            return self.union(base)
        arguments = get_args(base)
        if origin in _MAPPINGS and len(arguments) == 2:
            return Appends(entries=self.position(arguments[1]))
        if origin is list and arguments:
            return Appends(entries=self.position(arguments[0]))
        # 别的容器（tuple、set、Sequence……）推导不走进去，变了就整个替换：写在里面的追加声明兑现不了，拒绝而不是收下。
        if any(_reaches_here(self.position(argument)) for argument in arguments):
            raise TypeError(f"{self.where}: UpdateMode('append') inside {base!r}: only a list, a mapping, a TypedDict or an alias is followed into, this value is replaced whole, so the append cannot be derived")
        return Appends()

    def union(self, base: object) -> Appends:
        """可空与联合：几个取值各自的声明合在一处，值是哪一种，推导走到哪一种的那一份。"""

        node = Appends()
        for member in get_args(base):
            if member is NoneType:
                continue
            part = self.position(member)
            node.here = node.here or part.here
            node.members.update(part.members)
            node.entries = node.entries or part.entries
        return node

    def named(self, base: object) -> Appends:
        """有名字的类型只建一次；先登记一个空位，递归走回自己时拿到的就是它。"""

        known = self.shapes.get(base)
        if known is not None:
            return known
        node = self.shapes[base] = Appends()
        if isinstance(base, TypeAliasType):
            filled = self.position(base.__value__)
        elif is_typeddict(base):
            filled = Appends(members={name: self.position(hint) for name, hint in _safe_type_hints(base).items()})
        else:
            hints = _safe_type_hints(base)
            inside = Appends(members={name: self.position(hints[name]) for name in _record_members(cast(type, base)) if name in hints})
            if _reaches_here(inside):
                raise TypeError(
                    f"{self.where}: UpdateMode('append') inside {cast(type, base).__qualname__}: a dataclass or pydantic model value is replaced whole, "
                    "so the append cannot be derived; use a TypedDict for a record whose member grows"
                )
            filled = Appends()
        node.here, node.members, node.entries = filled.here, dict(filled.members), filled.entries
        return node

    def require_material(self, base: object) -> None:
        underlying = _underlying(base)
        members = get_args(underlying) if get_origin(underlying) in (Union, UnionType) else (underlying,)
        present = [_underlying(member) for member in members if member is not NoneType]
        if not present or not all(member is str or (get_origin(member) or member) is list for member in present):
            raise TypeError(f"{self.where}: UpdateMode('append') describes text or a list that grows at its end, not {base!r}")

    @staticmethod
    def pruned(root: Appends) -> Appends | None:
        """剪掉往下没有任何追加声明的分支；整个字段都没有时为 ``None``，推导照原来的快路径走。"""

        nodes = _reachable(root)
        useful = _leading_to_here(nodes)
        for node in nodes:
            node.members = {key: child for key, child in node.members.items() if id(child) in useful}
            if node.entries is not None and id(node.entries) not in useful:
                node.entries = None
        return root if id(root) in useful else None


def _children(node: Appends) -> list[Appends]:
    return [*node.members.values(), *([] if node.entries is None else [node.entries])]


def _leading_to_here(nodes: list[Appends]) -> set[int]:
    """往下走得到某一处追加声明的节点（按 ``id``）；图里有环，所以反复扩到不再变为止。"""

    useful = {id(node) for node in nodes if node.here}
    grown = True
    while grown:
        grown = False
        for node in nodes:
            if id(node) not in useful and any(id(child) in useful for child in _children(node)):
                useful.add(id(node))
                grown = True
    return useful


def _reachable(root: Appends) -> list[Appends]:
    seen: dict[int, Appends] = {}
    pending = [root]
    while pending:
        node = pending.pop()
        if id(node) not in seen:
            seen[id(node)] = node
            pending.extend(_children(node))
    return list(seen.values())


def _reaches_here(root: Appends) -> bool:
    return any(node.here for node in _reachable(root))


def _instance_record(base: object) -> bool:
    """状态里以实例本身存着、推导当一整块值的记录：dataclass 与 pydantic 模型（TypedDict 在运行时是 dict，不在此列）。"""

    return isinstance(base, type) and (is_dataclass(base) or issubclass(base, BaseModel))


def _record_members(base: type) -> list[str]:
    # pydantic 模型的类注解里还有它自己的 ClassVar 与私有属性；成员以 model_fields 为准。
    if is_dataclass(base):
        return [item.name for item in dataclass_fields(base)]
    return list(cast(type[BaseModel], base).model_fields)


def _safe_type_hints(target: object) -> dict[str, object]:
    """读取解析后的注解，并在前向引用未解析时保留可用的原始注解。

    前向引用可能依赖尚未导入的名称；解析失败时保留原始注解，使调用方仍能
    查看类已经声明的字段和方法。
    """

    try:
        return get_type_hints(target, include_extras=True)
    except (NameError, TypeError):
        return _declared_annotations(target) if callable(target) else {}


def _declared_annotations(target: Callable[..., object]) -> dict[str, object]:
    """``target`` 自己写下的注解，不求值：名字齐全，值是写下的样子，求不出的留成前向引用。

    Python 3.14 起注解惰性求值（PEP 649、PEP 749）：类字典里不再有 ``__annotations__``，读 ``__annotations__``
    属性又按值求，碰到还没绑定的名字就抛 ``NameError``——class 语句执行时，指向这个类自己的注解
    （``parent: Node | None``，3.14 不写 ``from __future__ import annotations`` 也合法）正是这样。只要名字与写下的样子，
    所以按 ``FORWARDREF`` 求。3.13 的 ``get_annotations`` 没有 ``format``，它本来就不求值。
    """

    if sys.version_info >= (3, 14):
        from annotationlib import Format

        return dict(get_annotations(target, format=Format.FORWARDREF))
    return dict(get_annotations(target))


def _class_attribute(cls: type[object], name: str) -> object:
    """沿 MRO 查找最先生效的类属性，未找到时返回内部 sentinel。"""

    for owner in cls.__mro__:
        if name in owner.__dict__:
            return owner.__dict__[name]
    return UNSET


def _field_default(cls: type[object], name: str) -> object:
    """读取字段默认值；工厂在实例首次读取字段时生成默认值。

    :raises TypeError: 默认值写成了 ``dataclasses.field``。LiveObject 不是 dataclass，字段的写法却与 dataclass
        一模一样，``dataclasses.field(...)`` 不会被展开，``Field`` 对象本身成了默认值；描述不碰默认值，错误一直推迟到
        打开对象时深拷贝快照，报在 pickle 深处、不提字段（Hypermorph#056）。所以在这里、指着字段报。
    """

    raw = _class_attribute(cls, name)
    if isinstance(raw, Field):
        raise TypeError(f"{cls.__qualname__}.{name}: use state_field(default=...) or state_field(default_factory=...) instead of dataclasses.field")
    if isinstance(raw, PublicField):
        raw = raw.inner
    if isinstance(raw, StateField):
        if raw.default_factory is not UNSET:
            return UNSET
        return raw.default
    return raw


def _is_class_variable(annotation: object) -> bool:
    """判断注解是否为不属于实例状态面的 ``ClassVar``。"""

    return get_origin(annotation) is ClassVar


def _public_field_annotations(cls: type[object]) -> dict[str, object]:
    """按声明顺序收集公开字段注解，并排除私有名和 ClassVar。"""

    annotations = _safe_type_hints(cls)
    return {name: annotation for name, annotation in annotations.items() if not name.startswith("_") and not _is_class_variable(annotation)}


def _parameter_descriptors(method: object, *, implicit_receiver: bool) -> tuple[tuple[ParameterDescriptor, ...], ParameterDescriptor | None, Explained]:
    """描述绑定后的调用方参数，使用 Python 的方法绑定规则；声明 ``Caller`` 的参数另行交出。"""

    callable_method = cast(Callable[..., object], method)
    # MethodType 用占位接收者取得绑定签名，保留 def method(*items) 的可变参数；
    # 手动删掉首参会丢失整个 *items，而构造领域实例可能执行应用初始化。
    bound = MethodType(callable_method, object()) if implicit_receiver else callable_method
    method_signature: Signature = signature(bound)
    hints = _safe_type_hints(method)
    explained = explain(getdoc(method), frozenset(method_signature.parameters))
    descriptions = explained.parameters
    parameters: list[ParameterDescriptor] = []
    caller: ParameterDescriptor | None = None
    for parameter in method_signature.parameters.values():
        annotation = hints.get(parameter.name, parameter.annotation)
        annotation, metadata = _unwrap_annotated(annotation)
        declared = _declared(annotation, metadata)
        if any(isinstance(item, (Kept, Resident)) for item in _lifecycle_metadata(annotation, declared)):
            # 参数随这一次调用而来、随它而去，没有值可存；说了却什么都不发生。
            where = getattr(method, "__qualname__", repr(method))
            raise TypeError(f"{where}({parameter.name}): Kept() and Resident() belong on state fields, not command parameters")
        default = parameter.default if parameter.default is not Parameter.empty else UNSET
        described = ParameterDescriptor(
            name=parameter.name,
            type_hint=annotation,
            kind=parameter.kind.name.lower(),
            default=default,
            # 暂存 docstring 里 :param: 的那一句；生成 schema 以后，注解里没有声明解释时它才成为解释（_with_schemas）。
            description=descriptions.get(parameter.name),
            metadata=metadata,
            options_from=_metadata_options_from(annotation, declared),
        )
        if any(isinstance(item, Caller) for item in declared):
            caller = _caller_parameter(method, described, caller)
        else:
            parameters.append(described)
    return tuple(parameters), caller, explained


def _caller_parameter(method: object, parameter: ParameterDescriptor, earlier: ParameterDescriptor | None) -> ParameterDescriptor:
    """调用者参数只能有一个，而且只能按名字传。

    位置参数由客户端按顺序填写，一个由 Runtime 填入的位置会让客户端的第 n 个实参落到
    别的参数上；按名字的参数不占位置。两个调用者参数说的是同一件事，描述时就报告。
    """

    where = getattr(method, "__qualname__", repr(method))
    if earlier is not None:
        raise TypeError(f"{where}: only one parameter can be filled by the caller, found {earlier.name!r} and {parameter.name!r}")
    if parameter.kind != "keyword_only":
        raise TypeError(f"{where}({parameter.name}): a Caller() parameter is keyword-only, declare it after *")
    if parameter.options_from is not None:
        raise TypeError(f"{where}({parameter.name}): a Caller() parameter cannot also take OptionsFrom")
    return parameter


def _public_methods(cls: type[object]) -> tuple[tuple[str, object], ...]:
    """按定义顺序收集公开方法，并以子类覆盖的实现为准。"""

    methods: dict[str, object] = {}
    for owner in reversed(cls.__mro__):
        for name, raw in owner.__dict__.items():
            if name.startswith("_") or name in RESERVED_PUBLIC_METHODS:
                continue
            _require_private_judgement(cls, name, raw)
            if isinstance(raw, (staticmethod, classmethod)):
                methods[name] = getattr(cls, name)
            elif isfunction(raw):
                methods[name] = getattr(cls, name)
            else:
                # 子类的值或 property 会遮蔽继承方法，描述随实际属性查找更新。
                methods.pop(name, None)
    return tuple(methods.items())


@cache
def describe_type(cls: type[object]) -> ObjectDescriptor:
    """把 Python 类反射为公开状态面和控制面描述。

    类注解提供字段顺序和类型，类属性提供默认值，``Annotated`` 提供元数据，
    公开方法签名和 docstring 提供命令形状。字段、参数与返回值同时携带 JSON
    Schema，共享定义放在对象一级。

    :param cls: 要描述的 LiveObject 子类。
    :returns: 尚未绑定 Runtime 身份的对象描述。
    :raises ~hypermorph.objects.public_values.UnrepresentableValueError: 某项公开值注解无法成为 JSON 合同。
    """

    fields: list[FieldDescriptor] = []
    for name, annotation in _public_field_annotations(cls).items():
        base_type, metadata = _unwrap_annotated(annotation)
        declared = _declared(base_type, metadata)
        update_mode = _metadata_update_mode(declared)
        lifecycle = _lifecycle_metadata(base_type, declared)
        kept, resident = _first(lifecycle, Kept), _first(lifecycle, Resident)
        _require_lifecycle(f"{cls.__qualname__}.{name}", base_type, update_mode, kept, resident)
        fields.append(
            FieldDescriptor(
                name=name,
                type_hint=base_type,
                default=_field_default(cls, name),
                description=None,
                update_mode=update_mode,
                metadata=metadata,
                kept=kept,
                resident=resident,
                appends=_appends(f"{cls.__qualname__}.{name}", annotation),
            )
        )

    commands: list[CommandDescriptor] = []
    for name, method in _public_methods(cls):
        hints = _safe_type_hints(method)
        return_type = hints.get(
            "return",
            signature(cast(Callable[..., object], method)).return_annotation,
        )
        return_type, return_metadata = _unwrap_annotated(return_type)
        parameters, caller, explained = _parameter_descriptors(method, implicit_receiver=isfunction(_class_attribute(cls, name)))
        commands.append(
            CommandDescriptor(
                name=name,
                parameters=parameters,
                return_type=return_type,
                return_metadata=return_metadata,
                description=explained.summary,
                docstring=getdoc(method),
                explanation=explained.explanation,
                returns=explained.returns,
                raises=explained.raises,
                irreversible=getattr(method, IRREVERSIBLE_ATTRIBUTE, False) is True,
                modifies=getattr(method, MODIFIES_ATTRIBUTE, None),
                caller=caller,
            )
        )
    _require_option_sources(cls, fields, commands)
    _require_modified_fields(cls, fields, commands)
    guards = _guards(cls, frozenset(command.name for command in commands))
    cold_method = _cold_method(cls)
    about = explain(_class_docstring(cls))

    return _with_schemas(
        ObjectDescriptor(
            object_id=None,
            name=cls.__name__,
            qualname=cls.__qualname__,
            module=cls.__module__,
            fields=tuple(fields),
            commands=tuple(commands),
            description=about.summary,
            docstring=_class_docstring(cls),
            explanation=about.explanation,
            errors=tuple(f"{error.__module__}.{error.__qualname__}" for error in getattr(cls, "public_errors", ())),
            guards=guards,
            cold=cold_method is not None,
            cold_method=cold_method,
        )
    )


def _guards(cls: type[object], commands: frozenset[str]) -> tuple[GuardDescriptor, ...]:
    """按定义顺序收集守卫，子类同名属性覆盖或撤销继承的守卫。"""

    collected: dict[str, GuardDescriptor] = {}
    for owner in reversed(cls.__mro__):
        for name, raw in owner.__dict__.items():
            targets = getattr(raw, GUARD_ATTRIBUTE, None) if isfunction(raw) else None
            if targets is None:
                collected.pop(name, None)
                continue
            _require_guard_shape(f"{cls.__qualname__}.{name}", raw, targets, commands)
            collected[name] = GuardDescriptor(name, tuple(dict.fromkeys(targets)))
    return tuple(collected.values())


def _require_guard_shape(where: str, method: object, targets: tuple[str, ...], commands: frozenset[str]) -> None:
    """守卫在每次提交的物化阶段同步求值，参数只有对象自身。

    不满足这些条件、或指向不存在的命令时，描述就报告，而不是等到第一次提交
    才失败。
    """

    function = cast(Callable[..., object], method)
    if iscoroutinefunction(function):
        raise TypeError(f"{where}: a guard is evaluated during commit and cannot be async")
    if signature(MethodType(function, object())).parameters:
        raise TypeError(f"{where}: a guard reads the object's state and takes only self")
    unknown = [target for target in targets if target not in commands]
    if unknown:
        raise TypeError(f"{where}: guards unknown commands {unknown}")


def _cold_method(cls: type[object]) -> str | None:
    """这个类“此刻算不算冷”的判断；子类同名属性覆盖或撤销继承的那一个。

    与守卫一样在提交物化时同步求值、只读对象自己的状态；“此刻算不算冷”只有一个答案，
    两个判断会各说各的，所以一个类最多一个。
    """

    collected: dict[str, object] = {}
    for owner in reversed(cls.__mro__):
        for name, raw in owner.__dict__.items():
            if isfunction(raw) and getattr(raw, COLD_ATTRIBUTE, False):
                collected[name] = raw
            else:
                collected.pop(name, None)
    if len(collected) > 1:
        raise TypeError(f"{cls.__qualname__}: one @cold judgement per class, found {sorted(collected)}")
    for name, raw in collected.items():
        where = f"{cls.__qualname__}.{name}"
        function = cast(Callable[..., object], raw)
        if iscoroutinefunction(function):
            raise TypeError(f"{where}: a @cold judgement is evaluated during commit and cannot be async")
        if signature(MethodType(function, object())).parameters:
            raise TypeError(f"{where}: a @cold judgement reads the object's state and takes only self")
        return name
    return None


_OPTION_CONTAINERS = frozenset({dict, list, set, frozenset, tuple})


def _require_option_sources(cls: type[object], fields: list[FieldDescriptor], commands: list[CommandDescriptor]) -> None:
    """``OptionsFrom`` 必须指向同一对象上的 mapping 或集合字段。

    指向不存在的字段或标量字段时，界面画不出选择框，Runtime 也无从检查取值；
    描述时就报告，比在第一次调用时才发现更容易修正。
    """

    containers = {field.name: get_origin(field.type_hint) or field.type_hint for field in fields}
    for command in commands:
        for parameter in command.parameters:
            source = parameter.options_from
            if source is None:
                continue
            if containers.get(source) not in _OPTION_CONTAINERS:
                raise TypeError(f"{cls.__qualname__}.{command.name}({parameter.name}): OptionsFrom({source!r}) must name a mapping or collection state field")


def _require_modified_fields(cls: type[object], fields: list[FieldDescriptor], commands: list[CommandDescriptor]) -> None:
    """``modifies`` 的每个名字必须是同一对象的公开字段。

    写错的名字会让 Runtime 拒绝每一次真实的修改，而错误要等第一次调用才出现；
    描述时就报告。
    """

    names = {field.name for field in fields}
    for command in commands:
        unknown = [name for name in command.modifies or () if name not in names]
        if unknown:
            raise TypeError(f"{cls.__qualname__}.{command.name}: modifies unknown state fields {unknown}")


def _with_schemas(descriptor: ObjectDescriptor) -> ObjectDescriptor:
    """为全部公开值生成 schema，并让它们共享同一组定义。

    字段与参数的 ``description`` 从这份 schema 读（:func:`declared_text`），不另有来源：页面、help 与 MCP 读到的是
    同一句。参数的注解里没有声明解释时，docstring 里 ``:param:`` 的那一句写进它的 schema，再从那里读。
    """

    # 字段一级的 UpdateMode 已经是描述里的 update_mode，不在 schema 根上再说一遍；值里面各层的照写（UpdateMode 的 schema 钩子）。
    requests: list[tuple[object, JsonSchemaMode]] = [(public_annotation(field.type_hint, tuple(item for item in field.metadata if not isinstance(item, UpdateMode))), "serialization") for field in descriptor.fields]
    for command in descriptor.commands:
        requests.extend((public_annotation(p.type_hint, p.metadata), "validation") for p in (*command.parameters, *_present(command.caller)))
        requests.append((public_annotation(command.return_type, command.return_metadata), "serialization"))
    generated, definitions = schemas(requests)
    _refuse_bytes(descriptor, generated, definitions)
    _refuse_shape_word_names(definitions)
    remaining = iter(generated)

    def described_field(field: FieldDescriptor) -> FieldDescriptor:
        schema = next(remaining)
        return replace(field, value_schema=schema, description=declared_text(schema, definitions, "description"))

    def described_parameter(parameter: ParameterDescriptor) -> ParameterDescriptor:
        schema = next(remaining)
        # :param: 写在这个参数身上，比它的类型（dataclass、别名）自己的说明具体，所以只看参数自己写下的。
        if parameter.description is not None and declared_text(schema, definitions, "description", through_references=False) is None:
            schema = {**schema, "description": parameter.description}
        return replace(parameter, value_schema=schema, description=declared_text(schema, definitions, "description"))

    fields = tuple(described_field(field) for field in descriptor.fields)
    commands = tuple(
        replace(
            command,
            parameters=tuple(described_parameter(p) for p in command.parameters),
            caller=None if command.caller is None else described_parameter(command.caller),
            return_schema=next(remaining),
        )
        for command in descriptor.commands
    )
    return replace(descriptor, fields=fields, commands=commands, schema_definitions=definitions)


def _refuse_bytes(descriptor: ObjectDescriptor, generated: list[dict[str, object]], definitions: dict[str, object]) -> None:
    """``bytes`` 出现在哪个公开值里（直接写、经别名或嵌在 dataclass 里），就点名哪一个。"""

    places = [f"{descriptor.name}.{field.name}" for field in descriptor.fields]
    for command in descriptor.commands:
        places.extend(f"{descriptor.name}.{command.name}({p.name})" for p in (*command.parameters, *_present(command.caller)))
        places.append(f"{descriptor.name}.{command.name} -> return")
    for place, schema in zip(places, generated, strict=True):
        if carries_format(schema, definitions, "binary"):
            raise UnrepresentableValueError(f"{place}: bytes is not a public value, the wire is JSON; put the bytes in a ContentStore and hold a hypermorph.Content reference")


def _refuse_shape_word_names(definitions: dict[str, object]) -> None:
    """类型的名字与形状词相同时当场报：前端那张表里两者是同一个键（:ref:`一张表：前端点名`）。"""

    for definition in definitions.values():
        name = cast(dict[str, object], definition).get("name") if isinstance(definition, dict) else None
        if name in SHAPE_KINDS:
            raise TypeError(f"type {name!r} has the name of a shape word; in the matching table they would be one key, so give the type another name")


def _present(parameter: ParameterDescriptor | None) -> tuple[ParameterDescriptor, ...]:
    return () if parameter is None else (parameter,)
