"""读者：读一个 kernel 的 iopub 与 shell 两个通道，经翻译器交出事件。"""

from __future__ import annotations

from collections.abc import Callable

import anyio
from anyio.streams.memory import MemoryObjectSendStream
from jupyter_client.asynchronous.client import AsyncKernelClient
from jupyter_client.channels import AsyncZMQSocketChannel

from kernel_wait.contract.events import Event
from kernel_wait.contract.translator import Message, Translator


async def pump(client: AsyncKernelClient, translator: Translator, events: MemoryObjectSendStream[Event]) -> None:
    """读两个通道，直到被取消；每条消息译出的事件依次送出。"""

    async def read(channel: AsyncZMQSocketChannel, translate: Callable[[Message], list[Event]]) -> None:
        while True:
            for event in translate(await channel.get_msg(timeout=None)):
                events.send_nowait(event)

    async with anyio.create_task_group() as tasks:
        tasks.start_soon(read, client.iopub_channel, translator.iopub)
        tasks.start_soon(read, client.shell_channel, translator.shell)
