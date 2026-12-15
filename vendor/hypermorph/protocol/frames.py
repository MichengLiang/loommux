"""一帧编成线上字节：提交以后量它的大小、交给每条观察流，用的都是这一份。

只要 ``state`` 与公开值的编码。描述、命令结果与收下一侧的校验在 :mod:`hypermorph.protocol.codec`，那里导入线上信封的模型；
Runtime 的近期增量每次提交都要编一帧，却从不校验线上来的东西，分开以后它不为那些模型付导入。

编码期间只借用帧的内部值，不交出中间载荷；字节由 :func:`~hypermorph.objects.public_values.wire_json` 一遍编出。
"""

from __future__ import annotations

from hypermorph.objects.public_values import wire_json
from hypermorph.state import ObservationFrame, Snapshot, StateUpdate
from hypermorph.state.paths import path_text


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
