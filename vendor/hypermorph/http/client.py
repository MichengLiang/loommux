"""HTTPX 传输使用公共值合同，持有自己的连接池或使用调用方注入的连接池。"""

from __future__ import annotations

import json
from collections.abc import AsyncGenerator, AsyncIterator, Callable, Mapping
from contextlib import AsyncExitStack, aclosing
from os import PathLike
from typing import TYPE_CHECKING, Literal, cast

import anyio
import httpx

from hypermorph.clients.errors import CommandResultUnknownError, ConnectionFailedError, ObservationLostError
from hypermorph.clients.transport import ClientTransport
from hypermorph.commands import Command, CommandResult
from hypermorph.content import Content
from hypermorph.objects.descriptors import ObjectDescriptor
from hypermorph.objects.public_values import PublicValueError, parse, wire_value
from hypermorph.protocol.codec import (
    descriptor_from_dict,
    result_from_json,
    snapshot_from_json,
    update_from_json,
    value_from_json,
)
from hypermorph.protocol.errors import error_from_payload
from hypermorph.state import ObservationFrame, Snapshot

if TYPE_CHECKING:
    from httpx_sse import EventSource, ServerSentEvent

# 连不上：服务还没在那个地址上听，请求没交出去；立刻再试也一样，交给调用方。
_CANNOT_CONNECT = (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout)
# 连接在回答到达之前断了：服务端关空闲连接的同时请求正写上去，或服务重启以后池里的旧连接在 FIN 到达之前看上去仍可用
# （RFC 9112 §9.5）。读请求换一条连接重试一次，命令不重试（docs/explanation/runtime-lifecycle.rst“命令不自动重试”之后的几段）。
# 读超时不在此列：那是服务端慢，不是连接断了。
_BROKEN_BEFORE_RESPONSE = (httpx.ReadError, httpx.WriteError, httpx.RemoteProtocolError)


def _undelivered(method: str, error: httpx.TransportError) -> ConnectionError:
    """一次请求没拿到回答时交出的声明过的错误：命令发出以后可能已经执行，是结果未知；连不上与读请求是连接失败。"""

    if method == "POST" and not isinstance(error, _CANNOT_CONNECT):
        return CommandResultUnknownError(str(error))
    return ConnectionFailedError(str(error))


def _encode_command(body: Mapping[str, object]) -> object:
    """完整信封只转换一次；两种输入形式共用发送前的 input 失败。"""
    try:
        return wire_value(body)
    except Exception as error:
        raise PublicValueError(str(error), phase="input", committed=False) from error


def _command_body(command: Command) -> object:
    return _encode_command(
        {
            "object_id": command.object_id,
            "name": command.name,
            "args": list(command.args),
            "kwargs": dict(command.kwargs or {}),
            **({} if command.caller is None else {"caller": command.caller}),
        }
    )


def _frame(event: ServerSentEvent) -> ObservationFrame | None:
    """单对象观察流的一个事件：基线或更新；别的事件不交付。"""

    if event.event == "snapshot":
        return snapshot_from_json(event.data)
    if event.event == "update":
        return update_from_json(event.data)
    return None


def _directory(event: ServerSentEvent) -> tuple[ObjectDescriptor, ...] | None:
    """目录流的一个事件：一份目录；别的事件不交付。"""

    if event.event != "directory":
        return None
    return tuple(descriptor_from_dict(item) for item in json.loads(event.data))


