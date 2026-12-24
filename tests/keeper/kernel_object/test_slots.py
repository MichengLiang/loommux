"""格子与一眼的槽位：一次只放一格，新的覆盖旧的；产出原样留着，每来一截只追加一截（:ref:`kernel 对象只放此刻`）。

见 :ref:`交付：产出原样，交到读的人眼前那一次有上界`。

证明的规格：:ref:`状态 <kernel 对象::状态>`。
"""

from datetime import UTC, datetime

from hypermorph import StateUpdate
from puppets import puppet_kernel, refused, state
from states import said

from loommux.contract.events import CellFinished, CellOutput, CellRunning, Notice, WatchFinished, WatchOutput, WatchStarted
from loommux.contract.segments import Display


async def test_full_output_is_the_cells_own_contract_kept_on_its_slot() -> None:
    # 要不要全文是交格子的人说的：记在槽位上，任何人醒来看到这一格都照它交付。
    async with puppet_kernel() as puppet:
        handle = puppet.handle
        await handle.submit("print(1)", full_output=True)
        await handle.look("progress", full_output=True)
        now = await state(handle)
    assert now["cell"]["full_output"] is True and now["glance"]["full_output"] is True


async def test_a_cell_takes_the_slot_and_the_kernel_refuses_the_next_until_it_ends() -> None:
    async with puppet_kernel() as puppet:
        handle = puppet.handle
        assert await handle.submit("print(1)") == "cell-1"
        now = await state(handle)
        assert now["status"] == "busy" and now["cell"]["status"] == "queued"
        assert now["cell"]["source"] == "print(1)"
        assert "cell-1 还没跑完，跑完才能交下一格：用 wait 等它，或用 look 看一眼" in await refused(handle.submit, "2")
        assert "cell-1 还没开始执行" in await refused(handle.interrupt)

        # 开始以后有了格子号，拒收的话写的坐标与那一页上的相同。
        await puppet.hears(CellRunning("cell-1", 1))
        assert "In [1] 还没跑完" in await refused(handle.submit, "2")

        await puppet.hears(CellOutput("cell-1", "1\n"), CellFinished("cell-1", "error", "KeyboardInterrupt: "))
        now = await state(handle)
        assert now["status"] == "idle" and now["output"] == ["1\n"]
        assert now["cell"] == {
            "ticket": "cell-1",
            "number": 1,
            "source": "print(1)",
            "status": "error",
            "error": "KeyboardInterrupt: ",
            "full_output": False,
            "expectation": None,
            "started": None,
            "finished": None,
            "asleep": 0,
            "owed": False,
            "moved": None,
        }
        assert "没有正在执行的格子" in await refused(handle.interrupt)


async def test_a_new_cell_clears_the_slot_and_late_words_of_the_old_one_are_dropped() -> None:
    async with puppet_kernel() as puppet:
        handle = puppet.handle
        await handle.submit("a")
        await puppet.hears(Notice("这一格跑了 1.2 秒", wakes=False), CellFinished("cell-1", "ok", None))
        assert said((await state(handle))["notices"]) == ["这一格跑了 1.2 秒"]
        await handle.submit("b")
        await puppet.hears(CellOutput("cell-1", "late\n"))
        now = await state(handle)
        assert (now["cell"]["ticket"], now["output"], now["notices"]) == ("cell-2", [], [])


async def test_the_slots_keep_the_kernel_stamped_times() -> None:
    t0, t1, t2 = (datetime(2026, 11, 28, 12, 0, second, tzinfo=UTC) for second in (0, 1, 4))
    async with puppet_kernel() as puppet:
        handle = puppet.handle
        await handle.submit("x")
        await puppet.hears(
            CellRunning("cell-1", 1, t0),
            WatchStarted("w", "cell-1", False, t0),
            CellFinished("cell-1", "ok", None, t1),
            WatchFinished("w", "ok", None, t2),
        )
        now = await state(handle)
        assert (now["cell"]["started"], now["cell"]["finished"]) == (t0, t1)
        assert (now["watches"]["w"]["started"], now["watches"]["w"]["finished"]) == (t0, t2)


# 输出不裁：一格、一个监视没结束，它打印的都是此刻，整段在状态里；声明了追加，
# 观察者每次只收新长出来的一截：第一截新起一段，之后接在那一段末尾。每截六万字，三截越过旧日的十万字上界。

PIECES = [f"{number}" * 60_000 + "\n" for number in range(3)]


def _appends(path: tuple[str, ...]) -> list[tuple[str, tuple[str, ...], str]]:
    return [("append", path if index == 0 else (*path, "0"), piece) for index, piece in enumerate(PIECES)]


