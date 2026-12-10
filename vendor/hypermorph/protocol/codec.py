"""描述、Snapshot、更新和命令结果的 JSON 边界转换。

Python 反射产生类型对象和元数据实例。本模块将对象描述、状态与命令结果
组织为 JSON 形状，供 HTTP 和 JavaScript 客户端消费。

公开载荷的结构已是线上形状，值仍是领域值；其中的帧数据是独立副本。
:func:`frame_bytes` 只在编码调用内借用帧的内部值，不交出中间载荷。字节由
:func:`~hypermorph.objects.public_values.wire_json` 一遍编出。服务端不再用
``SnapshotMessage`` 等模型校验自己产出的载荷：序列化器的产物只可能是 JSON，Snapshot
的版本由它自己的构造守着；校验是收下的一侧的事：``*_from_json`` 自己解析 JSON 文本、校验一遍，收下解析出的新容器。
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from copy import deepcopy
from typing import Any, cast

from jsonpointer import JsonPointer

from hypermorph.clients.contracts import contract_id, type_name
from hypermorph.commands import CommandResult
from hypermorph.objects.descriptors import (
    CommandDescriptor,
    FieldDescriptor,
    ObjectDescriptor,
    ObjectLife,
    ParameterDescriptor,
    Raised,
)
from hypermorph.objects.fields import UNSET as _UNSET
from hypermorph.objects.fields import Kept, Resident
from hypermorph.objects.public_values import wire_json
from hypermorph.protocol.display import display_value
from hypermorph.state import ObservationFrame, Snapshot, StateUpdate
from hypermorph.state.paths import path_text

from .models import (
    DescriptorMessage,
    ParameterMessage,
    ResultMessage,
    SnapshotMessage,
    UpdateMessage,
    ValueMessage,
    WriteOperationMessage,
)


def _descriptor_metadata(metadata: tuple[object, ...]) -> list[object]:
    """将描述中的元数据按声明顺序转换为 JSON 载荷。"""

    return [display_value(item) for item in metadata]


def _parameter_to_dict(parameter: ParameterDescriptor) -> dict[str, object]:
    """把一个参数描述转换为 JSON mapping。"""

    result: dict[str, object] = {
        "name": parameter.name,
        "type": type_name(parameter.type_hint),
        "kind": parameter.kind,
        "required": parameter.required,
        "description": parameter.description,
        "metadata": _descriptor_metadata(parameter.metadata),
        "value_schema": deepcopy(parameter.value_schema),
        "options_from": parameter.options_from,
    }
    if parameter.has_default:
        result["default"] = display_value(parameter.default)
    return result


def _command_to_dict(command: CommandDescriptor) -> dict[str, object]:
    """把一个命令描述转换为 JSON mapping。"""

    return {
        "name": command.name,
        "parameters": [_parameter_to_dict(parameter) for parameter in command.parameters],
        "return_type": type_name(command.return_type),
        "description": command.description,
        "docstring": command.docstring,
        "explanation": command.explanation,
        "returns": command.returns,
        "raises": [{"type": item.type, "description": item.description} for item in command.raises],
        "return_schema": deepcopy(command.return_schema),
        "irreversible": command.irreversible,
        "modifies": None if command.modifies is None else list(command.modifies),
        "caller": None if command.caller is None else _parameter_to_dict(command.caller),
    }


def descriptor_to_dict(descriptor: ObjectDescriptor) -> dict[str, object]:
    """将反射对象描述转换为与传输方式无关的 JSON mapping。

    反射描述按类缓存并在所有持有者之间共享；schema 以普通字典形式存在其中，
    所以交出的 mapping 复制它们，持有者修改结果不会改变其他人看到的描述。
    ``contract`` 是 :func:`hypermorph.clients.contracts.contract_id`：具体句柄取得对象时
    只比较这个标识。

    :param descriptor: Python 反射层生成的对象描述。
    :returns: 类型提示已转成字符串的 JSON mapping。
    """

    fields: list[dict[str, object]] = []
    for field in descriptor.fields:
        item: dict[str, object] = {
            "name": field.name,
            "type": type_name(field.type_hint),
            "description": field.description,
            "update_mode": field.update_mode,
            "metadata": _descriptor_metadata(field.metadata),
            "value_schema": deepcopy(field.value_schema),
            "kept": None if field.kept is None else {"survives": field.kept.survives, "may_lose": field.kept.may_lose},
            "resident": None if field.resident is None else {"last": field.resident.last},
        }
        if field.has_default:
            item["default"] = display_value(field.default)
        fields.append(item)
    return {
        "object_id": descriptor.object_id,
        "life": None if descriptor.life is None else life_payload(descriptor.life),
        "name": descriptor.name,
        "qualname": descriptor.qualname,
        "module": descriptor.module,
        "description": descriptor.description,
        "docstring": descriptor.docstring,
        "explanation": descriptor.explanation,
        "fields": fields,
        "commands": [_command_to_dict(command) for command in descriptor.commands],
        "errors": list(descriptor.errors),
        "schema_definitions": deepcopy(descriptor.schema_definitions or {}),
        "cold": descriptor.cold,
        "contract": contract_id(descriptor),
    }


def _parameter_from_message(parameter: ParameterMessage) -> ParameterDescriptor:
    return ParameterDescriptor(
        name=parameter.name,
        type_hint=parameter.type,
        kind=parameter.kind,
        default=parameter.default if "default" in parameter.model_fields_set else _UNSET,
        description=parameter.description,
        metadata=tuple(parameter.metadata),
        value_schema=parameter.value_schema,
        options_from=parameter.options_from,
    )


def descriptor_from_dict(data: Mapping[str, object]) -> ObjectDescriptor:
    """验证线上描述，再构造客户端消费的反射值。"""
    message = DescriptorMessage.model_validate(data)
    fields = tuple(
        FieldDescriptor(
            name=raw.name,
            type_hint=raw.type,
            default=raw.default if "default" in raw.model_fields_set else _UNSET,
            description=raw.description,
            update_mode=raw.update_mode,
            metadata=tuple(raw.metadata),
            value_schema=raw.value_schema,
            kept=None if raw.kept is None else Kept(raw.kept.survives, raw.kept.may_lose),
            resident=None if raw.resident is None else Resident(raw.resident.last),
        )
        for raw in message.fields
    )
    commands = tuple(
        CommandDescriptor(
            name=raw.name,
            parameters=tuple(_parameter_from_message(parameter) for parameter in raw.parameters),
            return_type=raw.return_type,
            description=raw.description,
            docstring=raw.docstring,
            explanation=raw.explanation,
            returns=raw.returns,
            raises=tuple(Raised(item.type, item.description) for item in raw.raises),
            return_schema=raw.return_schema,
            irreversible=raw.irreversible,
            modifies=None if raw.modifies is None else tuple(raw.modifies),
            caller=None if raw.caller is None else _parameter_from_message(raw.caller),
        )
        for raw in message.commands
    )
    return ObjectDescriptor(
        object_id=message.object_id,
        life=None if message.life is None else ObjectLife(message.life.runtime, message.life.order),
        name=message.name,
        qualname=message.qualname,
        module=message.module,
        fields=fields,
        commands=commands,
        description=message.description,
        docstring=message.docstring,
        explanation=message.explanation,
        errors=tuple(message.errors),
        schema_definitions=message.schema_definitions,
        cold=message.cold,
    )


def snapshot_payload(snapshot: Snapshot) -> dict[str, object]:
    """完整 Snapshot 的线上载荷：``version``、``state``、``unavailable`` 与 ``cold``，值仍是领域值。

    修改载荷（包括嵌套值）不会改动快照。
    """

    return {"version": snapshot.version, "state": snapshot.to_dict(), "unavailable": dict(snapshot.unavailable), "cold": snapshot.cold}


def snapshot_schema(descriptor: ObjectDescriptor, refer: Callable[[Mapping[str, Any] | None], dict[str, Any]]) -> dict[str, Any]:
    """:func:`snapshot_payload` 的 JSON Schema：状态的每个字段取描述里的 schema。

    :param refer: 取一个字段 schema 的写法；描述里的引用写成 ``#/$defs/X``，读者把共享定义放在别处时由它改写。
    """

    state = {
        "type": "object",
        "properties": {field.name: refer(field.value_schema) for field in descriptor.fields},
        "required": [field.name for field in descriptor.fields],
    }
    return {
        "type": "object",
        "properties": {
            "version": {"type": "integer", "minimum": 0},
            "state": state,
            "unavailable": {
                "type": "object",
                "additionalProperties": {"type": "string"},
                "description": "此刻不能执行的命令到原因，与状态同属一个版本",
            },
            "cold": {"type": "boolean"},
        },
        "required": ["version", "state", "unavailable", "cold"],
    }


def life_payload(life: ObjectLife) -> dict[str, object]:
    """一生的线上载荷：``runtime`` 与 ``order``，描述与多对象观察流的事件都用它。"""

    return {"runtime": life.runtime, "order": life.order}


def update_payload(update: StateUpdate) -> dict[str, object]:
    """一份 StateUpdate 的线上载荷：起点、版本与操作，不可用表变化时另含 ``unavailable``，冷不冷变化时另含 ``cold``。

    与 :meth:`~hypermorph.state.StateUpdate.to_dict` 一样，修改载荷（包括操作里的嵌套值）不会改动更新。
    """

    return update.to_dict()


def _encode_update(update: StateUpdate) -> bytes:
    # 追赶帧可能有几千条操作，深拷贝会再走一遍所有载荷。只在这里借用操作的值，只交出字节。
    operations: list[dict[str, object]] = []
    for operation in update.operations:
        entry: dict[str, object] = {"operation": operation.kind, "path": path_text(operation.path)}
        if operation.kind != "remove":
            entry["value"] = operation._value
        operations.append(entry)
    payload: dict[str, object] = {"since": update.since, "version": update.version, "operations": operations}
    if update.unavailable is not None:
        payload["unavailable"] = dict(update.unavailable)
    if update.cold is not None:
        payload["cold"] = update.cold
    return wire_json(payload)


def frame_bytes(frame: ObservationFrame) -> bytes:
    """一帧编好的线上字节：第一次编码时记在帧上，之后交回同一份。

    同一帧交给每位观察者，近期增量量过它的大小，基线也可能先被量过（:ref:`近期增量住在对象上`）：
    帧不可变，同一帧编出的字节总相同，所以只编一次。编码期间借用内部值，调用方只拿到不可变字节。

    :raises ValueError: 帧里有值编码不了；不记下，下次照样抛出。
    """

    cached = frame._wire
    if cached is None:
        if isinstance(frame, Snapshot):
            cached = wire_json({"version": frame.version, "state": frame._state, "unavailable": dict(frame.unavailable), "cold": frame.cold})
        else:
            cached = _encode_update(frame)
        object.__setattr__(frame, "_wire", cached)
    return cached


def result_payload(result: CommandResult) -> dict[str, object]:
    """已提交命令结果的线上载荷：返回值、这次提交的完整 Snapshot 与 StateUpdate。

    ``snapshot`` 与 ``update`` 和各自的公开载荷一样，与提交的帧隔离。
    """

    return {
        "object_id": result.object_id,
        "value": result.value,
        "snapshot": snapshot_payload(result.snapshot),
        "update": update_payload(result.update),
    }


def value_payload(result: CommandResult) -> dict[str, object]:
    """只有业务值的线上载荷：调用命令方法的人只要它，Snapshot 与更新不必过线。"""

    return {"value": result.value}


def value_schema(command: CommandDescriptor, refer: Callable[[Mapping[str, Any] | None], dict[str, Any]]) -> dict[str, Any]:
    """:func:`value_payload` 的 JSON Schema：``value`` 取命令返回值的 schema；``refer`` 同 :func:`snapshot_schema`。"""

    return {"type": "object", "properties": {"value": refer(command.return_schema)}, "required": ["value"]}


def snapshot_from_json(data: str | bytes) -> Snapshot:
    """解析并校验一份完整快照的 JSON，构造本地 Snapshot。

    :raises ValueError: 不是 JSON，或信封不合格：版本为负、``state`` 不是对象、不可用表的原因不是字符串等（pydantic 的
        ``ValidationError`` 是 ``ValueError``）。
    """

    return _snapshot(SnapshotMessage.model_validate(json.loads(data)))


def update_from_json(data: str | bytes) -> StateUpdate:
    """解析并校验一份更新的 JSON：操作信封经模型校验，JSON Pointer 解析路径。"""

    return _update(UpdateMessage.model_validate(json.loads(data)))


def result_from_json(data: str | bytes) -> CommandResult:
    """解析并一次校验命令结果的 JSON，值、快照和更新按同一线上合同交付。"""

    message = ResultMessage.model_validate(json.loads(data))
    return CommandResult(message.object_id, message.value, _snapshot(message.snapshot), _update(message.update))


def value_from_json(data: str | bytes) -> object:
    """解析并校验只有业务值的命令回答，交出线上形状的业务值。"""

    return ValueMessage.model_validate(json.loads(data)).value


def _snapshot(message: SnapshotMessage) -> Snapshot:
    # 状态的容器由这一次 json.loads 新建（值上不再校验，校验不复制它们），只归这次解码，交出去以后没有别人
    # 持有，所以 Snapshot 直接收下、不再深拷贝。这一点要求解析发生在这里：交进来的若是调用方手里的 dict，
    # 收下它就会与调用方共享内部状态——所以入口收 JSON 文本，不收 dict。
    return Snapshot._adopt(cast(dict[str, object], message.state), message.version, message.unavailable, message.cold)


def _update(message: UpdateMessage) -> StateUpdate:
    from hypermorph.state import StateOperation

    return StateUpdate(
        tuple(
            StateOperation(
                operation.operation,
                tuple(JsonPointer(operation.path).parts),
                operation.value if isinstance(operation, WriteOperationMessage) else None,
            )
            for operation in message.operations
        ),
        version=message.version,
        unavailable=message.unavailable,
        cold=message.cold,
        since=message.since,
    )


__all__ = [
    "descriptor_from_dict",
    "descriptor_to_dict",
    "frame_bytes",
    "result_from_json",
    "result_payload",
    "snapshot_from_json",
    "snapshot_payload",
    "update_from_json",
    "update_payload",
    "value_from_json",
    "value_payload",
]
