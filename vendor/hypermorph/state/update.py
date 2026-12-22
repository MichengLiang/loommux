"""字段操作和提交更新。它们描述从已知状态到提交状态的变化。"""

from __future__ import annotations

import copy
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Literal

from .paths import StatePath, normalize_path, path_text
from .snapshot import Snapshot
from .values import values_equal

type OperationKind = Literal["replace", "append", "set", "remove"]


@dataclass(frozen=True, slots=True, init=False, eq=False)
class StateOperation:
    """完整状态中的一个结构化变化。路径按 JSON Pointer 定位 mapping 键或数组位置。

    操作会同时交给命令调用方与多个观察者，因此载荷也必须像 Snapshot 一样
    隔离。构造和读取各自复制，任何一方编辑列表或字典都不改变已发布的更新。

    :ivar kind: ``replace``、``append``、``set`` 或 ``remove``。
    :ivar path: 路径段；空字符串是 mapping 键，数组位置使用数字字符串。
    :ivar value: 除 ``remove`` 外要写入或追加的值。
    """

    kind: OperationKind
    path: StatePath
    # 推导更新时，新 Snapshot 直接收下这份载荷（见 patch.field_changes）。这里与 Snapshot 都不改它、
    # 也不交出去（value 与 Snapshot 的出口各自复制），所以两边共享无害；谁加不复制的读取，隔离就破了。
    _value: object = field(repr=False)

    def __init__(self, kind: OperationKind, path: StatePath, value: object = None) -> None:
        """固定操作与独立载荷，拒绝无效操作或携带值的删除操作。"""

        if kind not in {"replace", "append", "set", "remove"}:
            raise ValueError(f"unsupported state operation: {kind}")
        if kind == "remove" and value is not None:
            raise ValueError("remove operations do not carry a value")
        object.__setattr__(self, "kind", kind)
        object.__setattr__(self, "path", normalize_path(path))
        object.__setattr__(self, "_value", copy.deepcopy(value))

    @property
    def value(self) -> object:
        """返回独立载荷副本，不暴露已发布更新持有的可变容器。"""

        return copy.deepcopy(self._value)

    def __repr__(self) -> str:
        """交互检查显示操作、路径和完整载荷。"""

        return f"StateOperation(kind={self.kind!r}, path={self.path!r}, value={self.value!r})"

    def __eq__(self, other: object) -> bool:
        """比较操作载荷时沿用 Snapshot 的 Python 值相等规则。"""

        if not isinstance(other, StateOperation):
            return NotImplemented
        return self.kind == other.kind and self.path == other.path and values_equal(self._value, other._value)

    @classmethod
    def replace(cls, path: str | Sequence[str], value: object) -> StateOperation:
        """写入状态路径；缺失或为 None 的中间位置创建字典，数组位置按 JSON Pointer 定位。

        :param path: 字段名；嵌套路径写成点分的字符串或元组，键里有点号时用元组。
        :param value: 替换后的值。
        :returns: 对应的结构化操作。
        :raises ValueError: 路径为空或包含非字符串段时抛出。
        """

        return cls("replace", normalize_path(path), value)

    @classmethod
    def append(cls, path: str | Sequence[str], value: object) -> StateOperation:
        """向字符串追加片段，或向列表追加一个元素。

        :param path: 字段名；嵌套路径写成点分的字符串或元组，键里有点号时用元组。
        :param value: 字符串片段或列表元素。
        :returns: 对应的结构化操作。
        :raises ValueError: 路径为空或包含非字符串段时抛出。
        """

        return cls("append", normalize_path(path), value)

    @classmethod
    def set(cls, path: str | Sequence[str], value: object) -> StateOperation:
        """设置 mapping 条目，应用时创建缺失或为 None 的中间字典。

        :param path: 字段名；嵌套路径写成点分的字符串或元组，键里有点号时用元组。
        :param value: 写入条目的值。
        :returns: 对应的结构化操作。
        :raises ValueError: 路径为空或包含非字符串段时抛出。
        """

        return cls("set", normalize_path(path), value)

    @classmethod
    def remove(cls, path: str | Sequence[str]) -> StateOperation:
        """删除状态路径定位的字段、mapping 条目或数组位置。

        :param path: 字段名；嵌套路径写成点分的字符串或元组，键里有点号时用元组。
        :returns: 对应的结构化操作。
        :raises ValueError: 路径为空或包含非字符串段时抛出。
        """

        return cls("remove", normalize_path(path))

    def to_dict(self) -> dict[str, object]:
        """返回与传输方式无关的操作字典。

        :returns: 包含操作类型、编码路径及必要值的字典。
        """

        result: dict[str, object] = {
            "operation": self.kind,
            "path": path_text(self.path),
        }
        if self.kind != "remove":
            result["value"] = self.value
        return result


