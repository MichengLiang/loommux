"""按住：一位参与者一直在场的那一段，向在场簿成对投“来了一位”“走了一位”。

按住的人各有各的传输：门上 ``attend`` 的一条 HTTP 连接开着，MCP 门里一个会话的 ``GET`` 流开着、又有默认的 kernel。传输
怎样开合是它们自己的事；到了在场簿，都是同一个动作（:ref:`在场：有人一直踩，就别收`的“按住由门来翻译”与 :ref:`MCP 那扇门：管自己的 kernel，会话记得默认`
的“按住”）。成对的那一段只写在这里：漏投一个“走了”，这一家就永远算有人在。
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import AsyncIterator
from contextlib import aclosing, asynccontextmanager, suppress

from hypermorph import ObjectNotFoundError, Runtime, RuntimeClosedError

from kernel_wait.contract import logs
from kernel_wait.contract.names import PRESENCE_ID
from kernel_wait.keeper.presence import Arrived, Left

_log = logging.getLogger(__name__)


@asynccontextmanager
async def attending(runtime: Runtime, name: str) -> AsyncIterator[None]:
    """在这一段里按住 ``name``：进入时投“来了一位”，离开时（正常结束、取消或出错）投“走了一位”。

    调用的一方先确认 ``name`` 是一个不在回收中的 kernel；在场簿只认 kernel 此刻的那一生。
    """

    # 每次按住一个自己的记号：走的时候只摘这一个，同名再开的新一生不受旧按住迟到的“走了”影响。
    token = uuid.uuid4().hex
    runtime.send(PRESENCE_ID, Arrived(name, token))
    # 心跳不记，只记按住的开与合：复盘“为什么没被自动回收”看它。
    logs.event(_log, "presence.held", kernel=name)
    try:
        yield
    finally:
        logs.event(_log, "presence.released", kernel=name)
        # kernel 已经结束（在场簿删了那一条）或守护者正在关：没有要摘的了。
        with suppress(ObjectNotFoundError, RuntimeClosedError):
            runtime.send(PRESENCE_ID, Left(name, token))


async def until_gone(runtime: Runtime, name: str) -> str:
    """等到这个 kernel 开始回收或对象结束，交回按住随之结束的原因。"""

    try:
        async with aclosing(runtime.views(name, lambda state: state["status"])) as statuses:
            async for status in statuses:
                if status == "stopping":
                    return f"kernel {name} 被回收了，按住随之结束"
    except ObjectNotFoundError:
        pass
    return f"kernel {name} 不在了，按住随之结束"
