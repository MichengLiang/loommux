"""本地传输使用调用方拥有的 Runtime。"""

from __future__ import annotations

from collections.abc import AsyncGenerator, Mapping
from os import PathLike
from typing import Literal

from hypermorph.commands import Command, CommandResult
from hypermorph.content import Content
from hypermorph.objects.descriptors import ObjectDescriptor
from hypermorph.runtime import Runtime
from hypermorph.runtime.arguments import command_arguments
from hypermorph.state import ObservationFrame, Snapshot


class LocalTransport:
    """直接使用 Runtime，同时保留远程客户端的传输契约。"""

    value_format: Literal["python", "json"] = "python"

    def __init__(self, runtime: Runtime) -> None:
        """绑定客户端将要控制对象的 Runtime。

        :param runtime: 已打开目标对象的 Runtime。
        """

        self._runtime = runtime

    async def describe(self, object_id: str) -> ObjectDescriptor:
        """从所属 Runtime 读取对象描述。

        :param object_id: 目标对象身份。
        :returns: 对象公开描述。
        """

        return self._runtime.describe(object_id)

    async def objects(self) -> tuple[ObjectDescriptor, ...]:
        """按 Runtime 身份顺序列出对象描述。

        :returns: 已打开对象描述元组。
        """

        return self._runtime.objects()

    async def invoke(self, command: Command) -> CommandResult:
        """通过 Runtime 的公开命令边界提交请求。

        :param command: 要提交的命令。
        :returns: 已提交命令结果。
        """

        return await self._runtime.invoke(command)

    async def invoke_value(self, command: Command) -> object:
        """通过 Runtime 的公开命令边界提交请求，交回业务值。

        :param command: 要提交的命令。
        :returns: 方法返回值。
        """

        return (await self._runtime.invoke(command)).value

    async def invoke_named(self, object_id: str, name: str, values: Mapping[str, object], /, *, caller: str | None = None) -> object:
        """用 Runtime 的真实描述排位，展示默认值不参与执行。"""

        descriptor = next((item for item in self._runtime.describe(object_id).commands if item.name == name), None)
        args, kwargs = ((), values) if descriptor is None else command_arguments(descriptor, values)
        return await self.invoke_value(Command(object_id, name, args, kwargs, caller))

    async def upload(self, source: bytes | str | PathLike[str], media_type: str) -> Content:
        """本地没有字节的路：内容仓是应用自己打开的，Runtime 不认识它（见 :ref:`二进制的值：大的挪到行外`）。

        :raises TypeError: 总是；直接交给内容仓（``ContentStore.put_bytes`` 或 ``put_path``）。
        """

        raise TypeError("a local client has no route for bytes: put them into the ContentStore the application opened (put_bytes or put_path)")

    async def download(self, content: Content) -> bytes:
        """本地没有字节的路，见 :meth:`upload`。

        :raises TypeError: 总是；直接问内容仓（``ContentStore.read`` 或 ``path``）。
        """

        raise TypeError("a local client has no route for bytes: read them from the ContentStore the application opened (read or path)")

    async def snapshot(self, object_id: str) -> Snapshot:
        """读取与网络传输相同的已提交视图。

        :param object_id: 目标对象身份。
        :returns: 完整当前 Snapshot。
        """

        return await self._runtime.snapshot(object_id)

    def watch(self, object_id: str) -> AsyncGenerator[ObservationFrame]:
        """返回惰性原始流，真正迭代时才开始观察。

        :param object_id: 目标对象身份。
        :returns: Runtime 原始观察流。
        """

        return self._runtime.watch(object_id)

    def directory(self) -> AsyncGenerator[tuple[ObjectDescriptor, ...]]:
        """返回 Runtime 的目录流，真正迭代时才开始读。

        :returns: :meth:`~hypermorph.runtime.Runtime.directory`。
        """

        return self._runtime.directory()

    async def aclose(self) -> None:
        """结束本地传输；所属 Runtime 的生命周期由调用方持有。"""
