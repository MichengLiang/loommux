"""从两个状态推导结构变化，用 JSON Patch 应用；文本追加保留字段操作的含义。

推导与比较用同一种“相同”（:func:`~hypermorph.state.values.values_equal`）：一边比较一边
记下不同处，只往精确的 dict（键都是 str）与精确的 list 里走，操作落在值不同的最深处，
也就是 mapping 的键与 list 的下标。其余的值（dict 子类、tuple、dataclass、带非 str 键的
dict）可能依赖自己的复制和比较语义，在自己的位置整体替换，Snapshot 保留其类型。

应用一次更新只复制操作路径上的容器（``copy.copy``，保留 dict 子类等容器类型），其余子树与
输入的 Snapshot 共享；载荷取自操作，本来就是副本。新状态由新 Snapshot 收下，它的出口照样
交副本，同一提交交给多个消费者时各自持有独立数据（见 :mod:`hypermorph.state.snapshot`）。
复制先于每一次就地修改，所以一条操作失败时，输入的 Snapshot 原样不动。

同一路径上的普通字符串追加可以攒起来一次接上：一份追赶更新里同一段文字常常追加几千次，逐条接
每次都复制整段文字（:ref:`追赶更新是一帧`）。列表的每次追加都是一项，字符串子类可能自定义加法，
两者都不合并。
"""

from __future__ import annotations

import copy
import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import cast

from jsonpatch import JsonPatch, JsonPatchException
from jsonpointer import JsonPointer, JsonPointerException

from .paths import StatePath
from .snapshot import Snapshot
from .update import ObservationFrame, OperationKind, StateOperation, StateUpdate
from .values import _WIRE_SCALARS, values_equal

_ABSENT = object()


@dataclass(eq=False, slots=True)
class Appends:
    """一个值里声明了追加的位置，由字段的类型建出（``UpdateMode("append")`` 写在哪一层，见 :ref:`普通 Python 与 self.state`）。

    ``here`` 是这一处自己声明了追加；``members`` 按成员名往下走记录（TypedDict）；``entries`` 是 mapping 的任意一个值、
    列表的任意一个元素。递归的类型建出来是一张有环的图：推导只沿着值往下走，值是有限的，环不会让它停不下来。
    建的时候已经剪掉了没有任何追加声明的分支，没有声明的地方是 ``None``，推导照原来的快路径走。
    """

    here: bool = False
    members: dict[str, Appends] = field(default_factory=dict)
    entries: Appends | None = None

    def child(self, key: str) -> Appends | None:
        """往下一层：记录的成员按名字，mapping 的值与列表的元素不看键。"""

        return self.members.get(key) or self.entries


#: 只有这一处声明了追加：顶层字段的提示，``diff_snapshots`` 的 ``append_paths`` 与它同义。
APPEND_HERE = Appends(here=True)


def json_compatible(value: object) -> bool:
    """JSON 编码再解码以后，结构、标量类型与键都原样回来。"""
    try:
        encoded = json.dumps(value, ensure_ascii=False, allow_nan=False)
        decoded = json.loads(encoded)
    except (TypeError, ValueError):
        return False
    return type(decoded) is type(value) and decoded == value


def _prepare_parent(state: dict[str, object], path: StatePath) -> None:
    """领域写入便利创建缺失或 None 的父 mapping，具体写入交给 JsonPatch。"""
    for length in range(1, len(path)):
        pointer = JsonPointer.from_parts(path[:length])
        value = pointer.resolve(state, None)
        if value is None:
            JsonPatch([{"op": "add", "path": pointer.path, "value": {}}]).apply(state, in_place=True)
        elif not isinstance(value, (dict, list)):
            raise TypeError(f"cannot descend through {pointer.path}")


