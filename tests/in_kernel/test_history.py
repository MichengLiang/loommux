"""kernel 里的记录器（``loommux.in_kernel.history``）：每一格的完整输出写进这一生的历史库，一串分段的 JSON。

设计见 :ref:`这一生的历史`、:ref:`回看：Out`。

起真实的守护者与 kernel；库用 IPython 的 ``HistoryAccessor`` 从外面读，与守护者以后读它的办法一样。
"""

import json
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import anyio
import pytest
from becoming import becomes
from cells import ran
from gates import GateFactory
from hypermorph import ObjectHandle
from IPython.core.history import HistoryAccessor
from keepers import KernelFactory
from logbook import records
from project import copied

import loommux
from loommux.keeper.life import code


@asynccontextmanager
async def _build(idle_kernel: KernelFactory) -> AsyncIterator[tuple[ObjectHandle[Any], Path]]:
    async with idle_kernel() as build:
        woke = await ran(build, "print(get_ipython().history_manager.hist_file)")
        yield build, Path(woke.output.strip())


def _rows(path: Path) -> list[tuple[int, str, list[Any] | None]]:
    with HistoryAccessor(hist_file=str(path)) as history:
        session = history.get_last_session_id()
        assert session is not None
        rows = history.get_range(session, 1, None, output=True)
        return [(line, source, None if output is None else json.loads(output)) for _, line, (source, output) in rows]


async def _stored(path: Path, mark: str, *, until: str | None = None) -> list[Any] | None:
    """输入里带着 ``mark`` 的那一格存下的输出；给了 ``until`` 时等到它出现在输出里（``until=""``：等到这一格写下）。"""

    with anyio.fail_after(10):
        while True:
            found = [output for _, source, output in _rows(path) if mark in source]
            if found and (until is None or (found[0] is not None and until in loommux.as_text(found[0]))):
                return found[0]
            # 等的是 kernel 里另一个线程写下的文件，没有可以等的事件。
            await anyio.sleep(0.05)


async def test_each_cell_keeps_the_same_output_as_the_kernel_object(idle_kernel: KernelFactory) -> None:
    cells = [
        'import sys\nprint("out_1"); print("err_1", file=sys.stderr)',
        'import asyncio\nawait asyncio.sleep(0)\nprint("async_2")',
        'from IPython.display import display\ndisplay("disp_3")\n41 + 1',
        'print("before_4")\n1/0',
        "!echo bang_5",
        "%%bash\necho bash_6; echo bash_err_6 >&2",
    ]
    async with _build(idle_kernel) as (build, path):
        for number, source in enumerate(cells, start=1):
            woke = await loommux.cell(build, source, done_within=30)
            assert woke.state["cell"]["status"] in ("ok", "error"), woke
            assert woke.output, woke
            mark = source.splitlines()[-1]
            assert await _stored(path, mark, until=woke.output[-8:]) == woke.parts, number


async def test_pictures_from_pil_and_matplotlib_go_into_the_history_and_later_cells_follow(idle_kernel: KernelFactory) -> None:
    # PIL 与 matplotlib 交给展示的图是 bytes，打包发出时才编成 base64：记录线程照线上的样子打包，存下的与 kernel 对象上的
    # 同一份，之后的格子照常进历史（loommux#016：原来第一张图就让记录线程死掉）。
    cells = [
        'from PIL import Image\nprint("pil_before")\ndisplay(Image.new("RGB", (6, 4), "orange"))',
        '%matplotlib inline\nimport matplotlib.pyplot as plt\nplt.plot([1, 3, 2]); plt.show()\nprint("plot_after")',
        'print("text_after_pictures")',
    ]
    async with _build(idle_kernel) as (build, path):
        for number, source in enumerate(cells, start=1):
            woke = await ran(build, source)
            assert await _stored(path, source.splitlines()[-1], until="") == woke.parts, number
        pictures = [part for _, _, output in _rows(path) for part in output or [] if isinstance(part, dict)]
        assert len(pictures) == 2, pictures
        assert all(isinstance(part["data"]["image/png"], str) for part in pictures), pictures


def _unrecorded(word: dict[str, Any]) -> bool:
    return "没记全" in word["text"] and "disk said no" in word["text"]


async def test_a_cell_the_recorder_cannot_write_is_reported_and_the_next_one_is_kept(
    idle_kernel: KernelFactory, caplog: pytest.LogCaptureFixture
) -> None:
    # 写库失败一次（打桩）：记录线程不停，环境的话说一次哪一格没记全，下一格照常进历史（loommux#016）；看守的人从
    # 守护者的日志拿到同一件事与回溯（docs/explanation/logs.rst 的 history.unrecorded）。
    breaking = (
        "import loommux.in_kernel.history as recorder\n"
        "real = recorder._write\n"
        "def once(*args):\n"
        "    recorder._write = real\n"
        '    raise RuntimeError("disk said no")\n'
        "recorder._write = once\n"
        'print("lost_cell")'
    )
    async with _build(idle_kernel) as (build, path):
        await ran(build, breaking)

        def reported(state: Any) -> bool:
            # 记录线程在那一格之后写库：它结束以后才说的那句在信箱里，交下一格时送到。
            return any(_unrecorded(word) for word in [*state["notices"], *state["mailbox"]])

        now = await becomes(build, reported)
        # 不改变谁正在等的事：不叫醒人。
        assert [word["wakes"] for word in [*now["notices"], *now["mailbox"]] if _unrecorded(word)] == [False]
        await ran(build, 'print("kept_cell")')
        assert await _stored(path, "kept_cell", until="kept_cell") == ["kept_cell\n"]
    unrecorded = records(caplog, "history.unrecorded")
    assert [(record.levelno, record.origin, record.fields["kernel"]) for record in unrecorded] == [(logging.WARNING, "kernel 1", "1")]  # pyright: ignore[reportAttributeAccessIssue]
    assert "RuntimeError: disk said no" in str(unrecorded[0].exc_text)


