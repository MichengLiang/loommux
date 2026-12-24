"""会话：每个 MCP 会话的默认与它此刻开着的流；流开着又有默认，就替它按住那一台。

会话开始时记下对面是哪家客户端，以及它有没有先以新协议问过（:ref:`对面是哪家客户端`）。
"""

from __future__ import annotations

import json
import logging
import time
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

import anyio
from anyio.abc import TaskGroup
from fastmcp.server.dependencies import get_http_request
from hypermorph import ObjectNotFoundError, Runtime
from mcp.server.streamable_http_manager import DEFAULT_SESSION_IDLE_TIMEOUT
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from loommux.contract import logs
from loommux.door.attendance import attending, until_gone
from loommux.keeper.housekeeping.hosts import host_at

SESSION_HEADER = "mcp-session-id"
# 这一条请求完了没有（anyio.Event），由 ObserveSessions 放在它的 scope 上：工具在会话自己的任务里跑，断开取消不到它，凭这个认出是哪一条断了。
_OVER = "loommux.request_over"
_log = logging.getLogger(__name__)


@dataclass(frozen=True)
class _Peer:
    """对面自报的名字、版本与它要说的那一版协议；没报的为 None。只进日志，不据它行事。"""

    client: str | None = None
    version: str | None = None
    protocol: str | None = None


@dataclass
class _Session:
    """门为一个 MCP 会话记的东西，钥匙是请求头 ``Mcp-Session-Id``。"""

    # 那把钥匙本身：日志里 mcp.* 那几条凭它串起一个会话。
    key: str = ""
    # 默认那台的号。号不再发给别人，那一台回收以后默认不会落到另一台上（:ref:`MCP 那扇门：管自己的 kernel，会话记得默认`）。
    default: str | None = None
    # 这个会话此刻开着几条 GET 流、有几个请求在跑；都是 0 满 30 分钟，MCP 的会话管理丢掉它，门里这一条随之删。
    streams: int = 0
    requests: int = 0
    # 对面的宿主进程：开流的那一刻凭对端地址认出，按住时一起报给在场簿；认不出时为 None。
    host: int | None = None
    quiet_since: float = field(default_factory=time.monotonic)
    # 此刻替它按住的那一台，与结束这次按住的取消域。按住的那一台不在了，任务自己结束，这一项留着，免得流重开时再按。
    holding: tuple[str, anyio.CancelScope] | None = None


class Sessions:
    """门为各个 MCP 会话记的东西，与照流的开合摆正按住。``tasks``、``runtime`` 只在门服务期间有。"""

    def __init__(self) -> None:
        self.tasks: TaskGroup | None = None
        self.runtime: Runtime | None = None
        self._sessions: dict[str, _Session] = {}

    def clear(self) -> None:
        self._sessions.clear()
        self.runtime = self.tasks = None

    def session(self, key: str, peer: _Peer | None = None) -> _Session:
        """这个会话记的东西，第一次见到时开一条；``peer`` 是对面自报的，只有看见 ``initialize`` 的那一处说得出。"""

        if key not in self._sessions:
            peer = peer or _Peer()
            logs.event(_log, "mcp.session.opened", session=key, client=peer.client, version=peer.version, protocol=peer.protocol)
        return self._sessions.setdefault(key, _Session(key=key))

    def caller(self) -> _Session | None:
        """这次工具调用所在的会话；不是经 HTTP 来的、没有会话 ID 时为 None。"""

        try:
            key = get_http_request().headers.get(SESSION_HEADER)
        except RuntimeError:
            return None
        return None if not key else self.session(key)

    def settle(self, session: _Session) -> None:
        """按此刻的流与默认摆正这个会话的按住：流开着、有默认就按住默认的那一台；换了默认松开旧的、按住新的；流都合上就松开。"""

        wanted = session.default if session.streams and session.default is not None else None
        if session.holding is not None:
            if session.holding[0] == wanted:
                return
            session.holding[1].cancel()
            session.holding = None
        if wanted is None or self.tasks is None or self.runtime is None:
            return
        scope = anyio.CancelScope()
        session.holding = (wanted, scope)
        self.tasks.start_soon(_hold, self.runtime, wanted, session.host, scope)

    async def forget_idle(self) -> None:
        """照 MCP 的会话管理丢掉会话的条件删门里的那一条：既没有请求在跑、也没有流开着，满 30 分钟。"""

        while True:
            await anyio.sleep(60)
            now = time.monotonic()
            for key, session in list(self._sessions.items()):
                if session.requests == 0 and now - session.quiet_since >= DEFAULT_SESSION_IDLE_TIMEOUT:
                    del self._sessions[key]
                    # MCP 没有显式的结束会话的钩子：门在它空闲满 30 分钟、会话管理丢掉它以后才删这一条。
                    logs.event(_log, "mcp.session.forgotten", session=key, idle=round(now - session.quiet_since))


async def caller_gone() -> None:
    """等到调这次工具的人断开。工具还没交回答复，它那一条请求就完了，只能是连接断了；不是经 HTTP 来的，没有连接可断，一直等着。

    客户端自己不等了，却既不断开、也不发取消通知的，这里看不出来（:ref:`MCP 那扇门：管自己的 kernel，会话记得默认::边界`）。
    """

    try:
        over: anyio.Event | None = get_http_request().scope.get(_OVER)
    except RuntimeError:
        over = None
    await (anyio.sleep_forever() if over is None else over.wait())


