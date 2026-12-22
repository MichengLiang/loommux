"""公共定义的匹配与具体句柄契约。

领域定义同时服务动态内省与静态开发。匹配比较调用和状态事实，说明的修辞
调整不会使客户端拒绝对象；参数、类型、默认值及状态更新模式改变则需要
调用方重新检查依赖。类型名称也用于线上投影，使本地与远端采用同一比较。

契约只从一份描述算出，不问是谁在比：服务端、客户端、存储与终端都来这里取，所以它与描述住在一处
（:ref:`子包之间的方向`）。

契约怎样比较只写在 Python 这一处。服务端把 :func:`contract_id` 放进每份线上描述，
生成的 TypeScript 句柄带着生成时的同一个标识，Node 客户端只比较两个字符串；Python
客户端用同一个函数比较。两种语言各写一份比较规则时，规则会在某次修改后悄悄分开
（Hypermorph#015：服务端默认 dict 的键序变了，Python 判相符，Node 判不符）。

默认值按它在线上描述里的样子进入契约（:func:`hypermorph.objects.display.display_value`，
线上描述写默认值用的也是它）：领域描述与它往返后的线上描述因此在构造上得到同一个
标识。契约曾自己再写一份归一规则，mapping 的键保留原样，线上却写成 ``str(key)``，
``{1: "a"}`` 这样的默认值就让本地与远端算出不同的标识。``1`` 与 ``"1"`` 这样的键归一后
撞成同一个，线上本来就分不开它们，契约也不区分。键的先后由 :func:`contract_id` 的
``sort_keys`` 抹平。

契约不包含的事实，同样是有意的：

* 取值约束（``Annotated`` 里的 ``Ge``、``OptionsFrom``）：它们是值的形状，由 schema 与
  help 交付，``type_expression`` 也不把它们写进类型；调用方写错了值，命令以输入错误
  拒绝，而不是在取得对象时拒绝整个句柄。
* ``modifies``：只读与否是服务端的并发语义，调用方怎样调用、得到什么都不随它变。
* 调用者参数（``Caller``）：调用者由连接声明、由 Runtime 注入（见 :ref:`调用者：命令记下是谁按的`），
  不在生成句柄的签名里。连接没有声明调用者时，这条命令在接纳时以输入错误拒绝并说明
  原因——与取值约束一样在调用时说清，而不是取得对象时拒绝整个句柄。
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from inspect import Parameter
from types import UnionType
from typing import Annotated, Any, Literal, Union, get_args, get_origin

from .descriptors import ObjectDescriptor
from .display import display_value
from .fields import UNSET


class ContractMismatchError(TypeError):
    """对象公开定义与调用方选定的具体句柄不匹配，业务尚未执行。"""


def type_expression(annotation: object, name: Callable[[object], str]) -> str:
    """把注解写成 Python 源码里的类型表达式；``name`` 决定一个具体类型怎样被称呼。

    契约标识与生成的客户端源码共用这一个函数：两处各写一份时，契约那一份曾经
    丢掉字面值的引号，使 ``Literal[1]`` 与 ``Literal['1']`` 得到同一个标识。

    ``Annotated`` 只写出里面的类型。顶层的 ``Annotated`` 在反射时已经剥掉，嵌套在
    union 或容器里的也要同样处理：约束是值的形状，由 schema 与 help 交付；写进类型
    表达式，``Ge(1)`` 这样的元数据会被当成要导入的类型。
    """

    if annotation is Parameter.empty or annotation is Any:
        return "Any"
    if annotation is None or annotation is type(None):
        return "None"
    if annotation is Ellipsis:
        return "..."
    origin, arguments = get_origin(annotation), get_args(annotation)
    if origin is Annotated:
        return type_expression(arguments[0], name)
    if origin in {UnionType, Union}:
        return " | ".join(type_expression(argument, name) for argument in arguments)
    if origin is Literal:
        return f"Literal[{', '.join(repr(argument) for argument in arguments)}]"
    if origin is not None:
        inner = ", ".join(type_expression(argument, name) for argument in arguments)
        return f"{type_expression(origin, name)}[{inner}]"
    return name(annotation)


def _qualified(annotation: object) -> str:
    # 线上描述里的类型已经是标识字符串，比较时原样使用。
    if isinstance(annotation, str):
        return annotation
    module = getattr(annotation, "__module__", "")
    name = getattr(annotation, "__qualname__", getattr(annotation, "__name__", str(annotation)))
    return name if module in {"", "builtins", "typing"} else f"{module}.{name}"


def type_name(annotation: object) -> str:
    """生成本地与线上共同使用的类型标识，应用类型保留模块归属。"""

    return type_expression(annotation, _qualified)


def _default(value: object) -> object:
    # 线上描述写出的默认值已经是这个形状，再显示一遍不变；本地的领域值在这里变成同一个形状。
    return ("absent",) if value is UNSET else display_value(value)


type _Shape = tuple[str, str, tuple[str, ...], tuple[tuple[str, str, str], ...], tuple[tuple[str, str, tuple[object, ...]], ...]]
"""契约的形状：模块、限定名、公开错误，逐个字段（名字、类型、更新方式），逐个命令（名字、返回类型、参数）。"""


def contract_shape(descriptor: ObjectDescriptor) -> _Shape:
    """提取调用方依赖的公共事实，身份由应用定位，说明由内省读取。"""

    return (
        descriptor.module,
        descriptor.qualname,
        descriptor.errors,
        tuple((field.name, type_name(field.type_hint), field.update_mode) for field in descriptor.fields),
        tuple(
            (
                command.name,
                type_name(command.return_type),
                tuple(
                    (
                        p.name,
                        p.kind,
                        type_name(p.type_hint),
                        p.has_default,
                        _default(p.default) if p.has_default else None,
                    )
                    for p in command.parameters
                ),
            )
            for command in descriptor.commands
        ),
    )


def require_contract(expected: ObjectDescriptor, actual: ObjectDescriptor) -> None:
    """取得对象时报告不匹配，调用者在执行前修正依赖。"""

    if contract_id(expected) != contract_id(actual):
        raise ContractMismatchError(f"{actual.object_id!r} does not match {expected.module}.{expected.qualname}")


def contract_id(descriptor: ObjectDescriptor) -> str:
    """契约的标识：``contract_shape`` 规范序列化后的 SHA-256 十六进制摘要。

    领域类反射出的描述与它的线上描述得到同一个标识，所以服务端算一次放进线上描述，
    客户端拿生成时记下的标识比较字符串即可，不必再懂规范化规则。

    序列化用 ``sort_keys`` 与紧凑分隔符的 JSON：默认值已是线上的显示形状（JSON 写不出
    的对象在那里就写成了 ``repr``），元组写成数组，mapping 的键排序，结果与插入顺序和
    缩进无关。取摘要而不直接用这段 JSON：标识随每份描述与生成的模块分发，没有人
    需要读它的内容；不匹配时要知道差在哪里，在 Python 里比较 ``contract_shape``。
    """

    return hashlib.sha256(_canonical(contract_shape(descriptor)).encode("utf-8")).hexdigest()


def contract_gaps(required: ObjectDescriptor, actual: ObjectDescriptor) -> tuple[tuple[str, str], ...]:
    """``actual`` 缺了、或形状与 ``required`` 对不上的那些；空的就是覆盖：``required`` 的每一样 ``actual`` 都有，形状相同。

    继承一个零件再装配时用它：子类多出来的不算，类的名字也不比（:ref:`具体句柄就是契约`）。要问“是不是同一个类”，
    比较 :func:`contract_id`。逐样的比较与它用同一份形状、同一种序列化，领域描述与线上描述结论相同。

    :returns: ``(种类, 名字)``，照 ``required`` 声明的先后；种类是 ``"field"``、``"command"``、``"error"``，
        公开错误的名字是它的标识 ``模块.类名``。
    """

    there = _parts(actual)
    return tuple(part for part, form in _parts(required).items() if there.get(part) != form)


def _parts(descriptor: ObjectDescriptor) -> dict[tuple[str, str], str]:
    """契约里逐样的事实：(种类, 名字) → 规范形式。"""

    _, _, errors, fields, commands = contract_shape(descriptor)
    return {
        **{("field", form[0]): _canonical(form) for form in fields},
        **{("command", form[0]): _canonical(form) for form in commands},
        **{("error", identifier): identifier for identifier in errors},
    }


def _canonical(form: object) -> str:
    return json.dumps(form, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
