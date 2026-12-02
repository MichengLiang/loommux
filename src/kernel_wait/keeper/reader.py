"""读者：读一个 kernel 的 iopub 与 shell 两个通道，经翻译器交出事件。

kernel 发来的消息是外部输入：kernel 里跑的是使用者的代码，它能往 IOPub 发任何形状的消息。所以读者逐条防着，一条译不了
就跳过它、写进日志，接着读下一条，与 kernel 里记录器的 ``_guarded`` 同一个做法（:ref:`一台出错，只淹这一台`）。
"""

from __future__ import annotations

import logging
from collections.abc import Callable

import anyio
from anyio.streams.memory import MemoryObjectSendStream
from jupyter_client.asynchronous.client import AsyncKernelClient
from jupyter_client.channels import AsyncZMQSocketChannel

from kernel_wait.contract import logs
from kernel_wait.contract.events import Event
from kernel_wait.contract.translator import Message, Translator

_log = logging.getLogger(__name__)


async def pump(client: AsyncKernelClient, translator: Translator, events: MemoryObjectSendStream[Event]) -> None:
    """读两个通道，直到被取消；每条消息译出的事件依次送出。"""

    async def read(channel: AsyncZMQSocketChannel, name: str, translate: Callable[[Message], list[Event]]) -> None:
        while True:
            message = await channel.get_msg(timeout=None)
            try:
                translated = translate(message)
            except Exception as error:  # noqa: BLE001 - 一条消息的形状不对只跳过它；读这一页的 Agent 由记录器报“没记全”（同一份翻译）
                logs.event(_log, "reader.skipped", channel=name, msg_type=message.get("header", {}).get("msg_type"), error=error)
                continue
            for event in translated:
                events.send_nowait(event)

    async with anyio.create_task_group() as tasks:
        tasks.start_soon(read, client.iopub_channel, "iopub", translator.iopub)
        tasks.start_soon(read, client.shell_channel, "shell", translator.shell)