def _own_path(state: dict[str, object], path: StatePath, owned: set[int], *, include_last: bool) -> None:
    """把路径上的容器换成这次应用自己的浅副本，之后才能就地修改。

    ``owned`` 记着已经换过的容器，同一次应用里的后续操作不再复制。走到缺失、``None`` 或不是
    容器的位置就停下：缺失与 ``None`` 由 :func:`_prepare_parent` 新建，其余的会让操作失败。
    """
    node: object = state
    for key in path if include_last else path[:-1]:
        if isinstance(node, dict):
            child = node.get(key)
        elif isinstance(node, list) and key.isdigit() and int(key) < len(node):
            child = node[int(key)]
        else:
            return
        if not isinstance(child, (dict, list)):
            return
        if id(child) not in owned:
            child = copy.copy(child)
            owned.add(id(child))
            if isinstance(node, dict):
                node[key] = child
            else:
                cast(list[object], node)[int(key)] = child
        node = child


def apply_update(snapshot: Snapshot, update: StateUpdate) -> Snapshot:
    """应用领域操作，返回新的完整状态；结构写入使用 JSON Patch，只复制路径上的容器。"""
    state = dict(snapshot._state)
    owned: set[int] = set()
    operations = update.operations
    start = 0
    while start < len(operations):
        operation, end = _coalesce_text_appends(state, operations, start)
        # 追加改的是末端的列表本身，其余操作改的是末端所在的容器。
        _own_path(state, operation.path, owned, include_last=operation.kind == "append")
        apply_operation(state, operation)
        start = end
    unavailable = snapshot.unavailable if update.unavailable is None else update.unavailable
    cold = snapshot.cold if update.cold is None else update.cold
    return Snapshot._adopt(state, update.version, unavailable, cold)


def _coalesce_text_appends(state: dict[str, object], operations: tuple[StateOperation, ...], start: int) -> tuple[StateOperation, int]:
    operation = operations[start]
    path = operation.path
    end = start + 1
    if end == len(operations) or not _plain_append(operation, path) or not _plain_text_at(state, path):
        return operation, end
    while end < len(operations) and _plain_append(operations[end], path):
        end += 1
    if end == start + 1:
        return operation, end
    suffix = "".join(cast(str, each._value) for each in operations[start:end])
    return StateOperation.append(path, suffix), end


def _plain_append(operation: StateOperation, path: StatePath) -> bool:
    return operation.kind == "append" and type(operation._value) is str and operation.path == path


def _plain_text_at(state: dict[str, object], path: StatePath) -> bool:
    # 探路不调用领域容器的自定义取值；无效路径也留给逐条应用报告原来的错。
    pointer = JsonPointer.from_parts(path)
    node: object = state
    try:
        for part in pointer.parts:
            if type(node) not in (dict, list):
                return False
            node = pointer.walk(node, part)
    except JsonPointerException:
        return False
    return type(node) is str


def apply_operation(state: dict[str, object], operation: StateOperation) -> None:
    """把一条领域操作就地应用到 ``state``；要么整条成立，要么在改动任何东西之前失败。

    ``self.state`` 的操作直接改实例上的字段，靠的就是这一条。``_prepare_parent`` 只在缺失
    或 ``None`` 的位置建父 mapping：第一次新建以后，下面每一层都是缺失、都建在新 dict 里，
    不会失败；最后一步写进新 dict 也不会失败（``replace`` 遇到缺失的键按 ``add`` 写）。所以
    失败只可能发生在第一次新建之前：降入不是容器的值、数组下标越界或无效、删除或追加的
    路径不存在。

    :raises KeyError: 路径不存在或数组位置无效。
    :raises TypeError: 路径中间不是容器，或追加的目标不是字符串或列表。
    """
    pointer = JsonPointer.from_parts(operation.path)
    try:
        native = _patch_operation(state, operation, pointer)
        JsonPatch([native]).apply(state, in_place=True)
    except (JsonPointerException, JsonPatchException) as error:
        raise KeyError(pointer.path) from error


