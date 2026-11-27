"""kernel 里的记录器（``kernel_wait.history``）：每一格的完整输出写进这一生的历史库。

设计见 docs/explanation/design.rst 的“这一生的历史”。

起真实的守护者与 kernel；库用 IPython 的 ``HistoryAccessor`` 从外面读，与守护者以后读它的办法一样。
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import anyio
import pytest
from hypermorph import ObjectHandle, PythonClient, Runtime
from IPython.core.history import HistoryAccessor

import kernel_wait

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


def nobody_stops() -> None:
    pass


@asynccontextmanager
async def _build(tmp_path: Path) -> AsyncIterator[tuple[ObjectHandle[Any], Path]]:
    async with Runtime() as runtime, kernel_wait.daemon(runtime, nobody_stops) as keeper, PythonClient.local(runtime) as client:
        await runtime.submit(keeper.create, "build", str(tmp_path))
        build = await client.get("build")
        assert (await kernel_wait.wait(build, kernel_wait.is_idle, timeout=30)).reason == "reached"
        woke = await kernel_wait.cell(build, "print(get_ipython().history_manager.hist_file)", timeout=30)
        yield build, Path(woke.output.strip())


def _rows(path: Path) -> list[tuple[int, str, str | None]]:
    with HistoryAccessor(hist_file=str(path)) as history:
        session = history.get_last_session_id()
        assert session is not None
        return [(line, source, output) for _, line, (source, output) in history.get_range(session, 1, None, output=True)]


async def _stored(path: Path, mark: str, *, until: str | None = None) -> str | None:
    """输入里带着 ``mark`` 的那一格存下的输出；给了 ``until`` 时等到它出现在输出里（``until=""``：等到这一格写下）。"""

    with anyio.fail_after(10):
        while True:
            found = [output for _, source, output in _rows(path) if mark in source]
            if found and (until is None or (found[0] is not None and until in found[0])):
                return found[0]
            # 等的是 kernel 里另一个线程写下的文件，没有可以等的事件。
            await anyio.sleep(0.05)


async def test_each_cell_keeps_the_same_output_as_the_kernel_object(tmp_path: Path) -> None:
    cells = [
        'import sys\nprint("out_1"); print("err_1", file=sys.stderr)',
        'import asyncio\nawait asyncio.sleep(0)\nprint("async_2")',
        'from IPython.display import display\ndisplay("disp_3")\n41 + 1',
        'print("before_4")\n1/0',
        "!echo bang_5",
        "%%bash\necho bash_6; echo bash_err_6 >&2",
    ]
    async with _build(tmp_path) as (build, path):
        for number, source in enumerate(cells, start=1):
            woke = await kernel_wait.cell(build, source, timeout=30)
            assert woke.state["cell"]["status"] in ("ok", "error"), woke
            assert woke.output, woke
            mark = source.splitlines()[-1]
            assert await _stored(path, mark, until=woke.output[-8:]) == woke.output, number


async def test_looks_watches_and_the_environment_stay_out_of_the_history(tmp_path: Path) -> None:
    async with _build(tmp_path) as (build, path):
        assert (await kernel_wait.look(build, 'print("look_out"); 7', timeout=30)).state["glance"]["status"] == "ok"
        source = (
            "from kernel_wait import notify\n"
            "async def w():\n"
            '    print("watch_says")\n'
            'watches.start("w", w())\n'
            'notify("env_says")\n'
            'print("cell_says")'
        )
        woke = await kernel_wait.cell(build, source, timeout=30)
        assert woke.notices == ["env_says"], woke
        assert (await kernel_wait.wait(build, kernel_wait.watch_finished("w"), timeout=30)).reason == "reached"
        assert await _stored(path, "cell_says", until="cell_says") == "cell_says\n"
        rows = _rows(path)
        assert not any("look_out" in f"{source}{output}" for _, source, output in rows), rows
        assert not any("watch_says" in (output or "") for _, _, output in rows), rows


async def test_output_arriving_after_the_cell_finished_is_appended(tmp_path: Path) -> None:
    source = 'import threading, time\nthreading.Thread(target=lambda: (time.sleep(0.5), print("late_7"))).start()\nprint("early_7")'
    async with _build(tmp_path) as (build, path):
        woke = await kernel_wait.cell(build, source, timeout=30)
        assert woke.output == "early_7\n", woke
        # 之后不交新的请求：线程的打印归到最近一次请求，也就是这一格。
        assert await _stored(path, "early_7", until="late_7") == "early_7\nlate_7\n"


async def test_a_running_cell_is_written_only_when_it_finishes(tmp_path: Path) -> None:
    async with _build(tmp_path) as (build, path):
        ticket = str(await build.submit('import time\nprint("started_8", flush=True)\ntime.sleep(2)\nprint("ended_8")'))
        woke = await kernel_wait.wait(build, lambda state: "started_8" in state["output"], timeout=30)
        assert woke.reason == "reached", woke
        assert await _stored(path, "started_8") is None
        assert (await kernel_wait.wait(build, kernel_wait.cell_finished(ticket), timeout=30)).reason == "reached"
        assert await _stored(path, "started_8", until="ended_8") == "started_8\nended_8\n"


async def test_a_cell_that_prints_nothing_keeps_an_empty_output(tmp_path: Path) -> None:
    async with _build(tmp_path) as (build, path):
        await kernel_wait.cell(build, "quiet_9 = 1", timeout=30)
        assert await _stored(path, "quiet_9", until="") == ""
