"""客户端传输的值合同。"""

from __future__ import annotations

from collections.abc import AsyncGenerator, Mapping
from os import PathLike
from typing import Literal, Protocol

from hypermorph.commands import Command, CommandResult
from hypermorph.content import Content
from hypermorph.objects.descriptors import ObjectDescriptor
from hypermorph.state import ObservationFrame, Snapshot


class ClientTransport(Protocol):
    """本地客户端和 HTTP 客户端共同遵守的最小传输协议。"""

    @property
    def value_format(self) -> Literal["python", "json"]:
        """这个传输交来的值的形状：``python`` 是领域值，``json`` 是线上形状，具体句柄据此按声明解码。"""
        ...

    async def describe(self, object_id: str) -> ObjectDescriptor:
        """读取一个对象的公开描述。

        :param object_id: 目标对象身份。
        :returns: 对象字段与命令描述。
        """
        ...

    async def objects(self) -> tuple[ObjectDescriptor, ...]:
        """列出当前可访问的公开对象描述。

        :returns: 按传输实现约定排序的对象描述。
        """
        ...

    async def invoke(self, command: Command) -> CommandResult:
        """提交一条命令并返回已提交结果。

        :param command: 传输无关的命令请求。
        :returns: 方法返回值、完整 Snapshot 和状态更新。
        """
        ...

    async def invoke_value(self, command: Command) -> object:
        """提交一条命令，只交回业务值。

        与 :meth:`invoke` 同一条接纳合同、同样的错误；Runtime 照旧产生完整提交，跨进程的传输只把业务值
        送过线（命令方法只要它）。

        :param command: 传输无关的命令请求。
        :returns: 方法返回值，按 ``value_format`` 交付。
        """
        ...

    async def invoke_named(self, object_id: str, name: str, values: Mapping[str, object], /, *, caller: str | None = None) -> object:
        """按参数名提交显式值，排位留给真实领域描述的拥有者；只交回业务值。

        HTTP 使用既有 values 信封，本地用 Runtime 的真实默认值补位。
        """
        ...

    async def snapshot(self, object_id: str) -> Snapshot:
        """读取一个对象的完整当前 Snapshot。

        :param object_id: 目标对象身份。
        :returns: 完整当前状态。
        """
        ...

    def watch(self, object_id: str) -> AsyncGenerator[ObservationFrame]:
        """返回惰性且可显式关闭的原始观察流。

        :param object_id: 目标对象身份。
        :returns: 首帧为 Snapshot、后续为 Snapshot 或 StateUpdate 的异步迭代器。
        """
        ...

    def directory(self) -> AsyncGenerator[tuple[ObjectDescriptor, ...]]:
        """返回惰性且可显式关闭的目录流：先是此刻的目录，之后每次有对象打开或结束以后的目录。

        :returns: 每一项是开着的对象的描述（按身份排序、带一生）的异步迭代器；Runtime 结束时取完最后一份结束。
        """
        ...

    async def upload(self, source: bytes | str | PathLike[str], media_type: str) -> Content:
        """把一份字节送进服务的内容仓，交回它的引用。

        :param source: 字节本身，或一个文件的路径（一块一块送，整份不进内存）。
        :param media_type: 它是什么，``type/subtype``。
        """
        ...

    async def download(self, content: Content) -> bytes:
        """从服务的内容仓取回一份字节。"""
        ...

    async def aclose(self) -> None:
        """释放传输层持有的资源。"""
        ...
