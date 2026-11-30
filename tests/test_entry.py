"""守护进程的入口：``serve --port 0 --announce`` 由系统挑端口，开始听以后报一行实际地址（spec.rst 的“托管”）。

起真实的守护进程。托管它的一方只读这一行，不去探端口：报出来时已经连得上。
"""

import re
import signal
import subprocess
import sys

import anyio
import httpx
import pytest
from anyio.streams.buffered import BufferedByteReceiveStream
from hypermorph import PythonClient

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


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
                # 守护者拉起每一生时交出的地址，就是它报的这一行（design.rst 的“kernel 里的 Kernels”）。
                async with PythonClient.remote(address, client=http) as client:
                    daemon = await client.get("daemon")
                    state = await daemon.snapshot()
                    assert state["url"] == address
                    # 选项拼成每组一条筛选，与页面上“设为自动回收”存下的是同一种值。
                    assert state["recycle_when"] == {
                        "undeclared": {"idle_minutes": 60, "away_minutes": None, "running": "include"},
                        "declared": {"idle_minutes": None, "away_minutes": 30, "running": "include"},
                    }
        finally:
            # 进程已经自己退出时（例如参数不认得）不再发信号：退出码才是要看的原因。
            if server.returncode is None:
                server.send_signal(signal.SIGINT)
            with anyio.fail_after(30):
                code = await server.wait()
    assert code == 0, f"守护进程以 {code} 退出"
