"""Hypermorph 观察帧映射到 FastAPI 的事件值。

帧事件的载荷是这一帧编好的 JSON，以 ``raw_data`` 交给 SSE 路由原样写进 ``data:``：交 ``data`` 时 FastAPI
先 ``jsonable_encoder`` 再 ``json.dumps``，整份基线要多走两遍。没有状态的结束与登记事件仍交 ``data``。

同一帧交给每条观察流：帧的字节只编一次、记在帧上（:func:`~hypermorph.protocol.frames.frame_bytes`），每条流
只在外面拼上自己的事件头（对象身份与一生），与 Kubernetes 的 KEP-1152 *Less object serializations* 同形。
"""

from __future__ import annotations

from collections.abc import AsyncGenerator, AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass

from fastapi.sse import ServerSentEvent

from hypermorph.objects.descriptors import ObjectDescriptor
from hypermorph.objects.public_values import wire_json
from hypermorph.protocol.codec import descriptor_to_dict, life_payload
from hypermorph.protocol.frames import frame_bytes
from hypermorph.runtime import DirectoryItem, ObjectItem, WatchEnd, WatchItem
from hypermorph.state import ObservationFrame, Snapshot


def _frame_event(frame: ObservationFrame) -> tuple[str, bytes]:
    return ("snapshot" if isinstance(frame, Snapshot) else "update"), frame_bytes(frame)


def event_value(frame: ObservationFrame) -> ServerSentEvent:
    """构造帧事件，载荷已编成 JSON；FastAPI 只写 SSE 字段。"""
    event, encoded = _frame_event(frame)
    return ServerSentEvent(event=event, raw_data=encoded.decode())


def object_event_value(item: ObjectItem) -> ServerSentEvent:
    """多对象流的帧事件名与单对象流相同，载荷多一层对象身份与一生；结束标记的事件名是 :class:`~hypermorph.runtime.WatchEnd` 的值，载荷只有身份与一生。"""
    head = {"object_id": item.object_id, "life": life_payload(item.life)}
    if isinstance(item.content, WatchEnd):
        return ServerSentEvent(event=item.content.value, data=head)
    event, encoded = _frame_event(item.content)
    # 头编成紧凑的 {"object_id":…,"life":{…}}，去掉末尾的 } 接上帧：与把帧放进同一个 dict 一起编出的字节相同。
    return ServerSentEvent(event=event, raw_data=(wire_json(head)[:-1] + b',"frame":' + encoded + b"}").decode())


def directory_event_value(directory: tuple[ObjectDescriptor, ...]) -> ServerSentEvent:
    """目录流的一项：此刻开着的对象的描述列表，与 ``GET /objects`` 的回答同形。"""
    return ServerSentEvent(event="directory", raw_data=wire_json([descriptor_to_dict(item) for item in directory]).decode())


def watch_event_value(item: WatchItem) -> ServerSentEvent:
    """多对象观察流的一项：对象的帧或结束，或者纳入了目录时的最新目录（与目录流同一种 ``directory`` 事件）。"""
    if isinstance(item, DirectoryItem):
        return directory_event_value(item.objects)
    return object_event_value(item)


@dataclass
class Observation[T]:
    initial: T
    frames: AsyncIterator[T]


@asynccontextmanager
async def open_observation[T](frames: AsyncGenerator[T]) -> AsyncIterator[Observation[T]]:
    """为 HTTP 响应建立基线，并持有发送期间的观察。

    Runtime 的异步生成器在第一次读取时才执行注册。先取得首个 Snapshot，
    再将 ``Observation`` 交给请求依赖，可以在返回流式响应之前确定对象和
    观察已经建立。响应开始发送时已有基线，后续帧沿同一个原始流读取。

    ``yield`` 覆盖请求依赖的使用期间，依赖在响应结束时退出该上下文。正常
    耗尽、客户端断线、发送失败以及首个 body 之前的退出，都在这里关闭原始
    观察。关闭放在共同退出路径中，成功发送也需要释放观察者登记。

    取得基线或使用响应的失败先保存在 ``primary``，随后尝试关闭原始流。
    两个阶段同时失败时，异常组保留两份实际原因；清理成功时继续交付原错，
    因此流清理不会覆盖发送或建立观察时的失败。
    """
    primary: BaseException | None = None
    try:
        first = await anext(frames)
        yield Observation(first, frames)
    except BaseException as error:
        primary = error
    try:
        await frames.aclose()
    except BaseException as cleanup:
        if primary is not None and cleanup is not primary:
            raise BaseExceptionGroup("HTTP observation and cleanup failures", [primary, cleanup]) from None
        raise
    if primary is not None:
        raise primary
