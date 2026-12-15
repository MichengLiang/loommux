"""对象公开面的版本值：完整状态、此刻不能执行的命令与此刻冷不冷。构造和读取建立副本边界。

对象交给外面的不只是字段：界面要把按钮变灰、模型要在调用前知道结果，都需要
“哪些命令此刻不能执行、为什么”。这张不可用表由守卫从同一份状态算出，必须与
状态属于同一个版本，提示才不会落后于状态，所以它与状态放在同一个值里（见
:ref:`守卫：一条规则，三处使用`）。

“此刻冷不冷”同理：领域的 ``@cold`` 判断从同一份状态求出，存储在事务外据此决定把对象请出内存
（见 :ref:`常驻与冷`），所以它也与状态属于同一个版本。

内部对象永不外流。Snapshot 内部的 dict 归它自己所有，并且与上一个版本共享没有改过的子树：
按路径应用一次更新时，只有路径上的容器是新的，其余与输入共享。所以公开读取（``to_dict``、
``__getitem__``、``state`` 的取值、:func:`~hypermorph.protocol.codec.snapshot_payload`）都交出副本。
:func:`~hypermorph.protocol.frames.frame_bytes` 只在编码期间借用内部状态，交给调用方的是不可变字节。
SDK 内部也从不原地改任何 Snapshot 的内部状态。
观察端解码后装着领域值，同样靠这一条保持隔离。加一个不复制的读取，或者原地改一处，被共享的
那些版本会一起变。
"""

from __future__ import annotations

import copy
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Final, Self, cast

from .values import values_equal

_ALL_AVAILABLE: Final[Mapping[str, str]] = MappingProxyType({})


def _copy_mapping(value: Mapping[str, object]) -> dict[str, object]:
    """深拷贝状态 mapping，使调用方得到独立的数据。"""

    return copy.deepcopy(dict(value))


class _DetachedView(Mapping[str, object]):
    """``Snapshot.state`` 的只读视图：取一个键时才复制那个值，同一个视图里记住副本。

    调用方改了取到的值，同一个视图里看得到，快照和新的视图看不到，与“包着一份分离副本”相同；
    只是没有读到的字段不必复制。
    """

    __slots__ = ("_copies", "_source")

    def __init__(self, source: dict[str, object]) -> None:
        self._source = source
        self._copies: dict[str, object] = {}

    def __getitem__(self, key: str) -> object:
        if key not in self._copies:
            self._copies[key] = copy.deepcopy(self._source[key])
        return self._copies[key]

    def __iter__(self) -> Iterator[str]:
        return iter(self._source)

    def __len__(self) -> int:
        return len(self._source)

    def __contains__(self, key: object) -> bool:
        return key in self._source

    def __repr__(self) -> str:
        return f"{type(self).__name__}({dict(self)!r})"