def changed_points(before: Mapping[str, object], operations: Iterable[StateOperation]) -> frozenset[StatePath]:
    """这些操作应用到 ``before`` 上时能改到的子树的根，每个是从状态顶层起的路径。

    一条操作能改到的只是一棵子树。路径上有缺失或为 ``None`` 的前缀时，是第一个这样的
    前缀（``_prepare_parent`` 从那里新建）；父节点是数组时，是整个数组（插入与删除挪动
    后面的元素）；列表末尾的追加是新的那一项（:func:`appended_points`）；否则是路径本身。所有改动
    都落在这些子树里：判断有没有变、检查注解，都只看它们。
    """

    operations = tuple(operations)
    tails = appended_points(before, operations)
    return frozenset(tails.get(index) or _reach(before, operation.path) for index, operation in enumerate(operations))


def appended_points(before: Mapping[str, object], operations: tuple[StateOperation, ...]) -> dict[int, StatePath]:
    """追加到列表末尾的操作各自改到的位置：新的那一项，按操作在序列里的下标。

    末尾追加不挪动任何已有的元素，改到的子树只是新元素，下标是这张列表在 ``before`` 里的长度加上它前面已经追加的项数。
    同一串操作里别的操作碰到这张列表（插入、删除、整个换掉、改它里面的元素，或者换掉它的祖先）时，下标对不上 ``before``，
    这张列表上的追加不在这里，照“父节点是数组时整个数组”算。字符串的追加改的就是那段文字本身，也不在这里。
    """

    lists = {operation.path for operation in operations if operation.kind == "append" and isinstance(_resolve(before, operation.path), list)}
    others = [operation.path for operation in operations if not (operation.kind == "append" and operation.path in lists)]
    clear = {path for path in lists if not any(_overlaps(path, other) for other in others)}
    counts: dict[StatePath, int] = {}
    points: dict[int, StatePath] = {}
    for index, operation in enumerate(operations):
        if operation.kind == "append" and operation.path in clear:
            offset = counts.get(operation.path, 0)
            counts[operation.path] = offset + 1
            length = len(cast(list[object], _resolve(before, operation.path)))
            points[index] = (*operation.path, str(length + offset))
    return points


def _overlaps(path: StatePath, other: StatePath) -> bool:
    """两条路径一条是另一条的前缀（相同也算）：改其中一处会碰到另一处。"""

    shorter = min(len(path), len(other))
    return path[:shorter] == other[:shorter]


def same_where_applied(before: Mapping[str, object], after: Mapping[str, object], points: Iterable[StatePath]) -> bool:
    """``after`` 是 ``before`` 应用一串操作的结果、``points`` 是它们的 :func:`changed_points` 时，判断这串操作合起来有没有改变状态：逐个比较这些子树就够了。"""

    for point in points:
        old, new = _resolve(before, point), _resolve(after, point)
        if (old is _ABSENT) != (new is _ABSENT) or (old is not _ABSENT and not values_equal(old, new)):
            return False
    return True


def _reach(state: Mapping[str, object], path: StatePath) -> StatePath:
    for length in range(1, len(path)):
        node = _resolve(state, path[:length])
        if node is _ABSENT or node is None:
            return path[:length]
    if len(path) > 1 and isinstance(_resolve(state, path[:-1]), list):
        return path[:-1]
    return path


def _resolve(state: Mapping[str, object], path: StatePath) -> object:
    node: object = state
    for key in path:
        if isinstance(node, Mapping):
            node = cast(Mapping[str, object], node).get(key, _ABSENT)
        elif isinstance(node, list) and key.isdigit() and int(key) < len(node):
            node = cast(list[object], node)[int(key)]
        else:
            return _ABSENT
        if node is _ABSENT:
            return _ABSENT
    return node


