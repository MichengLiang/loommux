"""日志：事件只有目录里的一份说法，一条记录两种写法，没有调用方的崩溃不悄悄消失。

终端上人读的一行与 JSON 一行是同一条记录；线程、事件循环与入口接住的崩溃写成 ``crash``；守护进程的终端上，依赖库的话与
loommux 的事件同一个格式、只出一遍（:doc:`/explanation/logs`）。
"""

import ast
import asyncio
import contextlib
import contextvars
import json
import logging
import os
import re
import signal
import subprocess
import sys
import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import anyio
import doors
import httpx
import pytest
from anyio.abc import ByteReceiveStream
from anyio.streams.buffered import BufferedByteReceiveStream
from configs import config_dir
from fastmcp import Client
from fastmcp.client.transports import StreamableHttpTransport
from hypermorph import CommandUnavailableError, Runtime
from mcp.types import Implementation

import loommux
from loommux import serving
from loommux.contract import delivery, header, logs, refusals
from loommux.contract.events import CellFinished, CellRunning, Notice, WatchFinished, WatchStarted
from loommux.door.attendance import attending
from loommux.in_kernel import logs as in_kernel_logs
from loommux.keeper.kernel import Kernel

SOURCE = Path(__file__).parents[1] / "src" / "loommux"


def _events() -> list[tuple[Path, int, ast.Call]]:
    found = []
    for path in sorted(SOURCE.rglob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            match node:
                case ast.Call(func=ast.Attribute(value=ast.Name(id="logs"), attr="event")):
                    found.append((path, node.lineno, node))
                case _:
                    pass
    return found


def test_every_event_written_in_the_source_is_in_the_catalog_with_its_fields() -> None:
    calls = _events()
    assert calls, "源码里一处 logs.event 也没有"
    for path, line, call in calls:
        where = f"{path.relative_to(SOURCE)}:{line}"
        match call.args:
            case [_, ast.Constant(value=str(name))]:
                pass
            case _:
                pytest.fail(f"{where}：事件名要写成字面的字符串，测试才扫得到")
        assert name in logs.CATALOG and name != "log", f"{where}：{name} 不在目录里"
        # ** 展开的字段（观察者的请求行）这里看不见，由请求行的测试拿真记录核对。
        written = {keyword.arg for keyword in call.keywords if keyword.arg is not None} - {"error"}
        assert written <= set(logs.CATALOG[name].fields), f"{where}：{name} 的字段 {written - set(logs.CATALOG[name].fields)} 不在目录里"


def test_values_tables_only_name_fields_the_event_has() -> None:
    for entry in logs.CATALOG.values():
        assert set(entry.values) <= set(entry.fields), entry.name
        assert re.fullmatch(r"[a-z_]+(\.[a-z_]+)*", entry.name), entry.name


def test_the_reasons_for_no_lifeline_are_exactly_the_ones_written_or_handed_back() -> None:
    # lifeline 把平台交回的原因原样写成 lifeline.absent 的 why（in_kernel/lifeline.py）：写的是变量，上面那条扫不到它的取值。
    # 取值表要恰好是源码里字面写下的，加上各平台 guard_life 交回的字面量：加一个平台、多一种原因，或哪个原因没人交回了，这里报。
    written = {
        keyword.value.value
        for _, _, call in _events()
        if isinstance(name := call.args[1], ast.Constant) and name.value == "lifeline.absent"
        for keyword in call.keywords
        if keyword.arg == "why" and isinstance(keyword.value, ast.Constant)
    }
    handed: dict[str, str] = {}
    for path in sorted((SOURCE / "platforms").glob("*/in_kernel.py")):
        for function in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(function, ast.FunctionDef) and function.name == "guard_life":
                for node in ast.walk(function):
                    if isinstance(node, ast.Return) and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
                        handed[node.value.value] = str(path.relative_to(SOURCE))
    assert written and handed, "源码里没有写下的原因或平台交回的原因：扫法错了"
    assert set(logs.CATALOG["lifeline.absent"].values["why"]) == written | handed.keys(), handed


def _record(caplog: pytest.LogCaptureFixture) -> logging.LogRecord:
    [record] = caplog.records
    return record


def test_one_record_written_two_ways(caplog: pytest.LogCaptureFixture) -> None:
    logger = logging.getLogger("loommux.test")
    with caplog.at_level(logging.INFO):
        logs.event(logger, "kernel.launched", kernel="7", launch=1, pid=41233, seconds=0.8, parent=None)
    record = _record(caplog)
    assert (record.levelno, record.getMessage()) == (logging.INFO, "拉起")

    line = logs.TerminalFormatter("守护者").format(record)
    assert re.fullmatch(
        r"\d\d:\d\d:\d\d\.\d{3} INFO    守护者\s+kernel\.launched\s+拉起  kernel=7 launch=1 pid=41233 seconds=0\.8", line
    ), line

    written = json.loads(logs.JsonFormatter("kernel 7").format(record))
    # kernel 往守护者交的那一份不带 daemon：守护者读进来以后，由文件出口写上。
    assert "daemon" not in written
    assert written["event"] == "kernel.launched"
    assert written["process"] == "kernel 7"
    assert written["level"] == "INFO"
    assert written["logger"] == "loommux.test"
    # 空的字段终端上不印，JSON 里照实是 null：复盘数“没有父 kernel 的”要它。
    assert written["fields"] == {"kernel": "7", "launch": 1, "pid": 41233, "seconds": 0.8, "parent": None}
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}[+-]\d\d:\d\d", written["time"])


