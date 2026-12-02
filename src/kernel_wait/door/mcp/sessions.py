"""会话：每个 MCP 会话的默认与它此刻开着的流；流开着又有默认，就替它按住那一台。"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field

import anyio
from anyio.abc import TaskGroup
from fastmcp.server.dependencies import get_http_request
from hypermorph import ObjectLife, ObjectNotFoundError, Runtime
from mcp.server.streamable_http_manager import DEFAULT_SESSION_IDLE_TIMEOUT
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from kernel_wait.contract import logs
from kernel_wait.door.attendance import attending, until_gone

SESSION_HEADER = "mcp-session-id"
_log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Default:
    """会话的默认：名字与那一生。同名重开的新一台不是它（:ref:`MCP 那扇门：管自己的 kernel，会话记得默认`）。"""

    name: str
    # 打开着的对象总有一生；描述的类型为类与还没提交的打开留着 None。
    life: ObjectLife | None


@dataclass
class _Session:
    """门为一个 MCP 会话记的东西，钥匙是请求头 ``Mcp-Session-Id``。"""

    # 那把钥匙本身：日志里 mcp.* 那几条凭它串起一个会话。
    key: str = ""
    default: Default | None = None
    # 这个会话此刻开着几条 GET 流、有几个请求在跑；都是 0 满 30 分钟，MCP 的会话管理丢掉它，门里这一条随之删。
    streams: int = 0
    requests: int = 0
    quiet_since: float = field(default_factory=time.monotonic)
    # 此刻替它按住的那一台，与结束这次按住的取消域。按住的那一台不在了，任务自己结束，这一项留着，免得流重开时再按。
    holding: tuple[Default, anyio.CancelScope] | None = None


class Sessions:
    """门为各个 MCP 会话记的东西，与照流的开合摆正按住。``tasks``、``runtime`` 只在门服务期间有。"""

    def __init__(self) -> None:
        self.tasks: TaskGroup | None = None
        self.runtime: Runtime | None = None
        self._sessions: dict[str, _Session] = {}

    def clear(self) -> None:
        self._sessions.clear()
        self.runtime = self.tasks = None

    def session(self, key: str) -> _Session:
        if key not in self._sessions:
            logs.event(_log, "mcp.session.opened", session=key)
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
        self.tasks.start_soon(_hold, self.runtime, wanted, scope)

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


async def _hold(runtime: Runtime, target: Default, scope: anyio.CancelScope) -> None:
    """替一个会话按住默认的那一台，直到被取消（流合上、换了默认、守护者收尾）或那一台结束。"""

    with scope:
        try:
            # 默认的那一台已经不是这一生（回收了、同名又开了一台）：不按别人的那一台。
            if runtime.describe(target.name).life != target.life:
                return
        except ObjectNotFoundError:
            return
        async with attending(runtime, target.name):
            await until_gone(runtime, target.name)


class ObserveSessions:
    """ASGI 那一层看每个带会话 ID 的请求：数在跑的请求；``GET`` 回应以 200 与 ``text/event-stream`` 开始算一条流开，结束算合。

    只依赖 MCP 规范（loommux 的 ``mcp/stream_presence.py`` 也这样看）。被拒的 ``GET``（不认得的会话、第二条并发的流）到不了
    200，不算。
    """

    def __init__(self, app: ASGIApp, sessions: Sessions) -> None:
        self.app = app
        self.sessions = sessions

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        key = _session_key(scope)
        if key is None:
            await self.app(scope, receive, send)
            return
        session = self.sessions.session(key)
        session.requests += 1
        opened = False

        async def observed(message: Message) -> None:
            nonlocal opened
            if scope["method"] == "GET" and not opened and _opens_event_stream(message):
                opened = True
                session.streams += 1
                self.sessions.settle(session)
            await send(message)

        try:
            await self.app(scope, receive, observed)
        finally:
            session.requests -= 1
            session.quiet_since = time.monotonic()
            if opened:
                session.streams -= 1
                self.sessions.settle(session)


def _session_key(scope: Scope) -> str | None:
    if scope["type"] != "http":
        return None
    for name, value in scope["headers"]:
        if name == SESSION_HEADER.encode():
            return value.decode("latin-1") or None
    return None


def _opens_event_stream(message: Message) -> bool:
    if message["type"] != "http.response.start" or message["status"] != 200:
        return False
    return any(
        name == b"content-type" and value.split(b";")[0].strip() == b"text/event-stream" for name, value in message.get("headers", [])
    )
