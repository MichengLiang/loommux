"""工作台传输只移动调用位置：每一步都转给宿主建的那份传输，值以那个传输交来的形状交出。

``Workbench`` 的宿主包着 LocalTransport（领域值），``Workbench.connect`` 的宿主包着 HttpTransport
（线上形状）。值是什么形状，是被包着的那个传输的事实，这里只转述它。

这里不缓冲观察帧。宿主的 PythonClient 与 Runtime 继续拥有观察资源和慢读
策略，桥接逐次领取原始迭代器，避免第二层队列积压已经过时的增量。
"""

from __future__ import annotations

from collections.abc import AsyncGenerator, Callable, Mapping
from functools import partial
from os import PathLike
from typing import Any, Literal

from hypermorph.clients import PythonClient
from hypermorph.clients.observation import ObservationSession
from hypermorph.clients.transport import ClientTransport
from hypermorph.commands import Command, CommandResult
from hypermorph.content import Content
from hypermorph.objects.descriptors import ObjectDescriptor
from hypermorph.state import ObservationFrame, Snapshot

from .bridge import Bridge


class WorkbenchTransport:
    """将客户端交付委托到宿主；关闭客户端不移交 Runtime 所有权。"""

    def __init__(self, bridge: Bridge, client: PythonClient, hosted: ClientTransport) -> None:
        """接上宿主一侧的两样，它们都由宿主建立。

        :param client: 宿主的客户端：观察与目录由它持有，也由它收束。
        :param hosted: ``client`` 用的那份传输：命令、描述与字节直接交给它。
        """

        self.bridge = bridge
        self.client = client
        self.hosted = hosted

    @property
    def value_format(self) -> Literal["python", "json"]:
        """被包着的传输交来的值的形状；具体句柄据此决定要不要按声明解码。"""

        return self.hosted.value_format

    async def describe(self, object_id: str) -> ObjectDescriptor:
        return await self.bridge.call_with(self.hosted.describe, object_id)

    async def objects(self) -> tuple[ObjectDescriptor, ...]:
        return await self.bridge.call(self.client.objects)

    async def invoke(self, command: Command) -> CommandResult:
        # 接纳合同：等待者走开以后命令照常执行，没人领取的失败由宿主在收束时交付。
        return await self.bridge.call(partial(self.hosted.invoke, command), unclaimed=self.bridge.keep_for_close)

    async def invoke_value(self, command: Command) -> object:
        # 与 invoke 同一条接纳合同。
        return await self.bridge.call(partial(self.hosted.invoke_value, command), unclaimed=self.bridge.keep_for_close)

    async def invoke_named(self, object_id: str, name: str, values: Mapping[str, object], /, *, caller: str | None = None) -> object:
        return await self.bridge.call(partial(self.hosted.invoke_named, object_id, name, values, caller=caller), unclaimed=self.bridge.keep_for_close)

    async def snapshot(self, object_id: str) -> Snapshot:
        return await self.bridge.call_with(self.hosted.snapshot, object_id)

    async def upload(self, source: bytes | str | PathLike[str], media_type: str) -> Content:
        return await self.bridge.call(partial(self.hosted.upload, source, media_type))

    async def download(self, content: Content) -> bytes:
        return await self.bridge.call_with(self.hosted.download, content)

    def watch(self, object_id: str) -> AsyncGenerator[ObservationFrame]:
        return self._bridged(lambda: self.client._make_observation(object_id, lambda frame: frame))

    def directory(self) -> AsyncGenerator[tuple[ObjectDescriptor, ...]]:
        return self._bridged(self.client.directory)

    async def _bridged[R](self, make: Callable[[], ObservationSession[R, Any]]) -> AsyncGenerator[R]:
        session = await self.bridge.call(make)
        try:
            await self.bridge.call(session.__aenter__)
            while True:
                try:
                    item = await self.bridge.call(session.__anext__)
                except StopAsyncIteration:
                    return
                yield item
        finally:
            if not self.bridge.closed:
                await self.bridge.call(session.aclose)

    async def aclose(self) -> None:
        await self.bridge.call(self.client.aclose)
