"""守护进程的入口：``serve --port 0 --announce`` 由系统挑端口，开始听以后报一行实际地址（:ref:`托管`）。

起真实的守护进程。托管它的一方只读这一行，不去探端口：报出来时已经连得上。

见 :ref:`kernel 里的 Kernels：每一生知道自己是谁、守护者在哪`。

证明的规格：:ref:`MCP 门 <kernel-wait 规格::MCP 门>`（``kernel-wait serve`` 总带着它）。
"""

import re
import signal
import socket
import subprocess
import sys
from pathlib import Path

import anyio
import httpx
import pytest
from anyio.streams.buffered import BufferedByteReceiveStream
from configs import config_dir
from fastmcp import Client
from fastmcp.client.transports import StreamableHttpTransport
from hypermorph import PythonClient

import kernel_wait

RECYCLE = {
    "undeclared": {"idle_minutes": 60, "away_minutes": None, "running": "include"},
    "declared": {"idle_minutes": None, "away_minutes": 30, "running": "include"},
}


@pytest.mark.integration
async def test_the_entry_announces_the_address_it_already_listens_on(tmp_path: Path) -> None:
    home = config_dir(tmp_path, recycle_when=RECYCLE)
    command = [sys.executable, "-m", "kernel_wait", "serve", "--config", str(home), "--announce"]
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
    command = [sys.executable, "-m", "kernel_wait", "serve", "--config", str(config_dir(tmp_path)), "--announce"]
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
        command = [sys.executable, "-m", "kernel_wait", "serve", "--config", str(config_dir(tmp_path, port=port)), "--announce"]
        with anyio.fail_after(30):
            done = await anyio.run_process(command, check=False)
    errors = done.stderr.decode()
    assert done.returncode == 1 and done.stdout == b"", errors
    assert f"听不了 http://127.0.0.1:{port}：" in errors and "（多半是另一台守护进程在听）" in errors, errors
    assert "daemon.unbound" in errors and "Traceback" not in errors, errors


@pytest.mark.integration
async def test_a_third_stop_during_wind_down_is_forced(tmp_path: Path) -> None:
    # 收尾途中连按三次：前两次 Hypermorph 接住（第二次催它快走），第三次落回默认处理，收尾没走完。强行打断以 130 退出、记
    # daemon.forced，被打断的收尾连带冒出的取消不记成 crash（:ref:`守护者是一个宿主持有的应用`）。有一台 kernel 在，收尾才有得收。
    command = [sys.executable, "-m", "kernel_wait", "serve", "--config", str(config_dir(tmp_path)), "--announce"]
    async with await anyio.open_process(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as server:
        assert server.stdout is not None and server.stderr is not None
        with anyio.fail_after(60):
            address = (await BufferedByteReceiveStream(server.stdout).receive_until(b"\n", 200)).decode()
            async with httpx.AsyncClient(trust_env=False) as http, PythonClient.remote(address, client=http) as client:
                await (await client.get("daemon")).create("build")
                await kernel_wait.wait(await client.get("build"), kernel_wait.is_idle, timeout=50)
        for _ in range(3):
            server.send_signal(signal.SIGINT)
            await anyio.sleep(0.05)
        with anyio.fail_after(30):
            code = await server.wait()
            errors = b"".join([chunk async for chunk in server.stderr]).decode()
    assert code == 130, errors
    assert "daemon.forced" in errors and " crash " not in errors and "Traceback" not in errors, errors