@dataclass(frozen=True, slots=True, init=False, eq=False)
class Snapshot[State: Mapping[str, object] = dict[str, object]](Mapping[str, object]):
    """包含一个完整当前状态与其不可用表的不可变边界值；它本身就是那份状态的只读 mapping。

    读快照的人要的是状态，所以快照像状态一样读（:ref:`读一份快照`）：键是字段名，``s["tick"]``、``"chat" in s``、
    迭代、``len``、``items()`` 与 ``dict(s)`` 都按状态的键回答，取到的值是独立的副本。版本、不可用表与冷不冷是快照
    自己的属性，不在键里。

    构造时深拷贝输入；``state`` 返回同一份状态的顶层只读视图，``to_dict`` 返回新的可变副本。
    ``state`` 内的嵌套容器属于分离副本，调用方可以修改它们而不改写已保存的快照。
    类型参数 ``State`` 保存具体句柄的状态形状：``state`` 与 ``to_dict()`` 的静态类型就是它。``s[键]`` 的类型是
    ``object``：一个泛型的 mapping 说不出 TypedDict 每个键各自的类型，要带类型的读法走 ``state``。

    :ivar version: 形成该完整视图的提交版本。
    :ivar unavailable: 此刻不能执行的命令到原因的只读表；没有列出的命令可以
        执行，空表表示全部可用。
    :ivar cold: 领域的 ``@cold`` 判断此刻为真；类没有声明时总是 ``False``。
    """

    _state: dict[str, object]
    version: int
    unavailable: Mapping[str, str]
    cold: bool
    # 这份 Snapshot 编好的线上字节，由 hypermorph.protocol.frames.frame_bytes 第一次编码时填上：同一份基线交给几条
    # 观察流、或先被近期增量量过大小，都只编一次（:ref:`近期增量住在对象上`）。值不可变，缓存随这个对象活。
    _wire: bytes | None

    def __init__(
        self,
        state: Mapping[str, object],
        version: int = 0,
        *,
        unavailable: Mapping[str, str] = _ALL_AVAILABLE,
        cold: bool = False,
    ) -> None:
        """构造独立的完整状态快照。

        :param state: 以字符串字段名索引的当前状态。
        :param version: 非负提交版本；初始状态使用 ``0``。
        :param unavailable: 同一版本中不能执行的命令与原因。
        :param cold: 同一版本中领域的 ``@cold`` 判断。
        :raises ValueError: 版本为负数时抛出。
        """

        if version < 0:
            raise ValueError("snapshot versions cannot be negative")
        object.__setattr__(self, "_state", _copy_mapping(state))
        object.__setattr__(self, "version", version)
        object.__setattr__(self, "unavailable", MappingProxyType(dict(unavailable)))
        object.__setattr__(self, "cold", cold)
        object.__setattr__(self, "_wire", None)

    @classmethod
    def _adopt(cls, state: dict[str, object], version: int, unavailable: Mapping[str, str], cold: bool = False) -> Self:
        """收下 ``state`` 本身作为内部状态，不复制。

        调用方保证此后没有别人改它；它可以与别的 Snapshot 共享子树（见模块说明）。
        """

        snapshot = object.__new__(cls)
        object.__setattr__(snapshot, "_state", state)
        object.__setattr__(snapshot, "version", version)
        object.__setattr__(snapshot, "unavailable", MappingProxyType(dict(unavailable)))
        object.__setattr__(snapshot, "cold", cold)
        object.__setattr__(snapshot, "_wire", None)
        return snapshot

    @property
    def state(self) -> State:
        """返回分离副本上的顶层只读 mapping；嵌套容器修改不影响快照。

        静态类型是状态的形状 ``State``，运行时是只读视图：TypedDict 没有整份只读的写法，往视图里写键会报错。
        """

        return cast(State, _DetachedView(self._state))

    def to_dict(self) -> State:
        """交回一份独立、可改的副本：客户端加工它、状态操作在它上面应用，都不碰这一份 Snapshot。"""

        return cast(State, _copy_mapping(self._state))

    def __getitem__(self, key: str) -> object:
        """取状态里一个字段的独立副本。"""

        return copy.deepcopy(self._state[key])

    def __iter__(self) -> Iterator[str]:
        """按状态的字段名迭代：快照是状态的 mapping，没有 ``__iter__`` 时 Python 会退回序列协议，拿 0、1 去取键。"""

        return iter(self._state)

    def __len__(self) -> int:
        return len(self._state)

    def __contains__(self, key: object) -> bool:
        return key in self._state

    def __repr__(self) -> str:
        """返回包含版本和完整状态的调试表示；冷了时另写 ``cold=True``。"""

        cold = ", cold=True" if self.cold else ""
        return f"Snapshot(version={self.version}, state={self.to_dict()!r}, unavailable={dict(self.unavailable)!r}{cold})"

    def __eq__(self, other: object) -> bool:
        """比较版本、完整本地状态、不可用表与冷不冷；数组式值需要逐元素归约相等结果。"""

        if not isinstance(other, Snapshot):
            return NotImplemented
        return self.version == other.version and self.unavailable == other.unavailable and self.cold == other.cold and values_equal(self._state, other._state)
