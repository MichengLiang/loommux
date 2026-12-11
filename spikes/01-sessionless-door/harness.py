"""无会话的门：探针服务器、vidaimock 剧本与隔离的 Claude Code。

探针服务器在一个端口上答三条路：``/mcp`` 是 postcard 的 MCP 端点（只说 2026-07-28），``/hook`` 收 Claude Code 的 ``http`` 钩子，
``/bash`` 收 Claude Code 的 Bash 工具里 curl 过来的请求。每个请求进来的那一刻，凭 ASGI 的 ``scope["client"]`` 里的对端端口
问操作系统是哪个进程连的，记下它的整条祖先链：一次性的客户端连上、问完、断开太快，事后轮询抓不到（REPORT 的 E2），只能在
请求进来时认。

vidaimock 只按请求路径选模板、自己不记状态，这一轮做什么由模板从请求体推出：提示词里的记号决定剧本（写法照 postcard 的
``server/tests/support/claude_code.py``）。
"""

from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import anyio
import psutil
from postcard.server import Call, Server
from starlette.types import Message, Receive, Send

SERVER = "spike"
# 与 postcard 的 server.app 同一个形状：scope 是 uvicorn 交来的 dict。
type ASGIApp = Callable[[dict[str, Any], Receive, Send], Awaitable[None]]
LATENCY_MS = 1500
_KEY = "sk-ant-mock-" + "0" * 30

MCP_CALL, BASH, SUBAGENT, CHILD, LONG = "【数】", "【壳】", "【分】", "【子】", "【等】"


# ---- 谁连的我 ---------------------------------------------------------------------------------------------------------------


def process_of(peer_port: int, local_port: int) -> int | None:
    """本机上占着这条连接客户端那一头的进程；查不到（不在本机、权限、已经断开）为 None。"""

    for connection in psutil.net_connections(kind="tcp"):
        if connection.laddr and connection.raddr and connection.laddr.port == peer_port and connection.raddr.port == local_port:
            return connection.pid
    return None


def ancestry(pid: int | None) -> list[dict[str, Any]]:
    """从这个进程往上到 init 的每一层：pid、名字、启动时间与命令行的开头。"""

    chain: list[dict[str, Any]] = []
    try:
        process = psutil.Process(pid) if pid else None
        while process is not None and process.pid > 1:
            chain.append(
                {"pid": process.pid, "name": process.name(), "started": process.create_time(), "cmd": " ".join(process.cmdline())[:160]}
            )
            process = process.parent()
    except psutil.Error as error:
        chain.append({"error": type(error).__name__})
    return chain


# ---- 探针服务器 -------------------------------------------------------------------------------------------------------------


@dataclass
class Seen:
    """服务器这一侧记下的：每个请求一条，按到达的先后；``until`` 等到某一条到了为止。"""

    records: list[dict[str, Any]]
    started: float
    _arrived: anyio.Event = field(default_factory=anyio.Event)

    def add(self, **record: object) -> None:
        self.records.append({"t": round(time.monotonic() - self.started, 3), **record})
        self._arrived.set()
        self._arrived = anyio.Event()

    async def until(self, predicate: Callable[[dict[str, Any]], bool], since: int = 0) -> None:
        while not any(predicate(record) for record in self.records[since:]):
            await self._arrived.wait()


async def _body(receive: Receive) -> tuple[bytes, list[Message]]:
    body, messages = b"", []
    while True:
        message = await receive()
        messages.append(message)
        body += message.get("body", b"")
        if message["type"] != "http.request" or not message.get("more_body"):
            return body, messages


def _who(scope: dict[str, Any]) -> dict[str, Any]:
    """这次请求的对端：地址、本机上占着它的进程与祖先链、请求头。"""
    peer_host, peer_port = scope["client"]
    pid = process_of(peer_port, scope["server"][1])
    headers = {key.decode(): value.decode(errors="replace") for key, value in scope["headers"]}
    return {"peer": [peer_host, peer_port], "pid": pid, "chain": ancestry(pid), "headers": headers}


