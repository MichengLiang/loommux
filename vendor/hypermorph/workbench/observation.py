"""ObservationSession 的跨线程投影；资源语义由原会话执行。

首帧、单消费者、取消清理和客户端关闭只在原 ObservationSession 中实现。
代理转交完整操作，包括 __aexit__ 的正文异常，使清理错误仍与正文错误共同
交付。转换函数在调用方运行，保持渲染等应用逻辑的运行位置。
"""

from __future__ import annotations

from collections.abc import Callable

import anyio

from hypermorph.clients.observation import ObservationSession
from hypermorph.state import ObservationFrame

from .bridge import Bridge


class WorkbenchObservationSession[T, R = ObservationFrame](ObservationSession[T, R]):
    """宿主会话的公开视面，与普通 Python 客户端使用同一观察合同。"""

    def __init__(
        self,
        bridge: Bridge,
        source: ObservationSession[R, R],
        convert: Callable[[R], T],
    ) -> None:
        self._bridge = bridge
        self._source = source
        self._project = convert

    async def __aenter__(self) -> WorkbenchObservationSession[T, R]:
        try:
            await self._bridge.call(self._source.__aenter__)
        except anyio.get_cancelled_exc_class() as error:
            await self._close_after_error(error)
            raise
        return self

    def __aiter__(self) -> WorkbenchObservationSession[T, R]:
        return self

    async def __anext__(self) -> T:
        if self._bridge.closed:
            raise StopAsyncIteration
        try:
            frame = await self._bridge.call(self._source.__anext__)
        except anyio.get_cancelled_exc_class() as error:
            # portal Future 取消只表示等待已终止；宿主读取的 finally 仍可能
            # 正在执行。显式领取共享关闭结果，使取消返回时资源已经释放。
            await self._close_after_error(error)
            raise
        try:
            return self._project(frame)
        except BaseException as error:
            # 原会话负责自己的读取错误；调用方转换产生的失败由投影接回
            # 同一清理路径。未进入和重复进入等使用错误保留原会话的行为。
            await self._close_after_error(error)
            raise

    async def aclose(self) -> None:
        if not self._bridge.closed:
            await self._bridge.call(self._source.aclose)

    async def __aexit__(self, exc_type: object, exc: object, traceback: object) -> None:
        if not self._bridge.closed:
            # 单元格正文的取消不能在桥接的前置检查处跳过宿主会话退出。
            with anyio.CancelScope(shield=True):
                await self._bridge.call_with(self._source.__aexit__, exc_type, exc, traceback)