async def _hold(runtime: Runtime, target: str, host: int | None, scope: anyio.CancelScope) -> None:
    """替一个会话按住默认的那一台，直到被取消（流合上、换了默认、守护者收尾）或那一台结束。"""

    with scope:
        try:
            runtime.describe(target)
        except ObjectNotFoundError:
            return
        async with attending(runtime, target, host):
            await until_gone(runtime, target)


class ObserveSessions:
    """ASGI 那一层看每个请求：会话的请求与流，以及客户端开口的那一个。

    带会话 ID 的：数在跑的请求，每一条完了就说一声（:func:`caller_gone`）；``GET`` 回应以 200 与 ``text/event-stream`` 开始算一条流开，
    结束算合。还没有会话 ID 的 ``POST`` 是客户端在开口，看它是谁、要说哪一版协议。

    只依赖 MCP 规范（loommux 0.4 的 ``mcp/stream_presence.py`` 也这样看）。被拒的 ``GET``（不认得的会话、第二条并发的流）到不了
    200，不算。
    """

    def __init__(self, app: ASGIApp, sessions: Sessions) -> None:
        self.app = app
        self.sessions = sessions

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        key = _session_key(scope)
        if key is None:
            if scope["type"] == "http" and scope["method"] == "POST":
                await self._first_words(scope, receive, send)
            else:
                await self.app(scope, receive, send)
            return
        session = self.sessions.session(key)
        session.requests += 1
        scope[_OVER] = over = anyio.Event()
        opened = False

        async def observed(message: Message) -> None:
            nonlocal opened
            if scope["method"] == "GET" and not opened and _opens_event_stream(message):
                # 先认人，再算流开：按住从第一刻起就说得出是谁。认人要等几毫秒，对面可能正好在这时断开，所以 opened 与流数在它之后
                # 一起改：先记下 opened，收尾就会减掉一条没加过的流，这个会话从此少算一条，再开流也不按住。
                session.host = await host_at(scope.get("client"), scope.get("server"))
                opened = True
                session.streams += 1
                self.sessions.settle(session)
            await send(message)

        try:
            await self.app(scope, receive, observed)
        finally:
            over.set()
            session.requests -= 1
            session.quiet_since = time.monotonic()
            if opened:
                session.streams -= 1
                self.sessions.settle(session)

    async def _first_words(self, scope: Scope, receive: Receive, send: Send) -> None:
        """转交客户端开口的那一个请求，请求体留一份；回应开始时记下它是谁（:ref:`对面是哪家客户端`）。"""

        body = bytearray()

        async def kept() -> Message:
            message = await receive()
            if message["type"] == "http.request":
                body.extend(message.get("body", b""))
            return message

        async def observed(message: Message) -> None:
            if message["type"] == "http.response.start":
                self._heard(bytes(body), message)
            await send(message)

        await self.app(scope, kept, observed)

    def _heard(self, body: bytes, response: Message) -> None:
        method, params = _request(body)
        if method == "initialize":
            # 会话号由这个回应发给客户端；没有 200 就没有开成。
            if response["status"] == 200 and (key := _header(response.get("headers", []), SESSION_HEADER)) is not None:
                self.sessions.session(key, _peer(params.get("clientInfo"), params.get("protocolVersion")))
        elif method == "server/discover":
            # mcp 1.30 给这个被拒的请求也发一个会话号，客户端不用它：不算会话开始。
            meta = _mapping(params.get("_meta"))
            peer = _peer(meta.get("io.modelcontextprotocol/clientInfo"), meta.get("io.modelcontextprotocol/protocolVersion"))
            logs.event(_log, "mcp.protocol_tried", client=peer.client, version=peer.version, protocol=peer.protocol)


def _session_key(scope: Scope) -> str | None:
    if scope["type"] != "http":
        return None
    return _header(scope["headers"], SESSION_HEADER)


def _header(headers: Iterable[tuple[bytes, bytes]], wanted: str) -> str | None:
    for name, value in headers:
        if name == wanted.encode():
            return value.decode("latin-1") or None
    return None


def _request(body: bytes) -> tuple[object, Mapping[str, Any]]:
    """请求体的方法与参数；读不出的当作什么都没说：答它、拒它是 MCP 那一层的事。"""

    try:
        request = _mapping(json.loads(body))
    except (ValueError, RecursionError):
        return None, {}
    return request.get("method"), _mapping(request.get("params"))


def _mapping(value: object) -> Mapping[str, Any]:
    return value if isinstance(value, dict) else {}


def _peer(info: object, protocol: object) -> _Peer:
    told = _mapping(info)
    return _Peer(_text(told.get("name")), _text(told.get("version")), _text(protocol))


def _text(value: object) -> str | None:
    return value if isinstance(value, str) else None


def _opens_event_stream(message: Message) -> bool:
    if message["type"] != "http.response.start" or message["status"] != 200:
        return False
    return any(
        name == b"content-type" and value.split(b";")[0].strip() == b"text/event-stream" for name, value in message.get("headers", [])
    )