async def test_a_long_cell_output_stays_whole_and_each_piece_is_one_append() -> None:
    async with puppet_kernel() as puppet:
        handle = puppet.handle
        await handle.submit("x")
        await puppet.hears(CellRunning("cell-1", 1))
        async with handle.observe_frames() as frames:
            await anext(frames)
            for piece, expected in zip(PIECES, _appends(("output",)), strict=True):
                await puppet.hears(CellOutput("cell-1", piece))
                frame = await anext(frames)
                assert isinstance(frame, StateUpdate)
                assert [(op.kind, op.path, op.value) for op in frame.operations] == [expected]
        assert (await state(handle))["output"] == ["".join(PIECES)]


async def test_a_long_watch_output_stays_whole_and_each_piece_is_one_append() -> None:
    async with puppet_kernel() as puppet:
        handle = puppet.handle
        await puppet.hears(WatchStarted("train", None, False))
        async with handle.observe_frames() as frames:
            await anext(frames)
            for piece, expected in zip(PIECES, _appends(("watches", "train", "output")), strict=True):
                await puppet.hears(WatchOutput("train", piece))
                frame = await anext(frames)
                assert isinstance(frame, StateUpdate)
                assert [(op.kind, op.path, op.value) for op in frame.operations] == [expected]
        assert (await state(handle))["watches"]["train"]["output"] == ["".join(PIECES)]


async def test_a_picture_is_its_own_segment_and_the_words_after_it_start_the_next() -> None:
    # 一串分段：字接在末段上，一张图新起一段，图后的字又新起一段（:ref:`存：一串分段`）。
    figure = Display(data={"image/png": "iVBOR", "text/plain": "<Figure size 640x480 with 1 Axes>"})
    async with puppet_kernel() as puppet:
        handle = puppet.handle
        await handle.submit("x")
        await puppet.hears(CellRunning("cell-1", 1))
        async with handle.observe_frames() as frames:
            await anext(frames)
            operations = []
            for piece in ("epoch 1\n", figure, "done", "\n"):
                await puppet.hears(CellOutput("cell-1", piece))
                frame = await anext(frames)
                assert isinstance(frame, StateUpdate)
                operations += [(op.kind, op.path) for op in frame.operations]
        assert operations == [("append", ("output",)), ("append", ("output",)), ("append", ("output",)), ("append", ("output", "2"))]
        assert (await state(handle))["output"] == ["epoch 1\n", figure, "done\n"]


async def test_a_look_takes_its_own_slot_while_the_foreground_cell_runs() -> None:
    async with puppet_kernel() as puppet:
        handle = puppet.handle
        assert await handle.submit("train()") == "cell-1"
        assert await handle.look("progress") == "look-1"
        now = await state(handle)
        assert now["status"] == "busy" and now["cell"]["ticket"] == "cell-1"
        assert now["glance"] == {
            "ticket": "look-1",
            "number": None,
            "source": "progress",
            "status": "queued",
            "error": None,
            "full_output": False,
            "expectation": None,
            "started": None,
            "finished": None,
            "asleep": 0,
            "owed": False,
            "moved": None,
        }
        assert "正在看 look-1，等它看完再看" in await refused(handle.look, "x")

        await puppet.hears(
            CellRunning("look-1", 1),
            CellOutput("look-1", "'epoch 3/10'\n"),
            CellOutput("cell-1", "loss 0.4\n"),
            CellFinished("look-1", "ok", None),
        )
        now = await state(handle)
        assert now["glance"]["status"] == "ok" and now["glance_output"] == ["'epoch 3/10'\n"]
        assert now["output"] == ["loss 0.4\n"]
        # 一眼看完不动 status：前台这一格还在执行。
        assert now["status"] == "busy" and now["cell"]["status"] == "queued"

        assert await handle.look("x") == "look-2"
        now = await state(handle)
        assert now["glance"]["ticket"] == "look-2" and now["glance_output"] == []
        # 被覆盖的那一眼迟到的话放下。
        await puppet.hears(CellOutput("look-1", "late\n"))
        assert (await state(handle))["glance_output"] == []


async def test_a_cell_keeps_the_number_the_kernel_gave_it_and_a_look_has_none() -> None:
    """格子号取自源头（execute_input）；一眼带的号是下一格的，不记。"""

    async with puppet_kernel() as puppet:
        handle = puppet.handle
        await handle.submit("train()")
        await puppet.hears(CellRunning("cell-1", 7))
        await handle.look("progress")
        await puppet.hears(CellRunning("look-1", 8))
        now = await state(handle)
        assert (now["cell"]["number"], now["glance"]["number"]) == (7, None)