def test_values_with_spaces_stay_one_pair_and_tracebacks_follow(caplog: pytest.LogCaptureFixture) -> None:
    logger = logging.getLogger("loommux.test")
    try:
        raise RuntimeError("起不来")
    except RuntimeError as error:
        with caplog.at_level(logging.INFO):
            logs.event(logger, "crash", where="线程 loommux history", error=error)
    record = _record(caplog)
    first, *trace = logs.TerminalFormatter("守护者").format(record).splitlines()
    assert first.endswith('崩溃  where="线程 loommux history"'), first
    assert trace[0] == "Traceback (most recent call last):" and trace[-1] == "RuntimeError: 起不来"
    assert json.loads(logs.JsonFormatter("守护者").format(record))["traceback"].endswith("RuntimeError: 起不来")


def test_a_mapping_value_is_one_pair_of_compact_json(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.INFO):
        logs.event(
            logging.getLogger("loommux.test"), "recycle.policy", group="undeclared", filter={"idle_minutes": 1, "away_minutes": None}
        )
    line = logs.TerminalFormatter("守护者").format(_record(caplog))
    assert line.endswith('group=undeclared filter={"idle_minutes":1,"away_minutes":null}'), line


def test_a_value_that_would_break_the_pairs_apart_is_quoted(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.INFO):
        logs.event(logging.getLogger("loommux.test"), "kernel.created", cwd="", description="a=b", parent={"在": Path("/w")})
    line = logs.TerminalFormatter("守护者").format(_record(caplog))
    assert line.endswith('申请  cwd="" description="a=b" parent={"在":"/w"}'), line


def test_the_terminal_lines_up_by_the_width_a_reader_sees() -> None:
    # 汉字占两格：进程名是“守护者”还是 kernel 7，事件名都从同一列起。时间是写下它的那一刻。
    record = logging.makeLogRecord({"name": "x", "levelname": "INFO", "msg": "一句话", "event": "daemon.stopping", "fields": {}})
    record.created, record.msecs = datetime(2026, 12, 2, 15, 4, 5).timestamp(), 7.0  # noqa: DTZ001 - 终端上印的是本地时间
    assert logs.TerminalFormatter("守护者").format(record) == "15:04:05.007 INFO    守护者      daemon.stopping     一句话"
    assert logs.TerminalFormatter("kernel 7").format(record) == "15:04:05.007 INFO    kernel 7    daemon.stopping     一句话"
    # 比那一列还长的名字，后面仍隔着一个空格。
    record.event = "kernel.boundary_missing"
    assert logs.TerminalFormatter("kernel 12/34/56").format(record).endswith("kernel 12/34/56 kernel.boundary_missing 一句话")