def apply_frame(current: Snapshot | None, frame: ObservationFrame) -> Snapshot:
    """把观察流的一帧折进当前完整状态，返回这一帧之后的完整状态。

    Snapshot 整份替换基线；更新应用到同一对象、同一生已有的完整状态。它的 ``since`` 必须等于
    当前状态的版本，无论该状态来自本次观察的上一帧，还是来自断线前保留的快照
    （:ref:`追赶更新是一帧`）。接不上
    说明中间丢了一帧，照样应用会让状态悄悄与服务端分开，所以抛出。这是一条流的性质，不是
    一组操作的性质：事务内部的原生状态操作经 :func:`apply_update` 应用同一版本的更新，那里
    不检查。
    同一条观察里既要帧又要状态时，消费 ``observe_frames()`` 的帧并逐帧折叠，帧与状态出自
    同一次连接。JavaScript 的 ``applyFrame`` 是同一条规则（:doc:`/reference/javascript-state`）。

    :param current: 已有的完整状态，包括续接前保留的快照；没有可用快照时为 ``None``。
    :param frame: 观察流的下一帧。
    :returns: 这一帧之后的完整状态。
    :raises RuntimeError: 还没有基线就收到更新（应用更新需要完整的输入状态），或者更新的版本
        不接在上一份之后（中间丢了一帧）。
    """
    if isinstance(frame, Snapshot):
        return frame
    if current is None:
        raise RuntimeError("received a state update before the initial snapshot")
    if frame.since != current.version:
        raise RuntimeError(f"update from version {frame.since} to {frame.version} does not follow version {current.version}")
    return apply_update(current, frame)


def _patch_operation(state: dict[str, object], operation: StateOperation, pointer: JsonPointer) -> dict[str, object]:
    value = operation.value
    if operation.kind in {"set", "replace"}:
        _prepare_parent(state, operation.path)
        replace = operation.kind == "replace" and pointer.resolve(state, _ABSENT) is not _ABSENT
        return {"op": "replace" if replace else "add", "path": pointer.path, "value": value}
    if operation.kind == "remove":
        return {"op": "remove", "path": pointer.path}
    current = pointer.resolve(state)
    if isinstance(current, str) and isinstance(value, str):
        return {"op": "replace", "path": pointer.path, "value": current + value}
    if isinstance(current, list):
        return {"op": "add", "path": pointer.path + "/-", "value": value}
    raise TypeError(f"append requires a string or list at {pointer.path}")


def diff_snapshots(
    before: Snapshot,
    after: Snapshot,
    *,
    append_paths: set[StatePath] | frozenset[StatePath] = frozenset(),
) -> StateUpdate:
    """从两个完整状态推导更新：追加提示保存后缀形状；其余逐字段推导，操作落在值不同的最深处（mapping 的键、list 的下标），dict 与 list 以外的值在自己的位置整体替换。

    ``after.version`` 可等于或高于 ``before.version``，不要求相邻。结果的 ``since`` 是
    ``before.version``，因此可用 :func:`apply_frame` 接在 ``before`` 上。相同版本也可比较内容，
    例如用两份尚未标版本的本地快照推导变化；这不表示 Runtime 在同一版本里发布了更新。

    不可用表不同时整张交付，相同时为 ``None``；冷不冷同理。

    :raises ValueError: ``after`` 的版本早于 ``before``。
    """
    if after.version < before.version:
        raise ValueError(f"cannot diff version {before.version} to older version {after.version}")
    # 只读两份内部状态：差分不改它们，交出去的操作在构造时各自复制载荷。
    old, new = before._state, after._state
    operations: list[StateOperation] = []
    for name in sorted(set(old) | set(new)):
        path = (name,)
        if name not in new:
            operations.append(StateOperation.remove(path))
        elif name not in old:
            operations.append(StateOperation.replace(path, new[name]))
        else:
            operations.extend(field_changes(name, old[name], new[name], appends=APPEND_HERE if path in append_paths else None)[0])
    unavailable = None if before.unavailable == after.unavailable else after.unavailable
    cold = None if before.cold == after.cold else after.cold
    return StateUpdate(tuple(operations), version=after.version, unavailable=unavailable, cold=cold, since=before.version)


