"""已接纳命令的完成与领取凭据。

执行由 Runtime 持有，调用方只等待凭据。完成与领取分开记录，使宿主能够
在清理后交付无人领取的失败，同时避免在等待者尚未领取时重复报告同一异常。
"""

from dataclasses import dataclass

import anyio

from hypermorph.commands import CommandResult


@dataclass(eq=False)
class CommandWork:
    completion: anyio.Event
    disposition: anyio.Event
    result: CommandResult | None = None
    error: BaseException | None = None
    claimed: bool = False
    # 这一次执行的任务。执行归 Runtime：取消它就是执行的主人取消执行，事务回滚，等待者照常领取结果
    # （:ref:`错误与取消：执行、等待和结果各有归属`）。Runtime 自己不单独取消一次执行，关闭时随任务组一起取消。
    task: anyio.TaskHandle[None] | None = None