def test_where_it_happens_comes_first_and_is_taken_from_the_context(caplog: pytest.LogCaptureFixture) -> None:
    # 哪台、第几次拉起、走哪扇门由上下文带着，写的地方不手传；依赖库在这里说的话也带上。
    def work() -> None:
        logs.KERNEL.set("7")
        logs.LAUNCH.set(2)
        logs.DOOR.set("mcp")
        logs.event(logging.getLogger("loommux.test"), "cell.submitted", ticket="cell-1")
        logging.getLogger("hypermorph").warning("库说的话")

    with caplog.at_level(logging.INFO), caplog.filtering(logs.Context()):
        contextvars.copy_context().run(work)
        logs.event(logging.getLogger("loommux.test"), "kernel.launched", pid=1, launch=3, kernel="8")
    ours, library, named = caplog.records
    assert list(ours.fields.items()) == [("kernel", "7"), ("launch", 2), ("door", "mcp"), ("ticket", "cell-1")]  # pyright: ignore[reportAttributeAccessIssue]
    # 记录要经过几个出口，后一个出口可能在别的上下文里：第一次带上的不改。自己的事件已经有字段，不再带一份。
    logs.Context().filter(library)
    assert logs.TerminalFormatter("守护者").format(library).endswith("库说的话  logger=hypermorph kernel=7 launch=2 door=mcp")
    assert not hasattr(ours, "context")
    assert list(named.fields) == ["kernel", "launch", "pid"]  # pyright: ignore[reportAttributeAccessIssue]


def test_a_record_points_at_the_line_that_wrote_it(caplog: pytest.LogCaptureFixture) -> None:
    # 不是 contract/logs.py 里的那一行：照出处去找的人要看的是写它的地方。
    with caplog.at_level(logging.INFO):
        logs.event(logging.getLogger("loommux.test"), "daemon.stopping")
    record = _record(caplog)
    assert (Path(record.pathname), record.funcName) == (Path(__file__), "test_a_record_points_at_the_line_that_wrote_it")


def test_the_file_says_which_daemon_wrote_it_and_how_many_were_dropped() -> None:
    record = _record_for("交到了")
    record.dropped = 2
    record.fields, record.event = {"cwd": Path("/工作")}, "kernel.created"
    line = logs.JsonFormatter("守护者", daemon="2026-12-02T15:04:05").format(record)
    assert '"/工作"' in line, line
    written = json.loads(line)
    assert (written["daemon"], written["dropped"]) == ("2026-12-02T15:04:05", 2)
    assert logs.record_from_json(line, "kernel 7").dropped == 2  # pyright: ignore[reportAttributeAccessIssue]
    # 没有丢的不写这一项，读回来是零。
    plain = logs.JsonFormatter("守护者").format(_record_for("一条"))
    assert "dropped" not in json.loads(plain) and logs.record_from_json(plain, "kernel 7").dropped == 0  # pyright: ignore[reportAttributeAccessIssue]


def test_a_name_missing_from_the_catalog_is_written_not_raised(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.INFO):
        logs.event(logging.getLogger("loommux.test"), "kernel.vanished", kernel="7")
    record = _record(caplog)
    assert (record.levelno, record.event, record.getMessage()) == (logging.WARNING, "log", "目录里没有的事件 kernel.vanished")  # pyright: ignore[reportAttributeAccessIssue]


def test_a_library_record_is_written_as_log_with_its_logger(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.INFO):
        logging.getLogger("anycorn.error").info("Running on %s", "http://127.0.0.1:1")
    line = logs.TerminalFormatter("守护者").format(_record(caplog))
    assert re.search(r"INFO    守护者\s+log\s+Running on http://127\.0\.0\.1:1  logger=anycorn\.error$", line), line