def field_changes(name: str, previous: object, current: object, *, appends: Appends | None) -> tuple[list[StateOperation], object]:
    """一个字段从 ``previous`` 到 ``current`` 的操作，以及与 ``previous`` 共享未改子树的新值。

    一趟比较同时完成三件事：判断相同（与 :func:`~hypermorph.state.values.values_equal`
    同一种“相同”，相同时没有操作、新值就是 ``previous`` 那个对象）、记下不同的最深处并产出
    操作、拼出新值。新值里没变的子树就是 ``previous`` 的，变了的部分是操作自己的载荷副本，
    不与 ``current`` 共享可变对象：``current`` 是领域实例上的值，之后还会被原地改。

    ``appends`` 是这个字段里声明了追加的位置：走到声明了追加的一处，文本或列表只在末尾增长时给 ``append`` 操作，
    其余照常推导；字段一级的声明就是根上的那一处。

    :param name: 字段名，操作路径从它开始。
    :param previous: 已提交的值，不会被改动。
    :param current: 这次事务之后的值。
    :param appends: 声明了追加的位置；字段里没有任何追加声明时为 ``None``。
    :returns: 操作，以及新值。
    """

    operations: list[StateOperation] = []
    try:
        merged = _walk(previous, current, [name], operations, appends)
    except RecursionError:
        # 有环或嵌套极深：与非 JSON 的值一样整字段比较、整字段替换。public_values._wire_shaped 有同样的
        # 退回。这里只遍历内建容器；叶子比较若在用户 __eq__ 里真的递归出错，下面的 values_equal 会再次
        # 遇到它并照样抛出，不会被吞掉。
        if values_equal(previous, current):
            return [], previous
        operation = StateOperation.replace((name,), current)
        return [operation], operation._value
    return operations, merged


def _appended(trail: list[str], previous: object, current: object, operations: list[StateOperation]) -> tuple[object] | None:
    """只在末尾增长时产出追加操作，交回新值（包成一元组，新值本身可能是 ``None`` 以外的任何东西）；否则 ``None``。"""

    if type(previous) is str and type(current) is str and current.startswith(previous):
        if len(current) == len(previous):
            return (previous,)
        # str 不可变：新值直接用实例上的这一个，与它共享无害，省掉再拼接一次。
        operations.append(StateOperation.append(tuple(trail), current[len(previous) :]))
        return (current,)
    if type(previous) is list and type(current) is list and len(current) >= len(previous) and values_equal(current[: len(previous)], previous):
        added = [StateOperation.append(tuple(trail), item) for item in current[len(previous) :]]
        operations.extend(added)
        return ((previous + [operation._value for operation in added]) if added else previous,)
    return None


def _walk(old: object, new: object, trail: list[str], operations: list[StateOperation], appends: Appends | None = None) -> object:
    """``old`` 与 ``new`` 相同时返回 ``old``；否则在 ``trail`` 下产出操作，返回拼好的新值。

    ``appends`` 是这一处往下声明了追加的位置：这一处声明了追加、值只在末尾增长时出追加操作。
    """

    if old is new:
        return old
    if appends is not None and appends.here and (appended := _appended(trail, old, new, operations)) is not None:
        return appended[0]
    kind = type(old)
    if kind is type(new):
        # 每个节点都经过这里：类型已由 kind 确定，不再为收窄类型多做一次 cast 调用。
        if kind is dict:
            return _walk_dict(old, new, trail, operations, appends)  # pyright: ignore[reportArgumentType]
        if kind is list:
            return _walk_list(old, new, trail, operations, appends)  # pyright: ignore[reportArgumentType]
        if kind in _WIRE_SCALARS:
            return old if old == new else _emit(operations, "replace", trail, new)
    return _whole(old, new, trail, operations)


def _walk_dict(old: dict[object, object], new: dict[object, object], trail: list[str], operations: list[StateOperation], appends: Appends | None) -> object:
    mark = len(operations)
    walked = _walk_entries(old, new, trail, operations, appends)
    if walked is not None:
        merged, kept = walked
        if kept == len(old):
            return old if merged is None else merged
        dropped = _drop_gone(old, new, trail, operations, merged)
        if dropped is not None:
            return dropped
    # 遇到非 str 的键：整体比较、整体替换，这一层已经产出的操作随之作废。
    del operations[mark:]
    return _whole(old, new, trail, operations)