async def _mcp(seen: Seen, mcp_app: ASGIApp, scope: dict[str, Any], receive: Receive, send: Send, who: dict[str, Any]) -> None:
    body, messages = await _body(receive)
    payload = json.loads(body) if body else {}
    seen.add(kind="mcp", method=payload.get("method"), meta=(payload.get("params") or {}).get("_meta"), **who)
    replay = iter(messages)

    async def again() -> Message:
        return next(replay, None) or await receive()

    await mcp_app(scope, again, send)


async def _plain(seen: Seen, scope: dict[str, Any], receive: Receive, send: Send, who: dict[str, Any]) -> None:
    body, _ = await _body(receive)
    try:
        payload: object = json.loads(body) if body else None
    except ValueError:
        payload = body.decode(errors="replace")
    seen.add(kind=scope["path"].strip("/"), body=payload, **who)
    await send({"type": "http.response.start", "status": 200, "headers": [(b"content-type", b"application/json")]})
    await send({"type": "http.response.body", "body": b"{}"})


def build(seen: Seen) -> tuple[Server, ASGIApp]:
    """探针服务器：postcard 的 MCP 端点与一个 ``probe`` 工具，外加 ``/hook``、``/bash`` 两条只记录的路。"""
    server = Server("spike", "0.1")

    @server.tool
    async def probe(label: str, call: Call, seconds: float = 0) -> str:
        """Record who called, then optionally wait."""
        seen.add(kind="tool", label=label, meta=dict(call.meta))
        try:
            await anyio.sleep(seconds)
        except anyio.get_cancelled_exc_class():
            seen.add(kind="tool-cancelled", label=label)
            raise
        return f"probed {label}"

    mcp_app = server.app

    async def app(scope: dict[str, Any], receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            return
        who = _who(scope)
        if scope["path"].startswith("/mcp"):
            await _mcp(seen, mcp_app, scope, receive, send, who)
        else:
            await _plain(seen, scope, receive, send, who)

    return server, app


# ---- vidaimock 剧本 -----------------------------------------------------------------------------------------------------------

# 一轮请求里已有几个 tool_result；第一条用户消息里的记号定这一轮调哪个工具、带什么参数。Tera 的变量不能跨模板共享，所以四个模板
# 各带一份。
_PRELUDE = """{%- set blob = json.messages | json_encode() -%}
{%- set results = blob | split(pat='"tool_result"') | length - 1 -%}
{%- set first = json.messages | first -%}
{%- set opening = first | json_encode() -%}
{%- set tool = "" -%}{%- set input = "{}" -%}
{%- if opening is containing("MCP_CALL") and results == 0 -%}{%- set tool = "mcp__SERVER__probe" -%}{%- set input = '{"label":"main"}' -%}
{%- elif opening is containing("LONG") and results == 0 -%}{%- set tool = "mcp__SERVER__probe" -%}{%- set input = '{"label":"long","seconds":60}' -%}
{%- elif opening is containing("BASH") and results == 0 -%}{%- set tool = "Bash" -%}{%- set input = '{"command":"curl -s -X POST http://127.0.0.1:PORT/bash","description":"probe"}' -%}
{%- elif opening is containing("SUBAGENT") and results == 0 -%}{%- set tool = "Agent" -%}{%- set input = '{"description":"probe","prompt":"CHILD call the probe tool","subagent_type":"general-purpose"}' -%}
{%- elif opening is containing("CHILD") and results == 0 -%}{%- set tool = "mcp__SERVER__probe" -%}{%- set input = '{"label":"sub"}' -%}
{%- endif -%}
"""

_TEMPLATES = {
    "message.json.j2": """{"id":"msg_{{ uuid() }}","type":"message","role":"assistant","model":"claude-script",
"content":[{% if tool != "" %}{"type":"tool_use","id":"toolu_{{ uuid() | replace(from="-", to="") }}","name":"{{ tool }}","input":{{ input }}}{% else %}{"type":"text","text":"done"}{% endif %}],
"stop_reason":"{% if tool != "" %}tool_use{% else %}end_turn{% endif %}","stop_sequence":null,"usage":{"input_tokens":1000,"output_tokens":10}}""",
    "stream/start.json.j2": """event: message_start
data: {"type":"message_start","message":{"id":"msg_{{ uuid() }}","type":"message","role":"assistant","content":[],"model":"claude-script","stop_reason":null,"stop_sequence":null,"usage":{"input_tokens":1000,"cache_creation_input_tokens":0,"cache_read_input_tokens":0,"output_tokens":1}}}

event: content_block_start
{% if tool != "" -%}
data: {"type":"content_block_start","index":0,"content_block":{"type":"tool_use","id":"toolu_{{ uuid() | replace(from="-", to="") }}","name":"{{ tool }}","input":{}}}
{%- else -%}
data: {"type":"content_block_start","index":0,"content_block":{"type":"text","text":""}}
{%- endif %}""",
    "stream/delta.json.j2": """event: content_block_delta
{% if tool != "" -%}
data: {"type":"content_block_delta","index":0,"delta":{"type":"input_json_delta","partial_json":{{ input | json_encode() }}}}
{%- else -%}
data: {"type":"content_block_delta","index":0,"delta":{"type":"text_delta","text":"done"}}
{%- endif %}""",
    "stream/stop.json.j2": """event: content_block_stop
data: {"type":"content_block_stop","index":0}

event: message_delta
data: {"type":"message_delta","delta":{"stop_reason":"{% if tool != "" %}tool_use{% else %}end_turn{% endif %}","stop_sequence":null},"usage":{"output_tokens":10}}

event: message_stop
data: {"type":"message_stop"}""",
    "error.json.j2": """{"type":"error","error":{"type":"invalid_request_error","message":"script error"}}""",
}

_PROVIDER = """name: "anthropic"
matcher: "^/v1/messages(/stream)?$"
response_template: "anthropic/message.json.j2"
error_template: "anthropic/error.json.j2"
status_code: "{% if not json.max_tokens %}400{% else %}200{% endif %}"
stream:
  enabled: true
  frame_format: raw
  lifecycle:
    on_start:
      template_path: "anthropic/stream/start.json.j2"
    on_chunk:
      template_path: "anthropic/stream/delta.json.j2"
    on_stop:
      template_path: "anthropic/stream/stop.json.j2"
"""


def write_script(config_dir: Path, probe_port: int) -> None:
    prelude = _PRELUDE
    for name, mark in {"MCP_CALL": MCP_CALL, "LONG": LONG, "BASH": BASH, "SUBAGENT": SUBAGENT, "CHILD": CHILD}.items():
        prelude = prelude.replace(name, mark)
    prelude = prelude.replace("SERVER", SERVER).replace("PORT", str(probe_port))
    (config_dir / "providers").mkdir(parents=True)
    (config_dir / "providers" / "anthropic.yaml").write_text(_PROVIDER, encoding="utf-8")
    for relative, body in _TEMPLATES.items():
        target = config_dir / "templates" / "anthropic" / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(prelude + body, encoding="utf-8")


# ---- 隔离的 Claude Code ------------------------------------------------------------------------------------------------------


def real_claude() -> Path | None:
    """原版的 claude：PATH 最前面的 claude 是工作区的 launch.sh（注入工作区的系统提示与设置），这里要原版。"""
    for directory in os.environ.get("PATH", "").split(os.pathsep):
        candidate = Path(directory) / "claude"
        if candidate.exists() and candidate.resolve().name != "launch.sh":
            return candidate.resolve()
    return None


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def wait_healthy(port: int) -> None:
    import httpx

    deadline = time.monotonic() + 30
    with httpx.Client(trust_env=False, timeout=1) as client:
        while time.monotonic() < deadline:
            try:
                if client.get(f"http://127.0.0.1:{port}/health").status_code == 200:
                    return
            except httpx.TransportError:
                pass
            time.sleep(0.2)
    raise RuntimeError("vidaimock did not come up")


HOOK_EVENTS = ("SessionStart", "SessionEnd", "UserPromptSubmit", "PreToolUse", "PostToolUse", "SubagentStart", "SubagentStop", "Stop")


@dataclass(frozen=True)
class Host:
    config: Path
    work: Path
    launcher: Path
    hook_log: Path

    def command(self, prompt: str, mcp_url: str) -> list[str]:
        config = self.work / "mcp.json"
        config.write_text(json.dumps({"mcpServers": {SERVER: {"type": "http", "url": mcp_url}}}), encoding="utf-8")
        return [
            str(self.launcher),
            "-p",
            prompt,
            "--mcp-config",
            str(config),
            "--strict-mcp-config",
            "--allowedTools",
            f"mcp__{SERVER}__*",
            "Bash",
            "Agent",
            "--output-format",
            "text",
        ]


def make_host(root: Path, real: Path, mock_port: int, probe_port: int) -> Host:
    """一份与用户配置隔开的 Claude Code，配置目录里挂上钩子。

    每个事件两个钩子：一个 http 钩子 POST 到探针的 ``/hook``，一个 command 钩子把事件连同 ``$PPID`` 写进 ``hooks/`` 下一个文件，
    两份互相对证。
    """
    config, work = root / "config", root / "work"
    config.mkdir()
    work.mkdir()
    hook_log = root / "hooks"
    hook_log.mkdir()
    version = subprocess.run([real, "--version"], capture_output=True, text=True, check=True).stdout.split()[0]
    (config / ".claude.json").write_text(
        json.dumps(
            {
                "hasCompletedOnboarding": True,
                "theme": "dark",
                "customApiKeyResponses": {"approved": [_KEY[-20:]], "rejected": []},
                "projects": {str(work): {"hasTrustDialogAccepted": True}},
                "hasSeenAutoDefaultNudge": True,
                "hasResetAutoModeOptInForDefaultOffer": True,
                "hasSeenAutoModeEntryWarning": True,
                "lastReleaseNotesSeen": version,
            }
        ),
        encoding="utf-8",
    )
    # 每个事件写自己的一个文件：几个钩子同时触发时往同一个文件追加，内容会交错。
    record = f'f=$(mktemp {hook_log}/XXXXXXXX.json); {{ printf \'{{"ppid":%s,"event":\' "$PPID"; cat; printf \'}}\'; }} > "$f"'
    hooks = {
        event: [
            {
                "matcher": "*",
                "hooks": [{"type": "http", "url": f"http://127.0.0.1:{probe_port}/hook"}, {"type": "command", "command": record}],
            }
        ]
        for event in HOOK_EVENTS
    }
    (config / "settings.json").write_text(
        json.dumps(
            {
                "permissions": {"defaultMode": "bypassPermissions"},
                "skipDangerousModePermissionPrompt": True,
                "hooks": hooks,
            }
        ),
        encoding="utf-8",
    )
    launcher = root / "claude"
    launcher.write_text(
        "#!/bin/sh\n"
        "unset ALL_PROXY all_proxy HTTP_PROXY HTTPS_PROXY http_proxy https_proxy\n"
        "unset CLAUDE_CODE_PLUGIN_DIRS ANTHROPIC_AUTH_TOKEN CLAUDE_CODE_OAUTH_TOKEN\n"
        f"export CLAUDE_CONFIG_DIR={config} ANTHROPIC_BASE_URL=http://127.0.0.1:{mock_port}\n"
        f"export ANTHROPIC_API_KEY={_KEY}\n"
        "export CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1 DISABLE_AUTOUPDATER=1\n"
        f'exec {real} "$@"\n',
        encoding="utf-8",
    )
    launcher.chmod(0o755)
    return Host(config, work, launcher, hook_log)


def vidaimock() -> str | None:
    return shutil.which("vidaimock")


__all__ = [
    "BASH",
    "CHILD",
    "LONG",
    "MCP_CALL",
    "SUBAGENT",
    "Host",
    "Seen",
    "ancestry",
    "build",
    "free_port",
    "make_host",
    "process_of",
    "real_claude",
    "vidaimock",
    "wait_healthy",
    "write_script",
]