def test_a_crashed_thread_is_written_as_crash(caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(threading, "excepthook", serving._thread_crashed)

    def boom() -> None:
        raise ValueError("线程里崩了")

    with caplog.at_level(logging.INFO):
        thread = threading.Thread(target=boom, name="loommux probe")
        thread.start()
        thread.join()
    record = _record(caplog)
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
    record = _record(caplog)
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
    crashed = [record for record in caplog.records if getattr(record, "event", None) == "crash"]
    assert [record.fields for record in crashed] == [{"where": "守护进程"}]  # pyright: ignore[reportAttributeAccessIssue]


def test_a_json_line_comes_back_as_the_same_record(caplog: pytest.LogCaptureFixture) -> None:
    try:
        raise RuntimeError("回溯是文字")
    except RuntimeError as error:
        with caplog.at_level(logging.INFO):
            logs.event(logging.getLogger("loommux.in_kernel.history"), "history.unrecorded", number=3, error=error)
    line = logs.JsonFormatter("kernel 7").format(_record(caplog))
    back = logs.record_from_json(line, "kernel 7")
    assert (back.name, back.levelno, back.event, back.fields, back.origin) == (  # pyright: ignore[reportAttributeAccessIssue]
        "loommux.in_kernel.history",
        logging.WARNING,
        "history.unrecorded",
        {"number": 3},
        "kernel 7",
    )
    # 还原以后两种写法照样写得出，时间是写下它的那一刻。
    assert logs.TerminalFormatter("守护者").format(back) == logs.TerminalFormatter("kernel 7").format(_record(caplog))
    assert json.loads(logs.JsonFormatter("守护者").format(back)) == json.loads(line)


@pytest.mark.parametrize("nanoseconds", [457_999_600, 999_999_600], ids=["end-of-a-millisecond", "end-of-a-second"])
def test_both_ways_of_writing_a_record_say_the_same_millisecond(nanoseconds: int, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(logging.time, "time_ns", lambda: 1_781_000_000 * 10**9 + nanoseconds)  # pyright: ignore[reportAttributeAccessIssue]
    record = _record_for("一条")
    on_terminal = logs.TerminalFormatter("kernel 7").format(record).split()[0]
    assert json.loads(logs.JsonFormatter("kernel 7").format(record))["time"].split("T")[1].startswith(on_terminal)


def test_a_line_that_does_not_parse_is_kept_as_it_is() -> None:
    back = logs.record_from_json('{"time": "2026-12-02T15:', "kernel 7")
    line = logs.TerminalFormatter("守护者").format(back)
    assert re.search(r'WARNING kernel 7\s+log\s+\{"time": "2026-12-02T15:  logger=loommux$', line), line
    # 当作警告交给各个出口，时刻是读到它的此刻。
    assert back.levelno == logging.WARNING and 0 <= back.msecs < 1000


def _pipe_handler() -> tuple[int, int, logging.Handler]:
    reading, writing = os.pipe()
    os.set_blocking(writing, False)
    return reading, writing, in_kernel_logs._Pipe(writing, "kernel 7")


def _record_for(message: str) -> logging.LogRecord:
    return logging.makeLogRecord({"name": "loommux.test", "levelno": logging.INFO, "levelname": "INFO", "msg": message})


def test_a_full_pipe_drops_the_record_and_the_next_one_says_how_many() -> None:
    reading, writing, handler = _pipe_handler()
    os.set_blocking(reading, False)
    try:
        with contextlib.suppress(BlockingIOError):
            while True:
                os.write(writing, b"x" * 4096)
        handler.handle(_record_for("丢掉的一条"))
        handler.handle(_record_for("又丢一条"))
        with contextlib.suppress(BlockingIOError):
            while True:
                os.read(reading, 1 << 16)
        handler.handle(_record_for("交到了"))
        written = json.loads(os.read(reading, 1 << 16))
        assert (written["message"], written["dropped"]) == ("交到了", 2)
    finally:
        os.close(reading)
        os.close(writing)


def test_a_record_longer_than_pipe_buf_arrives_whole() -> None:
    reading, writing, handler = _pipe_handler()
    received = bytearray()

    def drain() -> None:
        # 像守护者的读线程那样一直读：这一条比 PIPE_BUF 大，也比管道的 64 KiB 大。
        while not received.endswith(b"\n"):
            received.extend(os.read(reading, 1 << 16))

    try:
        reader = threading.Thread(target=drain)
        reader.start()
        handler.handle(_record_for("长" * 100_000))
        reader.join(10)
        assert json.loads(received)["message"] == "长" * 100_000
    finally:
        os.close(reading)
        os.close(writing)


def test_a_pipe_nobody_reads_any_more_neither_raises_nor_blocks() -> None:
    reading, writing, handler = _pipe_handler()
    os.close(reading)
    try:
        handler.handle(_record_for("守护者不在了"))
        handler.handle(_record_for("之后的也只是丢掉"))
    finally:
        os.close(writing)


async def _relayed(caplog: pytest.LogCaptureFixture, where: str) -> logging.LogRecord:
    # kernel 的记录经管道与守护者的读线程异步到达。
    with anyio.fail_after(10):
        while True:
            for record in caplog.records:
                if getattr(record, "event", None) == "crash" and record.fields["where"] == where:  # pyright: ignore[reportAttributeAccessIssue]
                    return record
            await anyio.sleep(0.02)


async def test_the_kernel_side_reaches_the_daemon_log_and_leaves_the_user_alone(idle_kernel: Any, caplog: pytest.LogCaptureFixture) -> None:
    source = (
        "import logging, os, threading\n"
        "def boom(): raise RuntimeError('loommux 的线程崩了')\n"
        "def mine(): raise RuntimeError('使用者的线程崩了')\n"
        "for name, target in (('loommux probe', boom), ('mine', mine)):\n"
        "    thread = threading.Thread(target=target, name=name); thread.start(); thread.join()\n"
        "logging.basicConfig(level=logging.INFO)\n"
        "logging.getLogger('user').info('使用者自己的日志')\n"
        "print(sorted(k for k in os.environ if k.startswith('LOOMMUX_LOG')))\n"
    )
    async with idle_kernel() as build:
        page = await loommux.cell(build, source, timeout=30)
        crashed = await _relayed(caplog, "线程 loommux probe")
        assert (crashed.origin, crashed.fields["kernel"], crashed.levelno) == ("kernel 1", "1", logging.ERROR)  # pyright: ignore[reportAttributeAccessIssue]
        assert "RuntimeError: loommux 的线程崩了" in str(crashed.exc_text)
        # 使用者的线程与日志是格子的内容：照旧在那一页上，不进守护者的日志。
        # 输出是终端原文：Python 3.13 给线程崩溃的回溯上不上色，看 kernel 进程的 fd 2 是不是终端（守护者在终端里起时就是）。
        # 比的是读的人看得见的字。
        seen = delivery.visible(page.output)
        assert "RuntimeError: 使用者的线程崩了" in seen
        assert "loommux 的线程崩了" not in seen
        assert "INFO:user:使用者自己的日志" in seen
        assert seen.rstrip().endswith("[]")
        assert not any("使用者" in record.getMessage() for record in caplog.records)

        # 重启是新的一生、新的一根管道。
        await build.restart()
        assert (await loommux.wait(build, loommux.is_idle, timeout=30)).reason == "reached"
        again = "import threading\ndef boom(): raise RuntimeError('又一生')\nt = threading.Thread(target=boom, name='loommux again'); t.start(); t.join()"
        await loommux.cell(build, again, timeout=30)
        assert "RuntimeError: 又一生" in str((await _relayed(caplog, "线程 loommux again")).exc_text)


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


def test_a_refusal_said_by_the_guard_is_heard_back_with_its_code() -> None:
    for code in ("starting", "restarting", "stopping", "dead", "failed"):
        assert refusals.refused(refusals.refusal(code)) == {"reason": code}
    assert refusals.refused(refusals.refusal("busy", busy_with="cell-3")) == {"reason": "busy", "busy_with": "cell-3"}
    assert refusals.refused(refusals.refusal("glance_busy", busy_with="look-2")) == {"reason": "glance_busy", "busy_with": "look-2"}
    # 别的守卫说的话没有代码：记成没有 reason 的 refused。
    assert refusals.refused("没有正在执行的格子") == {}


def _requests(caplog: pytest.LogCaptureFixture) -> list[tuple[str, dict[str, Any]]]:
    lines = [(record.event, record.fields) for record in caplog.records if str(getattr(record, "event", "")).endswith(".request")]  # pyright: ignore[reportAttributeAccessIssue]
    # 请求行的字段经 ** 展开写下，扫源码看不见：拿真记录核对它们与取值都在目录里。
    for name, fields in lines:
        entry = logs.CATALOG[name]
        assert set(fields) <= set(entry.fields), (name, fields)
        for field, allowed in entry.values.items():
            assert fields.get(field) in (None, *allowed), (name, field, fields)
    return lines


def _without_seconds(fields: dict[str, Any]) -> dict[str, Any]:
    assert isinstance(fields["seconds"], float) and fields["seconds"] >= 0
    return {key: value for key, value in fields.items() if key != "seconds"}


async def test_every_request_leaves_one_line_with_its_outcome_and_alarms(idle_kernel: Any, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO)
    async with idle_kernel() as build:
        # 夹具等它空闲的那一次 wait 也记了一行：只看这里起的请求。
        caplog.clear()
        await loommux.cell(build, "%%loommux --wait 20 --silence 15\n1 + 1")
        assert (await loommux.cell(build, "import time\ntime.sleep(3)", timeout=0.5)).reason == "timeout"
        with pytest.raises(CommandUnavailableError):
            await loommux.cell(build, "2")
        await loommux.look(build, "3")
        assert (await loommux.wait(build, timeout=10)).reason == "reached"
        with pytest.raises(header.HeaderError):
            await loommux.cell(build, "%%loommux --wait abc\n1")
        with pytest.raises(header.SaidTwiceError):
            await loommux.cell(build, "%%loommux --wait 5\n1", timeout=5)
        with pytest.raises(header.KernelMismatchError):
            await loommux.cell(build, "%%loommux --kernel 2\n1")
    seen = [(name, _without_seconds(fields)) for name, fields in _requests(caplog)]
    on_build = {"kernel": "1", "door": "protocol"}
    assert seen == [
        (
            "cell.request",
            {
                **on_build,
                "lines": 2,
                "timeout": 20.0,
                "silence": 15.0,
                "watches": None,
                "full_output": None,
                "ticket": "cell-1",
                "outcome": "reached",
            },
        ),
        (
            "cell.request",
            {
                **on_build,
                "lines": 2,
                "timeout": 0.5,
                "silence": 10.0,
                "watches": None,
                "full_output": None,
                "ticket": "cell-2",
                "outcome": "timeout",
            },
        ),
        # 一次请求一行：被拒的不交，没有票号；拒收的那句话认回代码，忙着的是哪一格另记。
        (
            "cell.request",
            {
                **on_build,
                "lines": 1,
                "timeout": 10.0,
                "silence": 10.0,
                "watches": None,
                "full_output": None,
                "outcome": "refused",
                "reason": "busy",
                "busy_with": "cell-2",
            },
        ),
        (
            "look.request",
            {**on_build, "lines": 1, "timeout": 10.0, "silence": 10.0, "full_output": None, "ticket": "look-1", "outcome": "reached"},
        ),
        ("wait.request", {**on_build, "watches": None, "timeout": 10, "silence": 10, "outcome": "reached"}),
        ("cell.request", {**on_build, "lines": 2, "outcome": "refused", "reason": "header_syntax"}),
        ("cell.request", {**on_build, "lines": 2, "outcome": "refused", "reason": "header_twice"}),
        (
            "cell.request",
            {
                **on_build,
                "lines": 2,
                "timeout": 10.0,
                "silence": 10.0,
                "watches": None,
                "full_output": None,
                "outcome": "refused",
                "reason": "header_kernel",
            },
        ),
    ]


@pytest.mark.integration
async def test_the_doors_say_which_door_and_what_they_refused_themselves(
    daemon: Any, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    door = loommux.McpDoor()
    async with daemon(mcp=door) as hosted:
        await hosted.kernel()
        caplog.clear()
        app = loommux.create_app(hosted.runtime, browser=tmp_path / "unbuilt", mcp=door)
        async with doors.serving(hosted.runtime, app) as url:
            async with httpx.AsyncClient(trust_env=False, timeout=30) as http:
                assert (await http.post(f"{url}/kernels/nope/cell", json={"source": "1"})).status_code == 404
                assert (await http.post(f"{url}/kernels/1/cell", json={"source": "1"})).status_code == 200
            async with Client(StreamableHttpTransport(f"{url}/mcp/"), timeout=60) as session:
                assert (await session.call_tool("look", {"source": "1"}, raise_on_error=False)).is_error
                assert (await session.call_tool("cell", {"source": "%%loommux --wait\n1"}, raise_on_error=False)).is_error
                await session.call_tool("use", {"kernel": "1"})
                await session.call_tool("look", {"source": "1"})
    seen = [(name, fields.get("door"), fields.get("kernel"), fields["outcome"], fields.get("reason")) for name, fields in _requests(caplog)]
    assert seen == [
        ("cell.request", "route", "nope", "refused", "missing"),
        ("cell.request", "route", "1", "reached", None),
        ("look.request", "mcp", None, "refused", "no_default"),
        ("cell.request", "mcp", None, "refused", "header_syntax"),
        ("look.request", "mcp", "1", "reached", None),
    ]
    sessions = [(record.event, record.fields) for record in caplog.records if str(getattr(record, "event", "")).startswith("mcp.")]  # pyright: ignore[reportAttributeAccessIssue]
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
    daemon: Any, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """loommux#035：会话对面是哪家客户端，以及它有没有先以新协议问过（:doc:`/explanation/logs` 的“对面是哪家客户端”）。"""

    caplog.set_level(logging.INFO)
    door = loommux.McpDoor()
    headers = {"accept": "application/json, text/event-stream", "content-type": "application/json"}
    async with daemon(mcp=door) as hosted:
        app = loommux.create_app(hosted.runtime, browser=tmp_path / "unbuilt", mcp=door)
        async with doors.serving(hosted.runtime, app) as url, httpx.AsyncClient(trust_env=False, timeout=30, headers=headers) as http:
            mcp = f"{url}/mcp/"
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
    seen = [(record.event, record.fields) for record in caplog.records if str(getattr(record, "event", "")).startswith("mcp.")]  # pyright: ignore[reportAttributeAccessIssue]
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


async def test_a_kernel_object_writes_what_happens_to_it(caplog: pytest.LogCaptureFixture) -> None:
    # 没有进程的 kernel 对象：读者的事件由测试经私有入口提交，与监督交来的一样。
    caplog.set_level(logging.INFO)
    start = datetime(2026, 12, 2, 16, 0, tzinfo=UTC)
    async with Runtime() as runtime, runtime.object_group() as objects:
        kernel = objects.open("7", Kernel(identity="7", cwd="/work", description="测试"))
        await runtime.submit(kernel._ready, 1, 4242, Path("/nonexistent/history.sqlite"), ("3.13", "9.0"), None)
        ticket = (await runtime.submit(kernel.submit, "x = 1\nx")).value
        await runtime.submit(kernel._accept, 1, CellRunning(ticket, 1, at=start))
        await runtime.submit(kernel._accept, 1, CellFinished(ticket, "ok", None, at=start + timedelta(seconds=1.5)))
        await runtime.submit(kernel.look, "x")
        await runtime.submit(kernel._accept, 1, WatchStarted("train", ticket, False, at=start))
        await runtime.submit(kernel._accept, 1, WatchFinished("train", "ok", None, at=start + timedelta(seconds=2)))
        await runtime.submit(kernel._accept, 1, WatchStarted("crawl", None, False))
        # 一个说话者越过它的上界：只记越线的那一刻，之后再说的不记。
        for _ in range(3):
            await runtime.submit(kernel._accept, 1, Notice("内存紧，" * 20, speaker="体征", budget=5))
        await runtime.submit(kernel.set_description, "改跑测试")
        await runtime.submit(kernel.restart)
        await runtime.submit(kernel.recycle)
    written = [(record.event, record.fields) for record in caplog.records if getattr(record, "event", None)]  # pyright: ignore[reportAttributeAccessIssue]
    on = {"kernel": "7"}
    over = [fields for name, fields in written if name == "notice.over_budget"]
    assert [(fields["speaker"], fields["over"] > 0) for fields in over] == [("体征", True)]
    assert [(name, fields) for name, fields in written if name != "notice.over_budget"] == [
        ("cell.submitted", {**on, "ticket": "cell-1", "full_output": None, "lines": 2}),
        ("cell.finished", {**on, "ticket": "cell-1", "number": 1, "status": "ok", "seconds": 1.5}),
        ("look.submitted", {**on, "ticket": "look-1", "full_output": None, "lines": 1}),
        ("watch.registered", {**on, "name": "train", "ticket": "cell-1"}),
        ("watch.finished", {**on, "name": "train", "ticket": "cell-1", "status": "ok", "seconds": 2.0}),
        ("watch.registered", {**on, "name": "crawl", "ticket": None}),
        ("kernel.described", {**on, "description": "改跑测试"}),
        # 重启当场把没跑完的记为丢了：一眼从没开始，没有耗时；监视开始时没有时刻（不经过消息），同样没有。
        ("look.finished", {**on, "ticket": "look-1", "status": "lost", "seconds": None}),
        ("watch.finished", {**on, "name": "crawl", "ticket": None, "status": "lost", "seconds": None}),
        ("kernel.restarted", {**on, "launch": 2}),
        ("kernel.recycled", on),
    ]


@pytest.mark.integration
async def test_a_daemon_writes_a_kernels_life_and_its_own_end(daemon: Any, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO)
    async with daemon() as hosted:
        build = await hosted.kernel()
        with pytest.raises(ValueError):
            await hosted.runtime.submit(hosted.keeper.create, "孤儿", str(hosted.cwd), "9")
        # 一页装不下的输出：画页的那一刻换成提示语，写 page.omitted。
        woke = await loommux.cell(build, "print('x' * 200_000)", timeout=30)
        assert "输出已省略" in repr(woke)
        async with attending(hosted.runtime, "1"):
            pass
        pid = (await build.snapshot())["pid"]
        os.kill(pid, signal.SIGKILL)
        assert (await loommux.wait(build, lambda state: state["status"] == "dead", timeout=30)).reason == "reached"
    events = [(record.event, record.fields) for record in caplog.records if getattr(record, "event", None)]  # pyright: ignore[reportAttributeAccessIssue]

    def first(name: str) -> dict[str, Any]:
        return next(fields for event, fields in events if event == name)

    assert first("kernel.created") == {"kernel": "1", "description": "build", "parent": None, "cwd": str(hosted.cwd.resolve())}
    # 被拒的申请不占号：记下要放进哪一组与为什么，没有号。
    assert [fields for event, fields in events if event == "kernel.create_refused"] == [{"parent": "9", "reason": "no_parent"}]
    assert {key: first("kernel.launched")[key] for key in ("kernel", "launch")} == {"kernel": "1", "launch": 1}
    assert first("page.omitted")["ticket"] == "cell-1" and first("page.omitted")["where"] == "In [1]"
    assert [event for event, _ in events if event.startswith("presence.")] == ["presence.held", "presence.released"]
    assert first("kernel.died") == {"kernel": "1", "launch": 1, "code": -signal.SIGKILL}
    # 收尾：开着的那一台由监督收掉，守护者说开始与收完。
    assert first("daemon.stopped") == {"kernels": 1}
    assert [event for event, _ in events if event.startswith("daemon.")] == ["daemon.stopping", "daemon.stopped"]
