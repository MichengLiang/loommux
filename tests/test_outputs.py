"""``Outputs``：kernel 里读这一生每一格的输出（docs/design.rst 的“在 kernel 里读这一生的输出”）。起真实的守护者与 kernel。"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import pytest
from hypermorph import ObjectHandle, PythonClient, Runtime

import kernel_wait

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


def nobody_stops() -> None:
    pass


@asynccontextmanager
async def _kernel(tmp_path: Path) -> AsyncIterator[ObjectHandle[Any]]:
    async with Runtime() as runtime, kernel_wait.daemon(runtime, nobody_stops) as keeper, PythonClient.local(runtime) as client:
        await runtime.submit(keeper.create, "build", str(tmp_path))
        build = await client.get("build")
        assert (await kernel_wait.wait(build, kernel_wait.is_idle, timeout=30)).reason == "reached"
        yield build


async def test_the_previous_cell_is_there_right_after_cell_wakes(tmp_path: Path) -> None:
    # 以前紧接着去读历史库，30 次里 22 次还没写下：记录线程与守护者的读者各自收到收尾消息。经收件箱读，一次不缺。
    async with _kernel(tmp_path) as build:
        for _ in range(20):
            printed = await kernel_wait.cell(build, "print('A' * 2000)", timeout=30)
            number = printed.state["cell"]["number"]
            read = await kernel_wait.cell(build, f"print(len(Outputs[{number}]))", timeout=30)
            assert read.output == "2001\n", (number, read)


async def test_a_look_reads_the_tail_of_a_cell_still_running(tmp_path: Path) -> None:
    async with _kernel(tmp_path) as build:
        ticket = str(
            await build.submit("import time\nfor i in range(15):\n    print(f'second {i}', flush=True)\n    time.sleep(0.2)")
        )
        running = await kernel_wait.wait(build, lambda state: "second 3" in state["output"], timeout=30)
        assert running.reason == "reached", running
        number = running.state["cell"]["number"]
        seen = await kernel_wait.look(build, f"Outputs[{number}].splitlines()[-2:]", timeout=10)
        assert seen.state["glance"]["status"] == "ok" and seen.state["cell"]["status"] == "running", seen
        assert "'second " in seen.output, seen
        finished = await kernel_wait.wait(build, kernel_wait.cell_finished(ticket), timeout=30)
        assert finished.reason == "reached", finished
        whole = await kernel_wait.look(build, f"Outputs[{number}]", timeout=10)
        assert whole.output.startswith("'second 0\\nsecond 1") and "second 14" in whole.output, whole


async def test_raw_keeps_the_escapes_and_the_index_shows_what_a_reader_sees(tmp_path: Path) -> None:
    async with _kernel(tmp_path) as build:
        colored = await kernel_wait.cell(build, r"print('\x1b[31mred\x1b[0m')", timeout=30)
        number = colored.state["cell"]["number"]
        read = await kernel_wait.cell(build, f"print(repr(Outputs.raw({number})), repr(Outputs[{number}]))", timeout=30)
        assert read.output == "'\\x1b[31mred\\x1b[0m\\n' 'red\\n'\n", read


async def test_a_look_or_a_number_never_run_is_a_key_error(tmp_path: Path) -> None:
    async with _kernel(tmp_path) as build:
        last = (await kernel_wait.cell(build, "1", timeout=30)).state["cell"]["number"]
        await kernel_wait.look(build, "print('look')", timeout=10)
        # 一眼带的号与下一格相同，可它不进历史；下一格还没交，这个号谁都没有。
        missing = await kernel_wait.look(
            build, f"try:\n    Outputs[{last + 1}]\nexcept KeyError:\n    print('KeyError')", timeout=10
        )
        assert missing.output == "KeyError\n", missing
        never = await kernel_wait.cell(build, "try:\n    Outputs[999]\nexcept KeyError:\n    print('KeyError')", timeout=30)
        assert never.output == "KeyError\n", never


async def test_outputs_belongs_to_the_kernel_not_to_the_namespace_listing(tmp_path: Path) -> None:
    async with _kernel(tmp_path) as build:
        await kernel_wait.cell(build, "mine = 1", timeout=30)
        who = await kernel_wait.cell(build, "%who", timeout=30)
        assert "mine" in who.output and "Outputs" not in who.output, who
        shown = await kernel_wait.cell(build, "Outputs", timeout=30)
        assert "Outputs[n]" in shown.output and "In[1] 到 In[" in shown.output, shown
