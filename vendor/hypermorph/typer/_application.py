"""手写终端应用只提供资源工厂和值投影，运行与对象投影使用同一份机制。"""

from __future__ import annotations

from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from functools import partial
from typing import TextIO

import anyio

from ._diagnostics import Execution
from ._execution import _run, _using_resource
from ._output import emit


async def _application[T](
    open_application: Callable[[Callable[[], None]], AbstractAsyncContextManager[T]],
    value: Callable[[T], object],
    output: TextIO,
    execution: Execution,
) -> None:
    stopped = anyio.Event()

    async def use(resource: T, output: TextIO, execution: Execution) -> None:
        # 投影函数也可能失败，阶段必须先切换，不能等 emit 收到结果后才标记。
        execution.stage = "output"
        emit({"value": value(resource)}, output, execution)
        execution.stage = "application"
        await stopped.wait()

    await _using_resource(partial(open_application, stopped.set), use, output, execution)


def run_application[T](
    open_application: Callable[[Callable[[], None]], AbstractAsyncContextManager[T]],
    *,
    value: Callable[[T], object],
) -> None:
    """进入应用、输出一次公开值，等待正常停止或信号，退出本次自有资源。

    工厂接收同步、幂等的 request_stop：进入前调用只锁存请求，不取消进入；
    yield 后仍输出一次再退出，等待中调用会唤醒退出，清理中调用不改变结果。
    应用的上下文拥有并收束后台工作，value 只是同步值投影，SDK 不添加领域对象。

    本次不是一条领域命令，顶层命令事实始终为 None，内部 SDK 属性保留在 cause。
    工厂 BadParameter 等明确边界、信号优先、输出与清理失败和 handler 恢复
    共用对象投影的机制，见 :ref:`手写应用的终端运行`。
    """
    _run(partial(_application, open_application, value), Execution(executed=None, committed=None))
