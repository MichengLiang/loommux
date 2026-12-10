"""本次执行的信号监听：停止工作，但持续监听到应用资源退出完成。"""

from __future__ import annotations

import signal
from collections.abc import Awaitable, Callable, Iterator
from contextlib import contextmanager
from types import FrameType
from typing import cast

import anyio
from anyio.abc import TaskStatus

from ._diagnostics import Execution


@contextmanager
def _record_arrival(execution: Execution) -> Iterator[None]:
    """在同步代码继续之前确认停止事实，AnyIO 仍拥有信号唤醒和异步取消。

    asyncio 接收器先经事件循环再产出信号，没有公开 drain；同步输出后立即结束
    可能来不及消费。这里包装已安装的 Python handler，先登记再原样委托，不以
    若干次 checkpoint 或固定时长猜测队列已空；撤销前收到的事实不依赖消费调度。
    """
    handlers: dict[int, Callable[[int, FrameType | None], None]] = {number: cast(Callable[[int, FrameType | None], None], signal.getsignal(number)) for number in (signal.SIGINT, signal.SIGTERM)}

    def record(number: int, frame: FrameType | None) -> None:
        execution.interrupt(number)
        handlers[number](number, frame)

    try:
        for number in handlers:
            signal.signal(number, record)
        yield
    finally:
        for number, handler in handlers.items():
            signal.signal(number, handler)


async def _receive(scope: anyio.CancelScope, execution: Execution, *, task_status: TaskStatus[None]) -> None:
    with anyio.open_signal_receiver(signal.SIGINT, signal.SIGTERM) as incoming, _record_arrival(execution):
        task_status.started()
        async for _ in incoming:
            scope.cancel()


async def _supervise(operation: Callable[[], Awaitable[None]], execution: Execution) -> BaseException | None:
    failure: BaseException | None = None
    async with anyio.create_task_group() as signals:
        with anyio.CancelScope() as work:
            try:
                await signals.start(_receive, work, execution)
                await operation()
            except BaseException as error:
                # 异常先离开监督任务组，避免仅为管理接收器就包一层单异常组。
                failure = error
        signals.cancel_scope.cancel()
    return failure


def run(operation: Callable[[], Awaitable[None]], execution: Execution) -> BaseException | None:
    previous = {number: signal.getsignal(number) for number in (signal.SIGINT, signal.SIGTERM)}
    try:
        return anyio.run(_supervise, operation, execution)
    finally:
        # asyncio 的接收器移除 loop handler 后使用默认处理器；还须恢复调用方原来的 Python 处理器。
        for number, handler in previous.items():
            if signal.getsignal(number) != handler:
                signal.signal(number, handler)
