"""有上下文边界的 Python 观察会话。

会话在进入时建立首帧基线，退出时取消正在等待的读取并关闭原始流。客户端
持有已进入的会话，关闭客户端时主动收束这些观察。每个会话按需读取一帧。
观察的可以是一个对象（帧），也可以是目录（每一项都是完整的一份）：资源合同相同，
只是第一项必须是基线，不能是一份更新。
"""

from __future__ import annotations

from collections.abc import AsyncGenerator, AsyncIterator, Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING

import anyio

from hypermorph.failures import Failure
from hypermorph.state import ObservationFrame, StateUpdate

if TYPE_CHECKING:
    from .client import PythonClient


@dataclass
class _Read[R]:
    done: anyio.Event
    task: anyio.TaskHandle[None] | None = None
    frame: R | None = None
    error: BaseException | None = None


class ObservationSession[T, R = ObservationFrame](AsyncIterator[T]):
    """单消费者、单次进入的观察上下文。

    使用 ``async with handle.observe() as states`` 建立完整状态观察。进入时
    首帧已取得，随后命令不会先于观察基线；提前 break、异常、取消或客户端
    关闭都会沿同一资源路径结束观察。未进入上下文不能读取。
    ``client.directory()`` 交回同一种会话，每一项是此刻开着的对象的描述。
    """

    def __init__(
        self,
        client: PythonClient,
        start: Callable[[], AsyncGenerator[R]],
        convert: Callable[[R], T],
    ) -> None:
        """保存打开原始流的方式与逐项转换，观察资源在进入上下文时建立。"""

        self._client = client
        self._start = start
        self._convert = convert
        self._frames: AsyncGenerator[R] | None = None
        self._pending: _Read[R] | None = None
        self._buffer: R | None = None
        self._entered = False
        self._closed = False
        self._closing = False
        self._close_done = anyio.Event()
        self._close_failure: Failure | None = None

    async def __aenter__(self) -> ObservationSession[T, R]:
        """取得首帧并登记所有权；失败的进入也立即释放已建立资源。"""

        self._client._ensure_open()
        if self._entered or self._closed:
            raise RuntimeError("observation sessions can only be entered once")
        self._entered = True
        try:
            self._frames = self._client._begin_observation(self, self._start)
            try:
                self._buffer = await self._read_frame()
            except StopAsyncIteration as exc:
                if self._client._closed:
                    from .client import ClientClosedError

                    raise ClientClosedError("client closed while establishing observation") from exc
                raise RuntimeError("observation ended before its initial baseline") from exc
            # 帧的观察从完整 Snapshot 开始；目录的每一项本来就是完整的一份，只有一份更新接不上任何基线。
            if isinstance(self._buffer, StateUpdate):
                raise RuntimeError("observation must begin with its initial baseline, not a state update")
            self._client._ensure_open()
            if self._closed:
                raise RuntimeError("observation closed while establishing its baseline")
        except BaseException as error:
            await self._close_after_error(error)
            raise
        return self

    def __aiter__(self) -> ObservationSession[T, R]:
        """返回这个单消费者会话的迭代接口。"""

        return self

    async def __anext__(self) -> T:
        """读取一帧并转换；客户端关闭唤醒等待者并正常结束迭代。"""

        if self._closed:
            raise StopAsyncIteration
        if not self._entered:
            raise RuntimeError("enter the observation context before reading")
        try:
            frame = self._buffer
            self._buffer = None
            if frame is None:
                frame = await self._read_frame()
            return self._convert(frame)
        except StopAsyncIteration:
            await self.aclose()
            raise
        except BaseException as error:
            await self._close_after_error(error)
            raise

    async def _read_frame(self) -> R:
        """读取任务独立取消；调用方等待结果凭证，自己的取消仍然传播。"""

        if self._pending is not None:
            raise RuntimeError("an observation supports only one pending read")
        assert self._frames is not None
        pending: _Read[R] = _Read(done=anyio.Event())
        self._pending = pending

        async def read() -> None:
            try:
                assert self._frames is not None
                pending.frame = await anext(self._frames)
            except anyio.get_cancelled_exc_class():
                pass
            except BaseException as error:
                pending.error = error
            finally:
                pending.done.set()

        pending.task = self._client._start_owned(read, name="hypermorph-observe-read")
        try:
            await pending.done.wait()
            if pending.error is not None:
                raise pending.error
            if pending.frame is None:
                raise StopAsyncIteration
            return pending.frame
        finally:
            # 被取消的等待者不能清除仍在执行 finally 的读取；收束先等待同一凭证。
            if pending.done.is_set():
                self._pending = None

    async def aclose(self) -> None:
        """并发关闭共享结果；在途读取结束后再关闭原始流。"""

        if not self._closing:
            self._closing = True
            self._closed = True
            self._buffer = None
            self._client._start_owned(self._finish_close, name="hypermorph-observe-close")
        await self._close_done.wait()
        if self._close_failure is not None:
            self._close_failure.deliver()

    async def _finish_close(self) -> None:
        errors: list[BaseException] = []
        with anyio.CancelScope(shield=True):
            try:
                pending = self._pending
                if pending is not None:
                    assert pending.task is not None
                    pending.task.cancel()
                    await pending.done.wait()
                    if pending.error is not None and not isinstance(pending.error, StopAsyncIteration):
                        errors.append(pending.error)
                if self._frames is not None:
                    try:
                        await self._frames.aclose()
                    except BaseException as error:
                        errors.append(error)
            finally:
                self._client._end_observation(self)
                if errors:
                    self._close_failure = Failure.of(BaseExceptionGroup("observation cleanup failures", errors))
                self._close_done.set()

    async def __aexit__(self, exc_type: object, exc: object, traceback: object) -> None:
        """离开上下文时关闭观察，并保留正文和清理结果。"""

        if isinstance(exc, BaseException):
            await self._close_after_error(exc)
        else:
            await self.aclose()

    async def _close_after_error(self, primary: BaseException) -> None:
        """进入、读取与正文同样保留原错；共享清理已包含原错时不重复归组。

        工作台的会话（``workbench/observation.py``）继承这个类，不调用它的构造器，只用这一个方法；所以这里除了 ``aclose`` 不碰别的成员。
        """

        try:
            # 取消在等待者栈中传播；共享读取与流清理由客户端所有者完成。
            with anyio.CancelScope(shield=True):
                await self.aclose()
        except BaseException as cleanup:
            if cleanup is primary or (isinstance(cleanup, BaseExceptionGroup) and cleanup.subgroup(lambda error: error is primary) is not None):
                raise
            raise BaseExceptionGroup("observation operation and cleanup failures", [primary, cleanup]) from None


__all__ = ["ObservationSession"]