@dataclass(frozen=True, slots=True)
class StateUpdate:
    """从一个完整视图到下一个视图的紧凑转换。

    ``since`` 标识这份更新接在哪一版上，``version`` 标识应用以后得到的视图。一次提交的更新
    ``since`` 是 ``version - 1``；什么都没改的命令交回的空更新 ``since`` 等于 ``version``；
    跟不上的追赶读者收到的追赶更新从它手里的版本接到此刻，中间跨过几次提交
    （:ref:`追赶更新是一帧`）。消费者按顺序应用更新；没有可续接的本地视图时，从新的
    :class:`Snapshot` 建立基线。

    公开面由状态、不可用表与冷不冷组成，任一变化都形成新版本，因此一次更新可能
    只改变不可用表或冷不冷而没有状态操作。不可用表很小，变化时整张交付；没有变化时
    为 ``None``，消费者沿用当前视图的表。冷不冷同样只在变化时给出。

    :ivar operations: 按应用顺序排列的状态操作。
    :ivar version: 应用更新后得到的版本。
    :ivar unavailable: 新版本的完整不可用表；``None`` 表示与上一版本相同。
    :ivar cold: 新版本冷不冷；``None`` 表示与上一版本相同。
    :ivar since: 这份更新应用在哪一版上；构造时不给就是 ``version - 1``（版本 0 上是 0）。
    """

    operations: tuple[StateOperation, ...]
    version: int
    unavailable: Mapping[str, str] | None = None
    cold: bool | None = None
    # -1 表示没有给出：构造以后总是一个 0 到 version 之间的版本。
    since: int = -1
    # 这份更新编好的线上字节，由 hypermorph.protocol.frames.frame_bytes 第一次编码时填上：近期增量量它的大小时编过一次，
    # 每条观察流发送时就用这份（:ref:`近期增量住在对象上`）。不参与比较，也不是构造参数。
    _wire: bytes | None = field(default=None, init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        """固定操作序列与不可用表，补上缺省的起点，并拒绝负版本与接在自己之后的起点。"""

        if self.version < 0:
            raise ValueError("state-update versions cannot be negative")
        if self.since == -1:
            object.__setattr__(self, "since", max(self.version - 1, 0))
        if not 0 <= self.since <= self.version:
            raise ValueError(f"state update since {self.since} must lie between 0 and its version {self.version}")
        object.__setattr__(self, "operations", tuple(self.operations))
        if self.unavailable is not None:
            object.__setattr__(self, "unavailable", MappingProxyType(dict(self.unavailable)))

    @property
    def changed(self) -> bool:
        """指示此次转换是否改变公开面：状态、不可用表或冷不冷。"""

        return bool(self.operations) or self.unavailable is not None or self.cold is not None

    def to_dict(self) -> dict[str, object]:
        """返回稳定且与传输方式无关的表示。

        :returns: 包含版本和操作列表的字典；不可用表变化时另含 ``unavailable``，冷不冷变化时另含 ``cold``。
        """

        result: dict[str, object] = {
            "since": self.since,
            "version": self.version,
            "operations": [operation.to_dict() for operation in self.operations],
        }
        if self.unavailable is not None:
            result["unavailable"] = dict(self.unavailable)
        if self.cold is not None:
            result["cold"] = self.cold
        return result


type ObservationFrame = Snapshot | StateUpdate