async def test_the_history_is_kept_when_out_does_not_load(
    idle_kernel: KernelFactory, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """记录器不靠 ``Out``（:ref:`能力认识水电，水电不认识能力`）：那个扩展坏了，``Out`` 仍是值缓存的别名，每一格的输出照样进历史。"""

    package = copied(tmp_path / "src")
    (package / "in_kernel" / "prelude" / "outputs.py").write_text("raise RuntimeError('broken')\n")
    monkeypatch.setattr(code, "PACKAGE", package)
    async with _build(idle_kernel) as (build, path):
        woke = await ran(build, "print(Out is _oh)")
        assert woke.output == "True\n", woke
        assert await _stored(path, "Out is _oh", until="True") == ["True\n"]


async def test_looks_watches_and_the_environment_stay_out_of_the_history(idle_kernel: KernelFactory) -> None:
    async with _build(idle_kernel) as (build, path):
        assert (await loommux.look(build, 'print("look_out"); 7', done_within=30)).state["glance"]["status"] == "ok"
        source = (
            "from loommux import notify\n"
            "async def w():\n"
            '    print("watch_says")\n'
            'watches.start("w", w())\n'
            'notify("env_says")\n'
            'print("cell_says")'
        )
        woke = await loommux.cell(build, source, done_within=30)
        assert woke.notices == ["env_says"], woke
        await becomes(build, loommux.watch_finished("w"))
        assert await _stored(path, "cell_says", until="cell_says") == ["cell_says\n"]
        rows = _rows(path)
        assert not any("look_out" in f"{source}{loommux.as_text(output or [])}" for _, source, output in rows), rows
        assert not any("watch_says" in loommux.as_text(output or []) for _, _, output in rows), rows


async def test_output_arriving_after_the_cell_finished_is_appended(idle_kernel: KernelFactory, gate: GateFactory) -> None:
    # 线程等测试放行才打印：这一格结束时它一定还没打印，不赌它睡得比格子跑得久。
    late = gate("late")
    body = "".join(f"    {line}\n" for line in late.holds.splitlines())
    source = f'import threading\ndef late():\n{body}    print("late_7")\nthreading.Thread(target=late).start()\nprint("early_7")'
    async with _build(idle_kernel) as (build, path):
        woke = await loommux.cell(build, source, done_within=30)
        assert woke.output == "early_7\n", woke
        late.open()
        # 之后不交新的请求：线程的打印归到最近一次请求，也就是这一格。迟到的接在末段的字上，不出两段相邻的字。
        assert await _stored(path, "early_7", until="late_7") == ["early_7\nlate_7\n"]


async def test_a_running_cell_is_written_only_when_it_finishes(idle_kernel: KernelFactory, gate: GateFactory) -> None:
    # 打印一行以后停在闸门上：读库时它一定还在跑。
    held = gate("running")
    async with _build(idle_kernel) as (build, path):
        ticket = str(await build.submit('print("started_8", flush=True)\n' + held.holds + 'print("ended_8")'))
        await becomes(build, lambda state: "started_8" in loommux.as_text(state["output"]))
        try:
            assert await _stored(path, "started_8") is None
        finally:
            held.open()
        await becomes(build, loommux.cell_finished(ticket))
        assert await _stored(path, "started_8", until="ended_8") == ["started_8\nended_8\n"]


async def test_a_cell_that_prints_nothing_keeps_an_empty_output(idle_kernel: KernelFactory) -> None:
    async with _build(idle_kernel) as (build, path):
        await ran(build, "quiet_9 = 1")
        assert await _stored(path, "quiet_9", until="") == []


async def test_a_picture_is_stored_in_its_place_among_the_words(idle_kernel: KernelFactory) -> None:
    # 图与前后的字按先后成一串；迟到的字接在图后面的那一段上。
    source = (
        "import base64, io\nfrom PIL import Image\nfrom IPython.display import display\n"
        "b = io.BytesIO(); Image.new('RGB', (4, 4), 'red').save(b, 'PNG')\n"
        "print('before_10')\ndisplay({'image/png': base64.b64encode(b.getvalue()).decode(), 'text/plain': '<red>'}, raw=True)\n"
        "print('after_10')"
    )
    async with _build(idle_kernel) as (build, path):
        woke = await loommux.cell(build, source, done_within=30)
        stored = await _stored(path, "after_10", until="after_10")
        assert stored == woke.parts, woke
        assert stored is not None and len(stored) == 3
        before, picture, after = stored
        assert (before, after) == ("before_10\n", "after_10\n")
        assert picture["data"]["text/plain"] == "<red>" and picture["data"]["image/png"].startswith("iVBOR")
