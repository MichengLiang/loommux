"""按名字转发：一扇门面把 ``/<名字>/<其余的路径>`` 原样转给登记处此刻记着的那扇门。

许多个 Runtime 各在自己的进程里开门，一处登记处知道“名字 → 地址”；门面挂在某个路径前缀下，每来一个请求现解析一次名字，
把方法、路径、查询、请求头与请求体原样发过去，回答一段段原样转回，观察的长流（SSE）不攒。它不认识门后面是什么，也不认识
登记处：解析由应用交给它。设计见 ``docs/explanation/gateway.rst``。

名字与其余的路径都从原始路径（ASGI 的 ``raw_path``）里取：名字可以带斜线，写成 ``%2F`` 留在它那一段里；其余的路径原样过去。

转发要 httpx 与 Starlette，属于 ``http`` 这一组可选依赖（或 ``server`` 加 ``http-client``）。
"""

from __future__ import annotations

import logging
from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import aclosing
from typing import cast
from urllib.parse import quote_from_bytes, unquote_to_bytes

import anyio
import httpx
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import PlainTextResponse, Response, StreamingResponse
from starlette.routing import Route
from starlette.types import Receive, Scope, Send

__all__ = ["Resolve", "gateway"]

logger = logging.getLogger(__name__)

#: 名字 → 此刻的地址（``http://127.0.0.1:41873`` 这样的根），名字不在时交回 ``None``。
type Resolve = Callable[[str], Awaitable[str | None]]

_METHODS = ["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"]
# 逐跳的头只属于一段连接（RFC 9110 §7.6.1）：转过去的是请求与回答，不是哪一段连接；Host 由目标地址重新给出。
_HOP_BY_HOP = frozenset({"connection", "keep-alive", "proxy-authenticate", "proxy-authorization", "te", "trailer", "transfer-encoding", "upgrade", "host"})
# 原始路径里原样保留的字符：已有的百分号写法（连同 %）、斜线分段、子分隔符与 RFC 3986 的不保留字符不动；只给服务器交来的
# 原始字节里不是 ASCII 的那几个补上编码（没先编码就发出的客户端也有）。
_RAW_SAFE = "%/:@!$&'()*+,;=-._~"


def _passed(headers: list[tuple[bytes, bytes]]) -> list[tuple[bytes, bytes]]:
    return [(key, value) for key, value in headers if key.decode("latin-1").lower() not in _HOP_BY_HOP]


def _split(scope: Scope) -> tuple[str, bytes | None]:
    """前缀后面的第一段原始路径解码成名字，其余的原始路径原样；只有名字、没有结尾斜线时其余为 ``None``。

    服务器在路由之前已经解码过路径（``scope["path"]``），照它切，``a%2Fb`` 就成了名字 ``a`` 与其余的 ``b/…``；所以按原始路径
    切。挂载前缀（``root_path``）是应用写下的字面路径，它占几段，原始路径就跳过几段。服务器没给原始路径时退回编码解码后的路径，
    名字里的斜线就分不出来了。
    """

    raw: bytes = scope.get("raw_path") or quote_from_bytes(cast(str, scope["path"]).encode()).encode("ascii")
    segments = raw.split(b"/")[1 + cast(str, scope.get("root_path", "")).count("/") :]
    name = unquote_to_bytes(segments[0]).decode("utf-8", errors="replace")
    return name, None if len(segments) == 1 else b"/".join(segments[1:])


def _ascii(raw: bytes) -> str:
    return quote_from_bytes(raw, safe=_RAW_SAFE)


def _not_forwarded(request: Request, name: str) -> Response:
    """前缀下面没有名字，或只有名字、没有结尾斜线：前者 404，后者 307 补上斜线。"""

    if not name:
        return PlainTextResponse("门面下面要写一个名字：<前缀>/<名字>/", status_code=404)
    # 补的是用的人写下的那个路径，所以照原始路径补：从解码后的 request.url 重拼的话，名字里的 %2F 会变成斜线。
    raw: bytes = request.scope.get("raw_path") or request.url.path.encode()
    query = request.url.query
    return Response(status_code=307, headers={"location": _ascii(raw) + "/" + (f"?{query}" if query else "")})


def _outgoing(request: Request, base: str, rest: bytes, connect_timeout: float) -> httpx.Request:
    """发往门后面的那一个请求：目标是门的根加上原始的其余路径与查询串，请求头去掉逐跳的，请求体一段段转。"""

    target = httpx.URL(base.rstrip("/") + "/" + _ascii(rest)).copy_with(query=request.scope["query_string"] or None)
    body = None if request.method in ("GET", "HEAD") else request.stream()
    outgoing = httpx.Request(request.method, target, headers=_passed(request.headers.raw), content=body)
    outgoing.extensions["timeout"] = {"connect": connect_timeout, "pool": connect_timeout, "read": None, "write": None}
    return outgoing


