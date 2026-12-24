"""守护进程的入口：``serve --port 0 --announce`` 由系统挑端口，开始听以后报一行实际地址（:ref:`托管`）。

起真实的守护进程。托管它的一方只读这一行，不去探端口：报出来时已经连得上。

见 :ref:`kernel 里的 Kernels：每一生知道自己是谁、守护者在哪`。

证明的规格：:ref:`MCP 门 <loommux 规格::MCP 门>`（``loommux serve`` 总带着它）。

守护进程的终端与日志文件也归这里：没有调用方的崩溃写成 ``crash``，依赖库的话与 loommux 的事件同一个格式、只出一遍（:ref:`日志：发生过什么，写给看守的人与复盘的人`）。
"""

import asyncio
import json
import logging
import os
import re
import signal
import socket
import subprocess
import sys
import threading
from datetime import datetime
from pathlib import Path

import anyio
import httpx
import procfs
import pytest
from anyio.abc import ByteReceiveStream
from anyio.streams.buffered import BufferedByteReceiveStream
from configs import config_dir
from fastmcp import Client
from fastmcp.client.transports import StreamableHttpTransport
from hypermorph import PythonClient
from logbook import records
from machines import without_systemd_user_instance

import loommux
from loommux import serving
from loommux.keeper.life.process import LEAVE_SECONDS

RECYCLE = {
    "undeclared": {"idle_minutes": 60, "away_minutes": None, "running": "include"},
    "declared": {"idle_minutes": None, "away_minutes": 30, "running": "include"},
}


@pytest.mark.integration
async def test_the_entry_announces_the_address_it_already_listens_on(tmp_path: Path) -> None:
    home = config_dir(tmp_path, recycle_when=RECYCLE)
    command = [sys.executable, "-m", "loommux", "serve", "--config", str(home), "--announce"]
    async with await anyio.open_process(command, stdout=subprocess.PIPE, stderr=None) as server:
        assert server.stdout is not None
        try:
            with anyio.fail_after(30):
                line = await BufferedByteReceiveStream(server.stdout).receive_until(b"\n", 200)
            address = line.decode()
            match = re.fullmatch(r"http://127\.0\.0\.1:(\d+)", address)
            assert match is not None and int(match[1]) != 0, address
            # 回环地址直连：不读环境里的代理设置。
            async with httpx.AsyncClient(trust_env=False) as http:
                response = await http.get(f"{address}/inspector/")
                assert response.status_code == 200, response
                # 守护者拉起每一生时交出的地址，就是它报的这一行。
                async with PythonClient.remote(address, client=http) as client:
                    daemon = await client.get("daemon")
                    state = await daemon.snapshot()
                    assert state["url"] == address
                    # 配置没写边界：取这个操作系统的第一种。
                    assert state["boundary"] == "systemd_scope"
                    # 配置里写的是每组一条筛选，与页面上“设为自动回收”存下的是同一种值。
                    assert state["recycle_when"] == RECYCLE
            # serve 总带着 MCP 门，守护者在服务期间进入它的会话管理：/mcp/ 回答，不是 503。
            async with Client(StreamableHttpTransport(f"{address}/mcp/"), timeout=30) as session:
                assert {tool.name for tool in await session.list_tools()} >= {"use", "cell", "look", "wait"}
        finally:
            # 进程已经自己退出时（例如参数不认得）不再发信号：退出码才是要看的原因。
            if server.returncode is None:
                server.send_signal(signal.SIGINT)
            with anyio.fail_after(30):
                code = await server.wait()
    assert code == 0, f"守护进程以 {code} 退出"


