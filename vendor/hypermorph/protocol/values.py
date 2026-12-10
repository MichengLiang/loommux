"""线上值按领域注解恢复结构化类型，交付失败保留已经形成的提交。

只有具体句柄解码：它手里有领域类型。值的形状由句柄有没有领域类型决定，不由传输
决定（见 Python 客户端参考的“值的形状”）。
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, MutableMapping, MutableSequence, Sequence
from dataclasses import replace
from types import UnionType
from typing import Annotated, Any, Union, get_args, get_origin, get_type_hints, is_typeddict

from hypermorph.commands import CommandResult
from hypermorph.objects.descriptors import ObjectDescriptor
from hypermorph.objects.public_values import PublicValueError, explained, parse, public_annotation
from hypermorph.state import ObservationFrame, Snapshot, StateOperation, StateUpdate, apply_frame

_UNRESOLVED = object()


def decode_value(value: object, annotation: object) -> object:
    """按共享契约把线上值恢复为领域类型，与 Runtime 在对象边界上使用同一个解析器。

    远端描述中的类型若只剩名称字符串（客户端没有共享领域类型），值保持线上形状。
    """

    if isinstance(annotation, str):
        return value
    return parse(public_annotation(annotation), value)


def decode_snapshot(snapshot: Snapshot, contract: ObjectDescriptor) -> Snapshot:
    try:
        # 解码只替换契约里的字段，解出的值是新构造的；其余字段与输入共享，新 Snapshot 直接收下。
        state = dict(snapshot._state)
        for field in contract.fields:
            if field.name in state:
                state[field.name] = decode_value(state[field.name], field.type_hint)
        return Snapshot._adopt(state, snapshot.version, snapshot.unavailable, snapshot.cold)
    except Exception as error:
        raise PublicValueError(explained(error), phase="delivery", committed=True) from error


def _unwrap(annotation: object) -> object:
    """去掉不改变值形状的一层：``Annotated`` 的元数据，与只有一个非 None 分支的 union。"""

    while True:
        origin, arguments = get_origin(annotation), get_args(annotation)
        if origin is Annotated:
            annotation = arguments[0]
            continue
        if origin in {Union, UnionType}:
            branches = [argument for argument in arguments if argument is not type(None)]
            if len(branches) == 1:
                annotation = branches[0]
                continue
        return annotation


def _path_type(annotation: object, path: tuple[str, ...]) -> object:
    """沿状态路径找到操作值的注解；走不通时返回 ``_UNRESOLVED``。

    走不通不能退回 ``Any``：那样这一条操作的值保持线上形状，与同一帧的快照、与解码过的
    其余操作混成两种形状（例如 ``dict[str, Color] | None`` 里新加的一项是 ``str``，快照里
    是 ``Color``）。调用方把这个字段整体解码，改写成字段的 ``replace``。
    """

    for segment in path:
        if annotation is Any or annotation in {dict, list, object}:
            # 没有声明元素类型：线上的值就是它的领域形状。
            return Any
        annotation = _step(_unwrap(annotation), segment)
        if annotation is _UNRESOLVED:
            return annotation
    return annotation


def _step(annotation: object, segment: str) -> object:
    """从容器的注解走到 ``segment`` 处元素的注解。

    只走解码以后仍是 dict 或 list 的容器：解码后的帧要能折叠到解码后的状态上（见
    :func:`_decode_update`）。dataclass、tuple 等解码成别的类型，操作的路径在解码后的
    状态里走不下去，所以这里走不通，由调用方整字段解码。
    """

    origin, arguments = get_origin(annotation), get_args(annotation)
    if origin in {list, Sequence, MutableSequence} and arguments:
        return arguments[0]
    if origin in {dict, Mapping, MutableMapping} and arguments:
        return arguments[1]
    if is_typeddict(annotation):
        return get_type_hints(annotation, include_extras=True).get(segment, _UNRESOLVED)
    return _UNRESOLVED


def _operation_type(operation: StateOperation, field: object) -> object:
    annotation = _path_type(field, operation.path[1:])
    if operation.kind == "append" and annotation is not _UNRESOLVED and annotation is not Any:
        container = _unwrap(annotation)
        if get_origin(container) in {list, Sequence, MutableSequence} and get_args(container):
            annotation = get_args(container)[0]
        elif container in {list, object}:
            annotation = Any
        elif container is not str:
            # 追加只对文本与列表成立；解码成 tuple 等别的类型时，解码后的状态上追加不上去。
            annotation = _UNRESOLVED
    return annotation


def _decode_update(update: StateUpdate, contract: ObjectDescriptor, after: Mapping[str, object]) -> StateUpdate:
    """解码一帧更新；``after`` 是这帧应用以后的线上状态（可以是 Snapshot 的内部状态）。

    一个字段上只要有一条操作的路径走不通注解，这个字段的全部操作合成一条 ``replace``，
    值取 ``after`` 里的整个字段解码：同一帧里不混两种形状，解码后的帧也总能折叠到解码后的
    状态上。只有这时才读 ``after``，而且只读那一个字段；解码经 :func:`parse` 构造新值，
    ``after`` 里的对象不会被交出去。
    """

    fields = {f.name: f.type_hint for f in contract.fields}
    whole = {operation.path[0] for operation in update.operations if _operation_type(operation, fields.get(operation.path[0], Any)) is _UNRESOLVED}
    operations = []
    replaced: set[str] = set()
    for operation in update.operations:
        name = operation.path[0]
        if name in whole:
            if name not in replaced:
                replaced.add(name)
                operations.append(StateOperation.replace((name,), decode_value(after[name], fields[name])) if name in after else StateOperation.remove((name,)))
            continue
        value = operation.value
        if operation.kind != "remove":
            value = decode_value(value, _operation_type(operation, fields.get(name, Any)))
        operations.append(StateOperation(operation.kind, operation.path, value))
    return StateUpdate(tuple(operations), version=update.version, unavailable=update.unavailable, cold=update.cold, since=update.since)


def decode_return(value: object, contract: ObjectDescriptor, name: str) -> object:
    """按契约里这条命令的返回注解解码业务值；交付失败不会撤销服务端已经提交的状态。

    方法投影只交付业务值，只解码它：结果里的 Snapshot 不交给调用方，整份解码它只会让一次方法
    调用的成本随状态大小增长。
    """

    command = next(c for c in contract.commands if c.name == name)
    try:
        return decode_value(value, command.return_type)
    except Exception as error:
        raise PublicValueError(explained(error), phase="delivery", committed=True) from error


def decode_result(result: CommandResult, contract: ObjectDescriptor, name: str) -> CommandResult:
    """共享契约取得领域类型，交付完整的一次提交：业务值、整份状态与这次的更新。

    交付失败不会撤销服务端已经提交的状态。
    """

    value = decode_return(result.value, contract, name)
    snapshot = decode_snapshot(result.snapshot, contract)
    try:
        update = _decode_update(result.update, contract, result.snapshot._state)
    except Exception as error:
        raise PublicValueError(explained(error), phase="delivery", committed=True) from error
    return replace(result, value=value, snapshot=snapshot, update=update)


def frame_decoder(contract: ObjectDescriptor) -> Callable[[ObservationFrame], ObservationFrame]:
    """逐帧解码一条观察：基线整份解码，更新按操作解码。

    解码更新要知道这帧应用以后的线上状态（见 :func:`_decode_update`），所以解码器自己
    在线上形状里跟着物化一份。物化按路径复制，整字段回退时才读其中那一个字段，一帧的
    成本因此跟着改动走，不跟着状态大小走。
    """

    wire: Snapshot | None = None

    def decode(frame: ObservationFrame) -> ObservationFrame:
        nonlocal wire
        wire = apply_frame(wire, frame)
        if isinstance(frame, Snapshot):
            return decode_snapshot(frame, contract)
        try:
            return _decode_update(frame, contract, wire._state)
        except Exception as error:
            raise PublicValueError(explained(error), phase="delivery", committed=True) from error

    return decode
