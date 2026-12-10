"""一个对象的近期增量（尾巴）：追赶读者落后时，从它们切出一份接到此刻的追赶更新。

推导见 :ref:`跟不上的读者：近期增量与基线`。尾巴是这个对象这一生的一份事实，所有追赶读者共用；
读者自己只记它手里的版本。它住在对象记录上，由第一位追赶读者加入时建立，随这一生结束。

# 预算与量法

预算取最近一次量到的基线字节（只算帧的 JSON）。尾巴超过预算就从头上丢，最后一条总留着——小对象上一份
更新常常比整份基线还大，丢了它，只落后一次的读者也接不上。
预算在两处量：建立尾巴时（这一刻追赶读者正要拿基线）与把基线交给追赶读者时；以及上次量过以后，
尾巴又收进一份预算那么多的增量时，在提交处重量此刻的状态。只在交基线时量不够：读者在小状态上加入、
一路跟得上，状态长大以后它一打盹，旧的预算就容不下几条增量。摊还地重量，编码的总量不超过增量本身的
两倍左右。

非空续接或追赶更新只合并当场仍留在尾巴里的提交，操作照搬，不重复编码每次提交的帧头和元数据，所以
交出时不超过尾巴保留的字节，也就不超过最近量到的基线大小加上最后一条的例外。基线字节只增长时，
最近量的预算不超过实际基线；缩小后、重新计量前仍用旧预算。发送时不为比价额外编码基线。
同一次登记内，游标前进使各份追赶帧覆盖的提交不重叠，合计字节不超过期间逐条交付的增量。重连是新的
登记，起点由客户端给，仍守逐帧界。手里正是当前版本时，空的续接确认只含帧头（无操作），不计增量成本。

# 不是失败点

:meth:`Tail.append` 在提交以后、对象锁之内调用，提交以后不能再失败（:ref:`live::对象之间的消息`）。
编码失败不会退回给命令调用方，但会影响读者收到的帧：

* 更新编不出来时清空尾巴。槽空的读者照常取到原更新；交付那条流在编码该帧时遇到同样的失败。
* 读者落后、需要跨过这条编不出来的更新时，近期增量接不上，改拿取帧时的基线。
* 量基线时编码失败，预算归零，有更新也只留最后一条。因此读者落后多次提交时拿基线；若要发送的基线也编不出来，
  失败仍在交付那条流上出现。

# 量过的就是要发的

量大小用的是这一帧编好的字节（:func:`hypermorph.protocol.codec.frame_bytes`），编好的字节记在帧上：每次提交
在这里编一次，观察流发送时直接用它，同一帧不为每条流各编一遍。尾巴里每条因此除了更新对象（小更新上约
五百多字节的 Python 对象）还多一份线上字节（约一百来字节）；预算只按线上字节数，这份内存常数不进预算。
"""

from __future__ import annotations

from collections import deque
from itertools import islice

from hypermorph.state import Snapshot, StateUpdate


def _update_bytes(update: StateUpdate) -> int:
    # protocol 依赖 runtime（公开错误的定义），在函数里导入免得成环。
    from hypermorph.protocol.codec import frame_bytes

    return len(frame_bytes(update))


def _snapshot_bytes(snapshot: Snapshot) -> int:
    from hypermorph.protocol.codec import frame_bytes

    return len(frame_bytes(snapshot))


class Tail:
    """一个对象这一生的近期增量：按版本连续的提交，每条记着它的线上字节。"""

    def __init__(self, current: Snapshot) -> None:
        self._entries: deque[tuple[StateUpdate, int]] = deque()
        self._total = 0
        self._budget = 0
        self._unmeasured = 0
        self._measured: int | None = None
        self.current = current
        self.measure(current)

    def append(self, update: StateUpdate, current: Snapshot) -> None:
        """收下一次提交；编码或计量失败不退回给命令调用方（见模块说明）。"""

        self.current = current
        try:
            cost = _update_bytes(update)
        except Exception:
            # 提交已经成立：编不出来的一份不进尾巴，它之前的也接不上它，一起丢掉。
            self._entries.clear()
            self._total = 0
            return
        self._entries.append((update, cost))
        self._total += cost
        self._unmeasured += cost
        if self._unmeasured >= self._budget:
            self.measure(current)
        else:
            self._trim()

    def measure(self, snapshot: Snapshot) -> None:
        """按这份基线重定预算；同一版已经量过就不再量。编不出来时预算为零，尾巴只留最后一条。"""

        if snapshot.version == self._measured:
            return
        self._measured = snapshot.version
        try:
            self._budget = _snapshot_bytes(snapshot)
        except Exception:
            self._budget = 0
        self._unmeasured = 0
        self._trim()

    def _trim(self) -> None:
        while len(self._entries) > 1 and self._total > self._budget:
            self._total -= self._entries.popleft()[1]

    def can_follow(self, version: int) -> bool:
        """只检查起点，不合成更新；登记后到取帧前尾巴仍可能被裁。"""

        head = self.current.version
        if version == head:
            return True
        return bool(self._entries and self._entries[0][0].version - 1 <= version < head == self._entries[-1][0].version)

    def since(self, version: int) -> StateUpdate | None:
        """从 ``version`` 接到此刻的一份更新；尾巴接不上时为 ``None``。

        只落后一次提交时交回那一次的更新本身。跨过几次提交时操作首尾相接，不可用表与冷不冷取其间
        最后给出的那个；起点与终点都按版本直接定位，不扫尾巴。
        """

        if not self.can_follow(version):
            return None
        head = self.current.version
        if version == head:
            return StateUpdate((), version=head, since=head)
        # deque 只在两端是常数时间：从右往左取 k 条再翻过来，代价跟着落后的条数走，不跟着尾巴的长度走。
        wanted = [update for update, _ in islice(reversed(self._entries), head - version)][::-1]
        if len(wanted) == 1:
            return wanted[0]
        unavailable = next((update.unavailable for update in reversed(wanted) if update.unavailable is not None), None)
        cold = next((update.cold for update in reversed(wanted) if update.cold is not None), None)
        operations = tuple(operation for update in wanted for operation in update.operations)
        return StateUpdate(operations, version=head, unavailable=unavailable, cold=cold, since=version)
