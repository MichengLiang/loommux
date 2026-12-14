"""日志：事件只有目录里的一份说法，一条记录两种写法，没有调用方的崩溃不悄悄消失。

终端上人读的一行与 JSON 一行是同一条记录；线程、事件循环与入口接住的崩溃写成 ``crash``；守护进程的终端上，依赖库的话与
loommux 的事件同一个格式、只出一遍（:doc:`/explanation/logs`）。
"""

import asyncio
import json
import logging
import re
import signal
import subprocess
import sys
import threading
from datetime import datetime
from pathlib import Path

import anyio
import httpx
import pytest
from anyio.abc import ByteReceiveStream
from anyio.streams.buffered import BufferedByteReceiveStream
from configs import config_dir
from fastmcp import Client
from fastmcp.client.transports import StreamableHttpTransport
from keepers import DaemonFactory
from logbook import records, requests, written
from mcp.types import Implementation

from loommux import serving


def test_a_crashed_thread_is_written_as_crash(caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(threading, "excepthook", serving._thread_crashed)

    def boom() -> None:
        raise ValueError("线程里崩了")

    with caplog.at_level(logging.INFO):
        thread = threading.Thread(target=boom, name="loommux probe")
        thread.start()
        thread.join()
    [record] = records(caplog, "crash")
    assert (record.event, record.fields, record.levelno) == ("crash", {"where": "线程 loommux probe"}, logging.ERROR)  # pyright: ignore[reportAttributeAccessIssue]
    assert record.exc_info is not None and isinstance(record.exc_info[1], ValueError)


def test_an_unretrieved_task_exception_is_written_as_crash_with_the_task_name(caplog: pytest.LogCaptureFixture) -> None:
    async def failing() -> None:
        raise ValueError("没人取的结果")

    async def main() -> None:
        loop = asyncio.get_running_loop()
        loop.set_exception_handler(serving._loop_crashed)
        task = loop.create_task(failing(), name="kernel 7")
        await asyncio.sleep(0)
        loop.call_exception_handler({"message": "Task exception was never retrieved", "exception": task.exception(), "task": task})

    with caplog.at_level(logging.INFO):
        asyncio.run(main())
    [record] = records(caplog, "crash")
    assert record.fields == {"where": "Task exception was never retrieved（任务 kernel 7）"}  # pyright: ignore[reportAttributeAccessIssue]


@pytest.mark.integration
def test_the_entry_writes_what_escapes_the_daemon_as_crash(caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch) -> None:
    # 只看入口：终端出口与钩子是进程级的，不装进测试进程。
    monkeypatch.setattr(serving, "configure_logging", lambda *_args: None)

    def escaped(*_args: object, **_kwargs: object) -> None:
        raise ExceptionGroup("守护者的任务组", [RuntimeError("读者出错")])

    monkeypatch.setattr(serving.anyio, "run", escaped)
    with caplog.at_level(logging.INFO):
        assert serving.serve(port=0) == 1
    crashed = records(caplog, "crash")
    assert [record.fields for record in crashed] == [{"where": "守护进程"}]  # pyright: ignore[reportAttributeAccessIssue]


async def _answered(address: str) -> None:
    # 答过一次请求才发 SIGINT：服务开始以前按下的 Ctrl+C 以 130 退出，终端上就没有服务期间的那几行。回环直连，不读环境里的代理。
    async with httpx.AsyncClient(trust_env=False) as http:
        assert (await http.get(f"{address}/inspector/")).status_code == 200


async def _all(stream: ByteReceiveStream) -> str:
    return b"".join([chunk async for chunk in stream]).decode()


@pytest.mark.integration
async def test_the_daemon_terminal_has_one_format_and_says_each_thing_once(tmp_path: Path) -> None:
    command = [sys.executable, "-m", "loommux", "serve", "--config", str(config_dir(tmp_path)), "--announce"]
    async with await anyio.open_process(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as server:
        assert server.stdout is not None and server.stderr is not None
        try:
            with anyio.fail_after(30):
                address = (await BufferedByteReceiveStream(server.stdout).receive_until(b"\n", 200)).decode()
                await _answered(address)
        finally:
            server.send_signal(signal.SIGINT)
            with anyio.fail_after(30):
                code = await server.wait()
                errors = await _all(server.stderr)
    assert code == 0, errors
    lines = [line for line in errors.splitlines() if line]
    # 每一行都是同一个格式：时间、级别、进程，再是事件名。
    for line in lines:
        assert re.match(r"\d\d:\d\d:\d\d\.\d{3} (DEBUG|INFO|WARNING|ERROR)\s+守护者 ", line), line
    assert any(re.search(rf"daemon\.listening\s+开始听  url={re.escape(address)} level=info$", line) for line in lines), errors
    # Anycorn 的话交给根上这一个出口，只出一遍。
    running = [line for line in lines if "logger=anycorn.error" in line and "Running on" in line]
    assert len(running) == 1, errors


@pytest.mark.integration
async def test_the_log_level_setting_sets_where_the_terminal_starts(tmp_path: Path) -> None:
    command = [sys.executable, "-m", "loommux", "serve", "--config", str(config_dir(tmp_path, log_level="warning")), "--announce"]
    async with await anyio.open_process(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as server:
        assert server.stdout is not None and server.stderr is not None
        try:
            with anyio.fail_after(30):
                await _answered((await BufferedByteReceiveStream(server.stdout).receive_until(b"\n", 200)).decode())
        finally:
            server.send_signal(signal.SIGINT)
            with anyio.fail_after(30):
                code = await server.wait()
                errors = await _all(server.stderr)
    assert code == 0
    assert "daemon.listening" not in errors and "Running on" not in errors, errors


@pytest.mark.integration
async def test_the_file_keeps_info_as_json_lines_while_the_terminal_says_less(tmp_path: Path) -> None:
    # 文件出口从 INFO 记起，与终端的级别无关：复盘要的里程碑在这一层（:doc:`/explanation/config` 的“日志落盘”）。
    home = config_dir(tmp_path, log_level="warning", log_dir="logs")
    command = [sys.executable, "-m", "loommux", "serve", "--config", str(home), "--announce"]
    async with await anyio.open_process(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as server:
        assert server.stdout is not None and server.stderr is not None
        try:
            with anyio.fail_after(30):
                address = (await BufferedByteReceiveStream(server.stdout).receive_until(b"\n", 200)).decode()
                await _answered(address)
        finally:
            server.send_signal(signal.SIGINT)
            with anyio.fail_after(30):
                code = await server.wait()
                errors = await _all(server.stderr)
    assert code == 0 and "daemon.listening" not in errors, errors
    lines = [json.loads(line) for line in (home / "logs" / "daemon.jsonl").read_text(encoding="utf-8").splitlines()]
    by_event = {line["event"]: line for line in lines}
    assert by_event["daemon.config"]["fields"] == {"directory": str(home), "how": "named"}, lines
    assert by_event["daemon.listening"]["fields"]["url"] == address and by_event["daemon.listening"]["level"] == "INFO", lines
    assert "daemon.stopped" in by_event, lines
    # 号只在守护者的这一次里唯一：文件里的每一条说出是哪一次（这一次守护进程起来的时刻），复盘按它与号分组；终端只属于这一次，不印它。
    assert len({line["daemon"] for line in lines}) == 1 and datetime.fromisoformat(lines[0]["daemon"]).tzinfo is not None, lines


@pytest.mark.integration
async def test_the_mcp_library_does_not_fill_the_log(tmp_path: Path) -> None:
    # MCP 库每次调用一行 INFO，正常关会话还以 ERROR 报一段 ClosedResourceError（mcp 1.30.0，python-sdk#3833）：会话与调用
    # loommux 自己记了，库的这些不进出口（:doc:`/explanation/logs` 的“两种进程，汇成一条流”）。
    command = [sys.executable, "-m", "loommux", "serve", "--config", str(config_dir(tmp_path)), "--announce"]
    async with await anyio.open_process(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as server:
        assert server.stdout is not None and server.stderr is not None
        try:
            with anyio.fail_after(30):
                address = (await BufferedByteReceiveStream(server.stdout).receive_until(b"\n", 200)).decode()
                async with Client(StreamableHttpTransport(f"{address}/mcp/"), timeout=30) as session:
                    await session.call_tool("use", {})
                # 关会话的 DELETE 已经答完；那条 ERROR 若要打，就在这之后。
                await _answered(address)
        finally:
            server.send_signal(signal.SIGINT)
            with anyio.fail_after(30):
                code = await server.wait()
                errors = await _all(server.stderr)
    assert code == 0, errors
    assert "mcp.session.opened" in errors, errors
    assert "logger=mcp." not in errors and "standalone SSE writer" not in errors and "Traceback" not in errors, errors


@pytest.mark.integration
async def test_sigusr1_prints_every_thread_and_the_daemon_goes_on(tmp_path: Path) -> None:
    # 卡住的守护进程从它的栈查起：kill -USR1 由 faulthandler 在 C 层打出所有线程的栈到 stderr，不经 logging，进程照常跑。
    command = [sys.executable, "-m", "loommux", "serve", "--config", str(config_dir(tmp_path)), "--announce"]
    async with await anyio.open_process(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as server:
        assert server.stdout is not None and server.stderr is not None
        try:
            with anyio.fail_after(30):
                address = (await BufferedByteReceiveStream(server.stdout).receive_until(b"\n", 200)).decode()
                await _answered(address)
                server.send_signal(signal.SIGUSR1)
                await _answered(address)
        finally:
            server.send_signal(signal.SIGINT)
            with anyio.fail_after(30):
                code = await server.wait()
                errors = await _all(server.stderr)
    assert code == 0, errors
    assert "Current thread 0x" in errors and "(most recent call first)" in errors, errors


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
            assert (await session.call_tool("cell", {"source": "%%loommux --wait\n1"}, raise_on_error=False)).is_error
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