class HttpTransport(ClientTransport):
    """通过 HTTP 路由提供与 LocalTransport 相同的 PythonClient 契约。"""

    @property
    def value_format(self) -> Literal["python", "json"]:
        """经 HTTP 交来的是线上形状。"""

        return "json"

    def __init__(self, base_url: str, *, client: httpx.AsyncClient | None = None) -> None:
        """创建 HTTP 传输。

        :param base_url: Runtime HTTP 应用的根 URL。
        :param client: 可注入的 HTTPX 客户端；省略时由传输拥有并关闭。
        """

        # 传输配置提供服务地址；注入的 HTTPX 客户端提供连接池与请求配置并保留自己的地址。
        # 自己建的连接池用 HTTPX 的默认设置：空闲 5 秒放下连接，短于 Hypermorph 服务留空闲连接的 30 秒
        # （http/listeners.py 的 ListenerConfig），空闲超时就不会与请求撞上。
        self._base_url = base_url.rstrip("/")
        self._owns_client = client is None
        self._client: httpx.AsyncClient = client or httpx.AsyncClient()

    @staticmethod
    def _check(response: httpx.Response) -> None:
        """公共错误信封恢复语义；非协议响应保留结果未知和 HTTP 诊断。"""

        if response.is_success:
            return
        try:
            payload = response.json()
        except ValueError:
            payload = {}
        if isinstance(payload, dict) and "error" in payload:
            raise error_from_payload(
                payload,
                diagnostics={
                    "status": response.status_code,
                    "url": str(response.request.url),
                },
            )
        raise CommandResultUnknownError(f"HTTP {response.status_code} did not deliver a Hypermorph result")

    async def _request(
        self,
        method: str,
        url: str,
        *,
        params: dict[str, str] | None = None,
        body: object = None,
        content: bytes | AsyncIterator[bytes] | None = None,
        headers: dict[str, str] | None = None,
    ) -> httpx.Response:
        # 读请求不改变状态，断在回答之前可以重试一次；一次失败的自动重试不再重试（RFC 9110 §9.2.2）。命令可能已经执行，不重试。
        retry = method == "GET"
        while True:
            try:
                response = await self._client.request(method, url, params=params, json=body, content=content, headers=headers)
            except httpx.TransportError as error:
                if retry and isinstance(error, _BROKEN_BEFORE_RESPONSE):
                    retry = False
                    continue
                raise _undelivered(method, error) from error
            break
        self._check(response)
        return response

    async def describe(self, object_id: str) -> ObjectDescriptor:
        """通过 HTTP 读取对象描述。

        :param object_id: Runtime 对象身份。
        :returns: 反序列化后的对象描述。
        """

        response = await self._request("GET", f"{self._base_url}/object/descriptor", params={"object_id": object_id})
        return descriptor_from_dict(response.json())

    async def objects(self) -> tuple[ObjectDescriptor, ...]:
        """通过 HTTP 列出公开对象描述。

        :returns: 反序列化后的对象描述元组。
        """

        response = await self._request("GET", f"{self._base_url}/objects")
        return tuple(descriptor_from_dict(item) for item in response.json())

    async def invoke(self, command: Command) -> CommandResult:
        """通过 ``POST /commands/result`` 提交命令并重建完整提交。

        :param command: 传输无关的命令请求。
        :returns: 方法返回值、Snapshot 和 StateUpdate。
        """

        response = await self._request("POST", f"{self._base_url}/commands/result", body=_command_body(command))
        try:
            return result_from_json(response.content)
        except Exception as error:
            raise CommandResultUnknownError("response did not contain a valid command result") from error

    async def invoke_value(self, command: Command) -> object:
        """通过 ``POST /commands`` 提交命令，只取回业务值；Snapshot 与更新不过线。

        :param command: 传输无关的命令请求。
        :returns: 线上形状的方法返回值。
        """

        return await self._value_response(_command_body(command))

    async def invoke_named(self, object_id: str, name: str, values: Mapping[str, object], /, *, caller: str | None = None) -> object:
        """values 保留省略；服务端有真实默认值，客户端不排位。"""

        return await self._value_response(
            _encode_command(
                {
                    "object_id": object_id,
                    "name": name,
                    "values": values,
                    **({} if caller is None else {"caller": caller}),
                }
            )
        )

    async def _value_response(self, body: object) -> object:
        response = await self._request("POST", f"{self._base_url}/commands", body=body)
        try:
            return value_from_json(response.content)
        except Exception as error:
            raise CommandResultUnknownError("response did not contain a valid command value") from error

    async def snapshot(self, object_id: str) -> Snapshot:
        """通过 HTTP 读取完整当前 Snapshot。

        :param object_id: Runtime 对象身份。
        :returns: 反序列化后的 Snapshot。
        """

        response = await self._request("GET", f"{self._base_url}/object/snapshot", params={"object_id": object_id})
        return snapshot_from_json(response.content)

    async def _events[R](
        self,
        path: str,
        params: dict[str, str] | None,
        read: Callable[[ServerSentEvent], R | None],
        *,
        end: str,
        broke_off: str,
        ended_early: str,
    ) -> AsyncGenerator[R]:
        """HTTPX 持有响应，httpx-sse 解析事件，``read`` 把一个事件读成交付的一项（不交付时为 ``None``）。

        只有 ``end`` 事件说观察的东西结束了；没有它的 EOF 是传输结束（服务端停了传输、网络断了），
        对象与 Runtime 可能都还在，以 :class:`ObservationLostError` 交付，不当作正常结束。
        """
        async with AsyncExitStack() as owned:
            stream = await self._open_events(owned, f"{self._base_url}{path}", params)
            # 拒绝的回答是一份公开错误信封，不是事件流；流式响应要先读完正文，_check 才取得到它。成功的流不在这里读。
            if not stream.response.is_success:
                await stream.response.aread()
            self._check(stream.response)
            # SSE 以 UTF-8 读取；utf-8-sig 同时消费流首 BOM，保留第一帧事件名。
            stream.response.encoding = "utf-8-sig"
            try:
                # 结束时提前离开循环：离开 async for 不关闭被迭代的生成器，由这里收尾，不留给事件循环的 asyncgen 钩子。
                async with aclosing(stream.aiter_sse()) as events:
                    async for event in events:
                        if event.event == end:
                            return
                        if event.data and (item := read(event)) is not None:
                            yield item
            except httpx.TransportError as error:
                raise ObservationLostError(f"{broke_off}: {error}") from error
        raise ObservationLostError(ended_early)

    async def _open_events(self, owned: AsyncExitStack, url: str, params: dict[str, str] | None) -> EventSource:
        """建立一条事件流，交给 ``owned`` 持有：建流是一个读请求，失败照读请求交出、断在回答之前时重试一次。"""
        from httpx_sse import aconnect_sse

        timeout = httpx.Timeout(self._client.timeout)
        timeout.read = None
        retry = True
        while True:
            try:
                return await owned.enter_async_context(aconnect_sse(self._client, "GET", url, params=params, timeout=timeout))
            except httpx.TransportError as error:
                if retry and isinstance(error, _BROKEN_BEFORE_RESPONSE):
                    retry = False
                    continue
                raise _undelivered("GET", error) from error

    def watch(self, object_id: str) -> AsyncGenerator[ObservationFrame]:
        """一个对象的 SSE 观察流：交回的异步生成器迭代时才连上，读到对象结束为止。"""

        return self._events(
            "/object/watch",
            {"object_id": object_id},
            _frame,
            end="closed",
            broke_off=f"the observation of {object_id!r} broke off",
            ended_early=f"the observation stream of {object_id!r} ended before the object closed",
        )

    def directory(self) -> AsyncGenerator[tuple[ObjectDescriptor, ...]]:
        """``GET /objects/directory`` 的惰性迭代器：每个 ``directory`` 事件是一份目录，``ended`` 是 Runtime 结束。"""

        return self._events(
            "/objects/directory",
            None,
            _directory,
            end="ended",
            broke_off="the directory observation broke off",
            ended_early="the directory stream ended before the Runtime closed",
        )

    async def upload(self, source: bytes | str | PathLike[str], media_type: str) -> Content:
        """``POST /content``：请求体就是字节，交回它的引用；文件一块一块送，整份不进内存。

        同样的字节再传一次得到同一个引用，所以结果未知（:class:`~hypermorph.clients.CommandResultUnknownError`）时可以放心重传。
        """

        body = source if isinstance(source, bytes) else _chunks(source)
        response = await self._request("POST", f"{self._base_url}/content", content=body, headers={"Content-Type": media_type})
        return cast(Content, parse(Content, response.json()))

    async def download(self, content: Content) -> bytes:
        """``GET /content/{sha256}``：取回字节。

        :raises ~hypermorph.content.ContentNotFoundError: 服务的内容仓里没有它。
        """

        response = await self._request("GET", f"{self._base_url}/content/{content.sha256}")
        return response.content

    async def aclose(self) -> None:
        """关闭当前传输创建的 HTTPX 客户端；注入客户端由注入者管理。"""

        if self._owns_client:
            await self._client.aclose()


async def _chunks(path: str | PathLike[str]) -> AsyncIterator[bytes]:
    async with await anyio.open_file(path, "rb") as stream:
        while chunk := await stream.read(1024 * 1024):
            yield chunk