class _Relayed(StreamingResponse):
    """转回的回答：回答结束时关掉上游，不论正文读没读、读到哪。

    关上游不能只写在正文生成器的 ``finally`` 里：下游在回答的头送出时就已经走了（ASGI 2.4 的 ``send`` 抛 OSError，更早的规范里
    断开先于正文），正文一次也没被迭代，没开始的生成器没有 ``finally`` 可执行，门后面的观察就留着没人读。
    """

    def __init__(self, content: AsyncGenerator[bytes], *, status_code: int, close: Callable[[], Awaitable[None]]) -> None:
        super().__init__(content, status_code=status_code)
        self._content = content
        self._close = close

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        try:
            await super().__call__(scope, receive, send)
        finally:
            # 下游走了时这一格被取消；关掉上游要做完，不随取消中断。正文生成器也明说关掉：停在半路的生成器链留给垃圾回收，
            # trio 会报它没跑完。
            with anyio.CancelScope(shield=True):
                await self._content.aclose()
                await self._close()


def gateway(resolve: Resolve, *, connect_timeout: float = 2.0) -> Starlette:
    """一扇按名字转发的门面：挂在某个前缀下（``Mount("/via", gateway(…))``），``/<名字>/<其余>`` 转给 ``resolve(名字)`` 交回的地址。

    每个请求现解析一次名字，不缓存地址：主人换了、kernel 重启后重新登记，下一个请求就到新地址。名字是前缀后面的第一段原始
    路径，百分号解码以后交给 ``resolve``：名字里的斜线写成 ``%2F``，留在这一段里。名字以外的原始路径、查询、请求头（逐跳的头与
    ``Host`` 除外）与请求体原样转过去，不先解码再编码；回答的状态、头与正文一段段原样转回，观察的长流来一段转一段。下游走了，
    为这次请求开的上游连接跟着关。署名在查询串与命令信封里，随请求原样过去。

    * 只有名字、没有结尾斜线时，``307`` 补成带斜线的（名字照原样的编码）：检查器以相对路径取旁边的资源，相对路径要落在名字之下。
    * 名字不在（``resolve`` 交回 ``None``）：``404``，说出这个名字不在。
    * 那个地址连不上：在 ``connect_timeout`` 秒内放弃，``502``，说出名字与地址。同一台机器上连得上的回环连接几毫秒就连上了，
      连不上的可能一直挂到时限（WSL 里从没人听过的回环端口），所以这个时限要短。

    每个请求用自己的一份连接，回答结束（或下游走了）时关掉：门面常挂在别人的应用之下，那里不跑它的 lifespan，留一个跨请求
    的连接池就没有人收；同一台机器上新开一条回环连接不到一毫秒。连接不读环境里的代理、不跟随重定向、不攒 cookie：转过去的
    就是那一个请求。

    :param resolve: 名字 → 此刻的地址（门的根，例如 ``http://127.0.0.1:41873``），名字不在时交回 ``None``。由应用给出，
        常见的是读自己登记处此刻的快照。
    :param connect_timeout: 连上那扇门最多等几秒。
    :returns: 一个 Starlette 应用，挂在应用自己装配的某个前缀下。
    """

    async def forward(request: Request) -> Response:
        name, rest = _split(request.scope)
        if not name or rest is None:
            return _not_forwarded(request, name)
        base = await resolve(name)
        if base is None:
            return PlainTextResponse(f"没有叫“{name}”的门", status_code=404)
        outgoing = _outgoing(request, base, rest, connect_timeout)
        transport = httpx.AsyncHTTPTransport(retries=0)
        try:
            incoming = await transport.handle_async_request(outgoing)
        except httpx.TransportError as error:
            await transport.aclose()
            return PlainTextResponse(f"“{name}”的门 {base} 连不上：{type(error).__name__} {error}".rstrip(), status_code=502)
        except BaseException:
            with anyio.CancelScope(shield=True):
                await transport.aclose()
            raise

        async def relayed() -> AsyncGenerator[bytes]:
            try:
                # httpx 把 aiter_raw 注解成 AsyncIterator，交回的是异步生成器：要关掉它，生成器链才不停在半路。
                async with aclosing(cast("AsyncGenerator[bytes]", incoming.aiter_raw())) as chunks:
                    async for chunk in chunks:
                        yield chunk
            except httpx.TransportError as error:
                # 门后面的进程半路走了：就此结束这份回答，下游读到没有结束信号的断流，与直连时断掉是同一个样子。
                logger.debug("gateway: %s (%s) broke off mid-response: %s", name, base, error)

        async def close() -> None:
            await incoming.aclose()
            await transport.aclose()

        response = _Relayed(relayed(), status_code=incoming.status_code, close=close)
        # 原样的头：同名的几条（例如几条 set-cookie）各自保留，不并成一条。
        response.raw_headers = _passed(incoming.headers.raw)
        return response

    # 一条路由接住前缀下的一切：名字与其余由 _split 照原始路径切，不交给按解码后路径匹配的路由参数。
    return Starlette(routes=[Route("/{whole:path}", forward, methods=_METHODS)])
