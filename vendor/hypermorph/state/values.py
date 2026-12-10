"""状态层唯一的“相同”：推导更新、判断追加前缀、比较快照与净差异都用它。

本地 Snapshot 可以保存 JSON 以外的 Python 值，所以比较按 Python 的值语义逐层进行，
不依赖 JSON 编码。只有一处收紧：线上标量的类型也属于状态事实。Python 里
``True == 1``、``1 == 1.0``，线上 JSON 却写成 ``true``、``1`` 与 ``1.0``，观察者读到的
值随之不同；把它们判为相同，提交里的类型变化就不会形成更新。这几处只要有一处
用了另一种“相同”，推导出的更新应用到旧状态上，就与提交的 Snapshot 对不上。

状态绝大多数由 JSON 形状的值组成。比较先走一条只认精确的 ``dict``、``list`` 与
线上标量类型的快路径，省掉通用路径在每个节点上的抽象基类与 dataclass 判断；
其余的值（子类、tuple、dataclass、类型不同的两边）交给通用路径，两条路结论相同。
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import fields, is_dataclass

_WIRE_SCALARS = frozenset({str, int, float, bool, type(None)})


def values_equal(left: object, right: object) -> bool:
    """递归比较状态值，并归约数组式相等结果。

    本地 Snapshot 可以保存 JSON 以外的 Python 值；这类值的 ``==`` 可能返回
    逐元素结果，而不是 bool。逐项比较容器、逐字段比较 dataclass，再归约
    ``all()``，使无变化的本地对象不因比较形状而产生新提交。
    配对记忆终止循环对象图，序列仍按 Python 类型区分，例如 list 与 tuple 不相等。
    两边都是数时先比类别（bool、int、float）再比值：``True`` 与 ``1``、``1`` 与
    ``1.0`` 不相等；``IntEnum`` 的成员属于 int，与等值的 int 相等。
    同一个对象一定相同，即使它自比不为真（NaN、逐元素比较的值）：两边共享同一份
    事实，任何原地改动都一起变，观察者两边读到的也相同（NaN 线上写成 ``null``）；
    判为不同只会让每次提交多出一条没有内容的更新。
    """

    return _fast_equal(left, right, set())


def _fast_equal(left: object, right: object, seen: set[tuple[int, int]]) -> bool:
    if left is right:
        return True
    kind = type(left)
    if kind is type(right):
        # 每个节点都经过这里：类型已由 kind 确定，不再为收窄类型多做一次 isinstance。
        if kind is dict:
            return _dicts_equal(left, right, seen)  # pyright: ignore[reportArgumentType]
        if kind is list:
            return _lists_equal(left, right, seen)  # pyright: ignore[reportArgumentType]
        if kind in _WIRE_SCALARS:
            return left == right
    return _values_equal(left, right, seen)


def _dicts_equal(left: dict[object, object], right: dict[object, object], seen: set[tuple[int, int]]) -> bool:
    if left.keys() != right.keys():
        return False
    if _remember_pair(left, right, seen):
        return True
    for key, value in left.items():
        if not _fast_equal(value, right[key], seen):
            return False
    return True


def _lists_equal(left: list[object], right: list[object], seen: set[tuple[int, int]]) -> bool:
    if len(left) != len(right):
        return False
    if _remember_pair(left, right, seen):
        return True
    for first, second in zip(left, right, strict=True):
        if not _fast_equal(first, second, seen):
            return False
    return True


def _values_equal(left: object, right: object, seen: set[tuple[int, int]]) -> bool:
    if left is right:
        return True
    if isinstance(left, Mapping) and isinstance(right, Mapping):
        if left.keys() != right.keys():
            return False
        return _remember_pair(left, right, seen) or all(_values_equal(left[key], right[key], seen) for key in left)
    if _sequence_pair(left, right):
        assert isinstance(left, Sequence) and isinstance(right, Sequence)
        if len(left) != len(right):
            return False
        return _remember_pair(left, right, seen) or all(_values_equal(first, second, seen) for first, second in zip(left, right, strict=True))
    if _record_pair(left, right):
        assert is_dataclass(left) and not isinstance(left, type)
        return _remember_pair(left, right, seen) or all(_values_equal(getattr(left, field.name), getattr(right, field.name), seen) for field in fields(left) if field.compare)
    return _leaf_equal(left, right)


def _leaf_equal(left: object, right: object) -> bool:
    """比较容器以外的值：数先比类别，再按 ``==`` 比较并归约逐元素结果。"""

    left_kind, right_kind = _number_kind(left), _number_kind(right)
    if left_kind is not None and right_kind is not None and left_kind is not right_kind:
        return False
    try:
        comparison = left == right
    except (TypeError, ValueError):
        return False
    return _comparison_truth(comparison)


def _number_kind(value: object) -> type | None:
    # bool 是 int 的子类，所以先认 bool。
    for kind in (bool, int, float):
        if isinstance(value, kind):
            return kind
    return None


def _remember_pair(left: object, right: object, seen: set[tuple[int, int]]) -> bool:
    pair = (id(left), id(right))
    if pair in seen:
        return True
    seen.add(pair)
    return False


def _sequence_pair(left: object, right: object) -> bool:
    return type(left) is type(right) and isinstance(left, Sequence) and isinstance(right, Sequence) and not isinstance(left, (str, bytes, bytearray))


def _record_pair(left: object, right: object) -> bool:
    return is_dataclass(left) and not isinstance(left, type) and is_dataclass(right) and not isinstance(right, type) and type(left) is type(right)


def _comparison_truth(value: object) -> bool:
    """逐层归约元素比较；只有每个元素都相等时，完整状态才相等。"""

    if isinstance(value, bool):
        return value
    reduce_all = getattr(value, "all", None)
    if callable(reduce_all):
        reduced = reduce_all()
        if reduced is not value:
            return _comparison_truth(reduced)
    try:
        return bool(value)
    except (TypeError, ValueError):
        return False