def _drop_gone(old: dict[object, object], new: dict[object, object], trail: list[str], operations: list[StateOperation], merged: dict[object, object] | None) -> dict[object, object] | None:
    """去掉 ``new`` 里已经没有的键；其中有非 str 键时为 ``None``。"""

    gone = [key for key in old if key not in new]
    if any(type(key) is not str for key in gone):
        return None
    merged = old.copy() if merged is None else merged
    for key in gone:
        _emit(operations, "remove", [*trail, cast(str, key)])
        del merged[key]
    return merged


def _walk_entries(old: dict[object, object], new: dict[object, object], trail: list[str], operations: list[StateOperation], appends: Appends | None) -> tuple[dict[object, object] | None, int] | None:
    """走 ``new`` 里的每个键：返回改过的新 dict（没改为 ``None``）与其中原来就有的键数；遇到非 str 键为 ``None``。"""

    merged: dict[object, object] | None = None
    kept = 0
    for key, value in new.items():
        if type(key) is not str:
            return None
        previous = old.get(key, _ABSENT)
        kept += previous is not _ABSENT
        kind = type(previous)
        # 叶子最多：同类型的线上标量当场比掉，不为它递归、也不压路径。
        if kind is type(value) and kind in _WIRE_SCALARS and previous == value:
            continue
        result = _walk_child(previous, value, key, trail, operations, None if appends is None else appends.child(key))
        if result is not previous:
            merged = old.copy() if merged is None else merged
            merged[key] = result
    return merged, kept


def _walk_child(previous: object, value: object, key: str, trail: list[str], operations: list[StateOperation], appends: Appends | None) -> object:
    if previous is _ABSENT:
        return _emit(operations, "set", [*trail, key], value)
    trail.append(key)
    result = _walk(previous, value, trail, operations, appends)
    trail.pop()
    return result


def _walk_list(old: list[object], new: list[object], trail: list[str], operations: list[StateOperation], appends: Appends | None) -> object:
    if len(old) != len(new):
        return _splice(old, new, trail, operations)
    entries = None if appends is None else appends.entries
    merged: list[object] | None = None
    for index, (previous, value) in enumerate(zip(old, new, strict=True)):
        trail.append(str(index))
        result = _walk(previous, value, trail, operations, entries)
        trail.pop()
        if result is not previous:
            merged = old.copy() if merged is None else merged
            merged[index] = result
    return old if merged is None else merged


def _splice(old: list[object], new: list[object], trail: list[str], operations: list[StateOperation]) -> list[object]:
    """长度不同：去掉相同的前缀与后缀，中间一段先删后插。

    插入与删除挪动后面的元素（与 :func:`changed_points` 里“父节点是数组时整个数组”同一个认识），
    所以不再往中间的元素里走。
    """

    shorter = min(len(old), len(new))
    prefix = 0
    while prefix < shorter and _same(old[prefix], new[prefix]):
        prefix += 1
    suffix = 0
    while suffix < shorter - prefix and _same(old[-1 - suffix], new[-1 - suffix]):
        suffix += 1
    at = [*trail, str(prefix)]
    for _ in range(len(old) - prefix - suffix):
        _emit(operations, "remove", at)
    inserted = [_emit(operations, "set", [*trail, str(prefix + offset)], value) for offset, value in enumerate(new[prefix : len(new) - suffix])]
    return old[:prefix] + inserted + old[len(old) - suffix :]


def _same(left: object, right: object) -> bool:
    return left is right or values_equal(left, right)


def _whole(old: object, new: object, trail: list[str], operations: list[StateOperation]) -> object:
    return old if values_equal(old, new) else _emit(operations, "replace", trail, new)


def _emit(operations: list[StateOperation], kind: OperationKind, trail: list[str], value: object = None) -> object:
    operation = StateOperation(kind, tuple(trail), value)
    operations.append(operation)
    # 新值直接用操作自己的那份载荷：构造时已经深拷贝，不与实例共享。它同时被这次更新与新 Snapshot
    # 持有，两边都是 SDK 内部、都不改它、也都不交出去（出口各自复制），同属“内部对象永不外流”。
    return operation._value
