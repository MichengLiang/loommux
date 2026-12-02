"""守护进程的入口：``serve --port 0 --announce`` 由系统挑端口，开始听以后报一行实际地址（:ref:`托管`）。

起真实的守护进程。托管它的一方只读这一行，不去探端口：报出来时已经连得上。

见 :ref:`kernel 里的 Kernels：每一生知道自己是谁、守护者在哪`。

证明的规格：:ref:`MCP 门 <kernel-wait 规格::MCP 门>`（``kernel-wait serve`` 总带着它）。
"""

import re
import signal
import subprocess
import sys

import anyio
import httpx
import pytest
from anyio.streams.buffered import BufferedByteReceiveStream
from fastmcp import Client
from fastmcp.client.transports import StreamableHttpTransport
from hypermorph import PythonClient


@pytest.mark.integration
async def test_the_entry_announces_the_address_it_already_listens_on() -> None:
    command = [
        sys.executable,
        "-m",
        "kernel_wait",
        "serve",
        "--port",
        "0",
        "--announce",
        "--recycle-after",
        "60",
        "--recycle-away",
        "30",
        "--recycle-running",
        "include",
    ]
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
                    # 选项拼成每组一条筛选，与页面上“设为自动回收”存下的是同一种值。
                    assert state["recycle_when"] == {
                        "undeclared": {"idle_minutes": 60, "away_minutes": None, "running": "include"},
                        "declared": {"idle_minutes": None, "away_minutes": 30, "running": "include"},
                    }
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
async def test_a_stop_right_after_the_address_is_announced_is_quiet() -> None:
    # 地址报出以后、服务器接管信号以前按下的 Ctrl+C：托管的一方读到地址就可能马上要它停。原来打出一段 KeyboardInterrupt 的
    # 回溯、以 -2 退出；现在与运行时按下的一样，以 130 退出。
    command = [sys.executable, "-m", "kernel_wait", "serve", "--port", "0", "--announce"]
    async with await anyio.open_process(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as server:
        assert server.stdout is not None and server.stderr is not None
        with anyio.fail_after(30):
            await BufferedByteReceiveStream(server.stdout).receive_until(b"\n", 200)
        server.send_signal(signal.SIGINT)
        with anyio.fail_after(30):
            code = await server.wait()
            errors = b"".join([chunk async for chunk in server.stderr]).decode()
    assert code == 130, errors
    assert "Traceback" not in errors, errors
