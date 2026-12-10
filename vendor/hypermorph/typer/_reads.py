"""借用 SDK 的快照与观察会话，终端不另写更新物化或重连机制。"""

from typing import TextIO

import anyio

from hypermorph.clients.handle import ObjectHandle
from hypermorph.protocol.codec import snapshot_payload

from ._diagnostics import Execution
from ._output import emit


async def snapshot(handle: ObjectHandle, output: TextIO, execution: Execution) -> None:
    execution.stage = "observe"
    emit(snapshot_payload(await handle.snapshot()), output, execution)


async def watch(timeout: float | None, handle: ObjectHandle, output: TextIO, execution: Execution) -> None:
    execution.stage = "observe"
    # 会话的进入也在期限里；不能先等到首帧再开始计时。
    with anyio.move_on_after(timeout) as limit:
        async with handle.observe() as states:
            try:
                async for state in states:
                    emit(snapshot_payload(state), output, execution)
                    execution.stage = "observe"
            except BaseException as error:
                execution.remember(error)
                raise
            else:
                execution.stage = "cleanup"
    if limit.cancelled_caught:
        # 正常到点的内部取消不是失败；观察清理失败会先抛出，不会走到这里。
        execution.primary = None