@pytest.mark.integration
@pytest.mark.parametrize("request_to_stop", [signal.SIGINT, signal.SIGTERM], ids=["SIGINT", "SIGTERM"])
async def test_a_stop_right_after_the_address_is_announced_is_quiet(tmp_path: Path, request_to_stop: signal.Signals) -> None:
    # 地址报出以后、服务器接管信号以前的停下请求：托管的一方读到地址就可能马上要它停。结局与运行时（上一条测试的收尾）一样，
    # 照请求停下、以 0 退出、不打回溯（:ref:`守护者是一个宿主持有的应用`）。曾经是 SIGINT 打回溯以 -2、修过以后 130，SIGTERM 以 -15。
    command = [sys.executable, "-m", "loommux", "serve", "--config", str(config_dir(tmp_path)), "--announce"]
    async with await anyio.open_process(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as server:
        assert server.stdout is not None and server.stderr is not None
        with anyio.fail_after(30):
            await BufferedByteReceiveStream(server.stdout).receive_until(b"\n", 200)
        server.send_signal(request_to_stop)
        with anyio.fail_after(30):
            code = await server.wait()
            errors = b"".join([chunk async for chunk in server.stderr]).decode()
    assert code == 0, errors
    assert "Traceback" not in errors, errors


@pytest.mark.integration
async def test_a_port_already_in_use_is_said_in_one_line(tmp_path: Path) -> None:
    # 同一个配置再起一台：绑不上，说一句人话、记一条日志、以 1 退出，不打回溯（:ref:`守护者是一个宿主持有的应用`）。
    with socket.create_server(("127.0.0.1", 0)) as taken:
        port = taken.getsockname()[1]
        command = [sys.executable, "-m", "loommux", "serve", "--config", str(config_dir(tmp_path, port=port)), "--announce"]
        with anyio.fail_after(30):
            done = await anyio.run_process(command, check=False)
    errors = done.stderr.decode()
    assert done.returncode == 1 and done.stdout == b"", errors
    assert f"听不了 http://127.0.0.1:{port}：" in errors and "（多半是另一台守护进程在听）" in errors, errors
    assert "daemon.unbound" in errors and "Traceback" not in errors, errors


@pytest.mark.integration
@pytest.mark.parametrize("written", [False, True], ids=["default", "written"])
async def test_a_boundary_that_cannot_open_here_stops_serve_before_it_binds(tmp_path: Path, written: bool) -> None:
    # 没有 systemd 用户实例的机器上，scope 开不起来：不悄悄换成进程树，说出选的是哪一种、从哪里来、原话与别的选择，以 2 退出。
    home = config_dir(tmp_path, **({"boundary": "systemd_scope"} if written else {}))
    command = [sys.executable, "-m", "loommux", "serve", "--config", str(home), "--announce"]
    with without_systemd_user_instance() as environment, anyio.fail_after(30):
        done = await anyio.run_process(command, check=False, env=environment)
    errors = done.stderr.decode()
    assert done.returncode == 2 and done.stdout == b"", errors
    where = f"写在 {home / 'config.py'}" if written else "没写 boundary，取默认"
    assert errors.splitlines() == [
        f"配置不成立，守护进程不启动：边界 systemd_scope（{where}）开不起来：systemd-run 开不了 scope：Failed to connect to bus: No such file or directory",
        f'这台机器上还能选 process_tree：在 {home / "config.py"} 里写 boundary = "process_tree"',
    ], errors


@pytest.mark.integration
async def test_a_machine_without_systemd_run_is_told_so_instead_of_a_traceback(tmp_path: Path) -> None:
    # 精简的容器镜像里多半连 systemd 都没装：找不到 systemd-run 同样是“开不起来”，说一句话、以 2 退出，不打回溯。
    home = config_dir(tmp_path)
    command = [sys.executable, "-m", "loommux", "serve", "--config", str(home), "--announce"]
    with anyio.fail_after(30):
        done = await anyio.run_process(command, check=False, env={**os.environ, "PATH": str(tmp_path)})
    errors = done.stderr.decode()
    assert done.returncode == 2 and done.stdout == b"", errors
    assert errors.splitlines() == [
        "配置不成立，守护进程不启动：边界 systemd_scope（没写 boundary，取默认）开不起来：这台机器上没有 systemd-run",
        f'这台机器上还能选 process_tree：在 {home / "config.py"} 里写 boundary = "process_tree"',
    ], errors


# 扮演一个编译时没带上 os.pidfd_open 的解释器（uv 的 CPython 3.13.6 就是这样），再进命令行。
_WITHOUT_PIDFD = """
import os, sys
del os.pidfd_open
from loommux.cli import main
sys.exit(main(sys.argv[1:]))
"""


# 扮演一台 seccomp 拦了 pidfd_open 的机器：名字在，调用报 ENOSYS。
_PIDFD_BLOCKED = """
import errno, os, sys
def blocked(pid, flags=0):
    raise OSError(errno.ENOSYS, os.strerror(errno.ENOSYS))
os.pidfd_open = blocked
from loommux.cli import main
sys.exit(main(sys.argv[1:]))
"""


@pytest.mark.integration
async def test_a_machine_where_pidfd_open_does_not_go_through_is_refused_before_serve_binds(tmp_path: Path) -> None:
    # 名字在、系统调用不通（内核太旧、seccomp 拦了）：只看名字在不在的话，要到 kernel 开机时才撞上。
    command = [sys.executable, "-c", _PIDFD_BLOCKED, "serve", "--config", str(config_dir(tmp_path)), "--announce"]
    with anyio.fail_after(30):
        done = await anyio.run_process(command, check=False)
    errors = done.stderr.decode()
    assert done.returncode == 1 and done.stdout == b"", errors
    assert errors.splitlines() == [
        "守护进程起不来：这台机器上调不通 os.pidfd_open：Function not implemented；内核要 5.3 以上，沙箱的 seccomp 要放行 pidfd_open"
    ], errors


# 扮演一台放行 pidfd_open、拦下 pidfd_send_signal 的机器：进程树的守夜人收这一生时成员会悄悄活下来。
_SEND_BLOCKED = """
import errno, os, signal, sys
def blocked(pidfd, sig, siginfo=None, flags=0):
    raise OSError(errno.ENOSYS, os.strerror(errno.ENOSYS))
signal.pidfd_send_signal = blocked
from loommux.cli import main
sys.exit(main(sys.argv[1:]))
"""


@pytest.mark.integration
async def test_a_machine_where_pidfd_send_signal_does_not_go_through_is_refused_before_serve_binds(tmp_path: Path) -> None:
    command = [sys.executable, "-c", _SEND_BLOCKED, "serve", "--config", str(config_dir(tmp_path)), "--announce"]
    with anyio.fail_after(30):
        done = await anyio.run_process(command, check=False)
    errors = done.stderr.decode()
    assert done.returncode == 1 and done.stdout == b"", errors
    assert errors.splitlines() == [
        "守护进程起不来：这台机器上调不通 signal.pidfd_send_signal：Function not implemented；沙箱的 seccomp 要放行 pidfd_send_signal"
    ], errors


@pytest.mark.integration
async def test_an_interpreter_without_pidfd_open_is_refused_before_serve_binds(tmp_path: Path) -> None:
    # 下限，不是差异：说出是哪个解释器、换哪个，以 1 退出（起不来），不在拉起第一台 kernel 时崩在监督里。
    command = [sys.executable, "-c", _WITHOUT_PIDFD, "serve", "--config", str(config_dir(tmp_path)), "--announce"]
    with anyio.fail_after(30):
        done = await anyio.run_process(command, check=False)
    errors = done.stderr.decode()
    assert done.returncode == 1 and done.stdout == b"", errors
    assert errors.splitlines() == [
        f"守护进程起不来：解释器 {sys.executable} 没有 os.pidfd_open（它的构建没带上）；换一个带它的解释器，例如 uv python install 3.13 装最新的补丁版"
    ], errors


# 不听中断的一台，里面还有不听 SIGTERM 的一个：道别等得满期限。
_DEAF = """
import signal, subprocess
subprocess.Popen(['sh', '-c', 'trap "" TERM; exec sleep {0}'], start_new_session=True)
signal.signal(signal.SIGINT, signal.SIG_IGN)
print('deaf', flush=True)
while True:
    pass
"""


async def _with_a_deaf_kernel(address: str, mark: int) -> None:
    async with httpx.AsyncClient(trust_env=False) as http, PythonClient.remote(address, client=http) as client:
        build = await client.get(await (await client.get("daemon")).create("build"))
        await loommux.wait(build, loommux.is_idle, done_within=50)
        await build.submit(_DEAF.format(mark))
        await loommux.wait(build, lambda state: state["output"] == ["deaf\n"], done_within=50)


@pytest.mark.integration
async def test_a_second_stop_during_wind_down_does_not_wait_for_the_farewell(tmp_path: Path) -> None:
    # 催它快走：不等满道别的期限，边界照收，仍以 0 退出（:ref:`守护者是一个宿主持有的应用`）。
    command = [sys.executable, "-m", "loommux", "serve", "--config", str(config_dir(tmp_path)), "--announce"]
    async with await anyio.open_process(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as server:
        assert server.stdout is not None and server.stderr is not None
        terminal = BufferedByteReceiveStream(server.stderr)
        with anyio.fail_after(60):
            await _with_a_deaf_kernel((await BufferedByteReceiveStream(server.stdout).receive_until(b"\n", 200)).decode(), 7906)
            server.send_signal(signal.SIGINT)
            await terminal.receive_until(b"daemon.stopping", 1 << 20)
            server.send_signal(signal.SIGINT)
            code = await server.wait()
            errors = await _all(terminal)
    assert code == 0 and "Traceback" not in errors, errors
    ending = re.search(r"kernel\.ended .* seconds=([\d.]+)", errors)
    assert ending is not None and float(ending[1]) < LEAVE_SECONDS, errors
    assert not procfs.marked((7906,))


@pytest.mark.integration
async def test_a_third_stop_during_wind_down_is_forced(tmp_path: Path) -> None:
    # 收尾途中连按三次：前两次 Hypermorph 接住（第二次催它快走），第三次落回默认处理，收尾没走完。强行打断以 130 退出、记
    # daemon.forced，被打断的收尾连带冒出的取消不记成 crash（:ref:`守护者是一个宿主持有的应用`）。有一台 kernel 在，收尾才有得收。
    command = [sys.executable, "-m", "loommux", "serve", "--config", str(config_dir(tmp_path)), "--announce"]
    async with await anyio.open_process(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as server:
        assert server.stdout is not None and server.stderr is not None
        with anyio.fail_after(60):
            await _with_a_deaf_kernel((await BufferedByteReceiveStream(server.stdout).receive_until(b"\n", 200)).decode(), 7907)
        for _ in range(3):
            server.send_signal(signal.SIGINT)
            await anyio.sleep(0.05)
        with anyio.fail_after(30):
            code = await server.wait()
            errors = b"".join([chunk async for chunk in server.stderr]).decode()
    assert code == 130, errors
    assert "daemon.forced" in errors and " crash " not in errors and "Traceback" not in errors, errors
    await procfs.until(lambda: not procfs.marked((7907,)))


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


def test_only_the_closed_sse_writer_line_is_dropped(caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch) -> None:
    library = logging.getLogger("mcp probe")
    monkeypatch.setattr(library, "filters", [serving._not_a_closed_sse_writer])
    # 记的人写 exc_info=False，记录上留的就是 False，不是 None。
    library.error("没有带异常的一句", exc_info=False)
    library.error("Error in standalone SSE writer", exc_info=ValueError("别的错"))
    library.error("Error in standalone SSE writer", exc_info=anyio.ClosedResourceError())
    assert [(record.getMessage(), bool(record.exc_info)) for record in caplog.records] == [
        ("没有带异常的一句", False),
        ("Error in standalone SSE writer", True),
    ]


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
    # 文件出口从 INFO 记起，与终端的级别无关：复盘要的里程碑在这一层（:ref:`日志落盘`）。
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
    assert by_event["daemon.config"]["fields"] == {"directory": str(home), "how": "named", "boundary": "systemd_scope"}, lines
    assert by_event["daemon.listening"]["fields"]["url"] == address and by_event["daemon.listening"]["level"] == "INFO", lines
    assert "daemon.stopped" in by_event, lines
    # 号只在守护者的这一次里唯一：文件里的每一条说出是哪一次（这一次守护进程起来的时刻），复盘按它与号分组；终端只属于这一次，不印它。
    assert len({line["daemon"] for line in lines}) == 1 and datetime.fromisoformat(lines[0]["daemon"]).tzinfo is not None, lines


@pytest.mark.integration
async def test_the_mcp_library_does_not_fill_the_log(tmp_path: Path) -> None:
    # MCP 库每次调用一行 INFO，正常关会话还以 ERROR 报一段 ClosedResourceError（mcp 1.30.0，python-sdk#3833）：会话与调用
    # loommux 自己记了，库的这些不进出口（:ref:`两种进程，汇成一条流`）。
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
