"""门写下的日志：请求经哪扇门来、门自己拒了什么，MCP 会话对面是谁（:doc:`/explanation/logs`）。"""

import logging
import re

import pytest
from fastmcp import Client
from fastmcp.client.transports import StreamableHttpTransport
from keepers import DaemonFactory
from logbook import requests, written
from mcp.types import Implementation


@pytest.mark.integration
async def test_the_doors_say_which_door_and_what_they_refused_themselves(daemon: DaemonFactory, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO)
    async with daemon(mcp=True) as hosted:
        await hosted.kernel()
        caplog.clear()
        async with hosted.http() as http:
            assert (await http.post("/kernels/nope/cell", json={"source": "1"})).status_code == 404
            assert (await http.post("/kernels/1/cell", json={"source": "1"})).status_code == 200
        async with Client(StreamableHttpTransport(hosted.mcp), timeout=60) as session:
            assert (await session.call_tool("look", {"source": "1"}, raise_on_error=False)).is_error
            assert (await session.call_tool("cell", {"source": "%%loommux --done-within\n1"}, raise_on_error=False)).is_error
            await session.call_tool("use", {"kernel": "1"})
            await session.call_tool("look", {"source": "1"})
    seen = [(name, fields.get("door"), fields.get("kernel"), fields["outcome"], fields.get("reason")) for name, fields in requests(caplog)]
    assert seen == [
        ("cell.request", "route", "nope", "refused", "missing"),
        ("cell.request", "route", "1", "reached", None),
        ("look.request", "mcp", None, "refused", "no_default"),
        ("cell.request", "mcp", None, "refused", "header_syntax"),
        ("look.request", "mcp", "1", "reached", None),
    ]
    sessions = [(name, fields) for name, fields in written(caplog) if name.startswith("mcp.")]
    [(opened, first), (chosen, default)] = sessions
    assert (opened, chosen, default) == (
        "mcp.session.opened",
        "mcp.default",
        {"kernel": "1", "door": "mcp", "session": first["session"]},
    )


_DISCOVER = {
    "jsonrpc": "2.0",
    "id": 0,
    "method": "server/discover",
    "params": {
        "_meta": {
            "io.modelcontextprotocol/protocolVersion": "2026-07-28",
            "io.modelcontextprotocol/clientInfo": {"name": "newcomer", "version": "9.1"},
            "io.modelcontextprotocol/clientCapabilities": {},
        }
    },
}


def _initialize(**params: object) -> dict[str, object]:
    return {"jsonrpc": "2.0", "id": 0, "method": "initialize", "params": {"protocolVersion": "2025-06-18", "capabilities": {}, **params}}


@pytest.mark.integration
async def test_the_mcp_door_writes_who_opened_a_session_and_who_tried_another_protocol(
    daemon: DaemonFactory, caplog: pytest.LogCaptureFixture
) -> None:
    """loommux#035：会话对面是哪家客户端，以及它有没有先以新协议问过（:doc:`/explanation/logs` 的“对面是哪家客户端”）。"""

    caplog.set_level(logging.INFO)
    headers = {"accept": "application/json, text/event-stream", "content-type": "application/json"}
    async with daemon(mcp=True) as hosted, hosted.http(headers=headers) as http:
        mcp = hosted.mcp
        # 同一个进程里的两个客户端各是各的；一个工具都没调也记得到。
        named = [Implementation(name=name, version=version) for name, version in (("first", "1.0"), ("second", "2.0"))]
        async with (
            Client(StreamableHttpTransport(mcp), client_info=named[0], timeout=30) as first,
            Client(StreamableHttpTransport(mcp), client_info=named[1], timeout=30) as second,
        ):
            assert await first.ping() and await second.ping()
        # 以新协议问：被拒的回应也带着会话号，不算会话开始。
        tried = await http.post(mcp, json=_DISCOVER, headers={"mcp-protocol-version": "2026-07-28", "mcp-method": "server/discover"})
        assert tried.status_code == 400 and "mcp-session-id" in tried.headers
        # 没报名字：mcp 1.30 照样发会话号，记空。
        unnamed = await http.post(mcp, json=_initialize())
        assert unnamed.status_code == 200
        # 读不出的、形状不对的：门照它原来的样子回答，什么都不记。
        for body in (b"{not json", b"[1, 2]", b'{"method": "initialize", "params": 3}'):
            assert (await http.post(mcp, content=body)).status_code == 400, body
        # 没见过 initialize 的会话号（守护者重启以前的）：照旧开一条，不知道对面是谁。
        await http.get(mcp, headers={"mcp-session-id": "from-before"})
    seen = [(name, fields) for name, fields in written(caplog) if name.startswith("mcp.")]
    told = [(name, fields["client"], fields["version"], fields["protocol"]) for name, fields in seen]
    assert [entry[:3] for entry in told[:2]] == [("mcp.session.opened", "first", "1.0"), ("mcp.session.opened", "second", "2.0")]
    # 会话说的是哪一版由客户端库定，这里只要它写下了。
    assert all(re.fullmatch(r"\d{4}-\d\d-\d\d", str(entry[3])) for entry in told[:2]), told
    assert told[2:] == [
        ("mcp.protocol_tried", "newcomer", "9.1", "2026-07-28"),
        ("mcp.session.opened", None, None, "2025-06-18"),
        ("mcp.session.opened", None, None, None),
    ]
    keys = [fields["session"] for name, fields in seen if name == "mcp.session.opened"]
    assert keys[2:] == [unnamed.headers["mcp-session-id"], "from-before"] and len(set(keys)) == 4, keys
