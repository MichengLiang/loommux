"""守护者拉起每一生时交给它的名字与地址（docs/explanation/design.rst 的“kernel 里的 Kernels”）。

起真实的守护者与 kernel。
"""

from pathlib import Path

import pytest
from hypermorph import PythonClient, Runtime

import kernel_wait

pytestmark = pytest.mark.anyio

READ = "import os; print(os.environ.get('KERNEL_WAIT_NAME'), os.environ.get('KERNEL_WAIT_URL'))"


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


def nobody_stops() -> None:
    pass


async def test_each_life_is_told_its_name_and_the_daemon_address(tmp_path: Path) -> None:
    # 这里只读环境，不连：地址上有没有人听无关紧要。
    url = "http://127.0.0.1:9"
    async with (
        Runtime() as runtime,
        kernel_wait.daemon(runtime, nobody_stops, url=url) as keeper,
        PythonClient.local(runtime) as client,
    ):
        assert (await runtime.snapshot("daemon"))["url"] == url
        await runtime.submit(keeper.create, "build", str(tmp_path))
        build = await client.get("build")
        assert (await kernel_wait.wait(build, kernel_wait.is_idle, timeout=30)).reason == "reached"
        assert (await kernel_wait.cell(build, READ, timeout=30)).output == f"build {url}\n"

        # 重启是新的一生，同样拿到这两样。
        await build.restart()
        assert (await kernel_wait.wait(build, kernel_wait.is_idle, timeout=30)).reason == "reached"
        assert (await kernel_wait.cell(build, READ, timeout=30)).output == f"build {url}\n"


async def test_without_an_address_an_inherited_one_does_not_reach_the_kernel(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # 守护者开在另一个守护者的 kernel 里时，它自己的环境里就有祖辈的地址。
    monkeypatch.setenv("KERNEL_WAIT_URL", "http://127.0.0.1:9")
    async with Runtime() as runtime, kernel_wait.daemon(runtime, nobody_stops) as keeper, PythonClient.local(runtime) as client:
        assert (await runtime.snapshot("daemon"))["url"] is None
        await runtime.submit(keeper.create, "build", str(tmp_path))
        build = await client.get("build")
        assert (await kernel_wait.wait(build, kernel_wait.is_idle, timeout=30)).reason == "reached"
        assert (await kernel_wait.cell(build, READ, timeout=30)).output == "build None\n"
