"""一格的输出是一串分段：并进的规则、终端与按块的两种取法、醒来那一页的两种样子。

纯函数与手写的状态，不起 kernel（:ref:`存：一串分段`、:ref:`取：各扇门各取所需`、:ref:`交付：一格整段去留`）。
"""

from typing import Any

import IPython.display
import pytest

import loommux
from loommux.contract import delivery, segments
from loommux.contract.segments import Display, Picture
from loommux.observer.page import Wakeup

FIGURE = Display(data={"image/png": "iVBOR", "text/plain": "<Figure size 640x480 with 1 Axes>"})
PIL = Display(data={"image/jpeg": "/9j/", "image/png": "iVBOR", "text/plain": "<PIL.Image.Image image mode=RGB size=8x8>"})


def test_words_join_the_last_segment_and_a_picture_starts_a_new_one() -> None:
    parts: list[segments.Segment] = []
    for piece in ("a", "b\n", FIGURE, "", "c\n"):
        segments.append(parts, piece)
    assert parts == ["ab\n", FIGURE, "c\n"]
    # 两串接起来，接缝处的字接上；图的 bundle 拷一份，改交出去的那一份不动来处。
    joined = segments.joined(["x"], ["y", FIGURE])
    assert joined == ["xy", FIGURE]
    picture = joined[1]
    assert not isinstance(picture, str)
    picture["data"]["image/png"] = "changed"
    assert FIGURE["data"]["image/png"] == "iVBOR"


def test_the_terminal_writes_each_picture_as_its_text_and_blocks_split_only_where_the_modality_changes() -> None:
    parts: list[segments.Segment] = ["epoch 1\n", FIGURE, PIL, "done\n"]
    assert segments.terminal(parts) == "epoch 1\n<Figure size 640x480 with 1 Axes>\n<PIL.Image.Image image mode=RGB size=8x8>\ndone\n"
    assert segments.blocks(parts) == [
        "epoch 1\n",
        Picture("image/png", "iVBOR", "<Figure size 640x480 with 1 Axes>"),
        Picture("image/png", "iVBOR", "<PIL.Image.Image image mode=RGB size=8x8>"),
        "done\n",
    ]
    # 没有 text/plain 的图，占位符写它带的位图的 MIME 类型。
    bare = Display(data={"image/webp": "UklG"})
    assert segments.terminal([bare]) == "<image/webp>\n"
    assert segments.blocks([bare]) == [Picture("image/webp", "UklG", "<image/webp>")]
    assert segments.pictures(parts) == 2
    assert loommux.as_text(parts) == segments.terminal(parts)


def page(output: list[Any], **cell: Any) -> Wakeup:
    state = {
        "status": "idle",
        "cell": {"ticket": "cell-1", "number": 4, "source": "x", "status": "ok", "error": None, "full_output": False} | cell,
        "output": output,
        "watches": {},
        "notices": [],
    }
    return Wakeup("reached", state)


def test_the_terminal_page_is_the_text_and_the_blocks_carry_the_pictures_in_order() -> None:
    woke = page(["epoch 1\n", FIGURE, "done\n"])
    assert repr(woke) == "In [4]:\nepoch 1\n<Figure size 640x480 with 1 Axes>\ndone"
    assert woke.output == "epoch 1\n<Figure size 640x480 with 1 Axes>\ndone\n"
    assert woke.parts == ["epoch 1\n", FIGURE, "done\n"]
    # 第一行的元信息并进第一个文字块；图自成一块；不出空的文字块。
    assert woke.blocks() == ["In [4]:\nepoch 1", Picture("image/png", "iVBOR", "<Figure size 640x480 with 1 Axes>"), "done"]


def test_a_page_starting_with_a_picture_keeps_its_head_and_its_notices_in_their_own_blocks() -> None:
    woke = page([FIGURE])
    woke.state["notices"].append("可用内存 1.9G")
    assert woke.blocks() == [
        "In [4]:",
        Picture("image/png", "iVBOR", "<Figure size 640x480 with 1 Axes>"),
        "<notice>\n可用内存 1.9G\n</notice>",
    ]


def test_a_carriage_return_before_a_picture_reads_the_same_as_before() -> None:
    # 进度条以回车结尾、紧接着一张图：终端那一页对整串剥一次，图的占位符另起一行，与只有字时逐字相同。
    woke = page(["50%|#####\r", FIGURE, "done\n"])
    assert repr(woke).splitlines()[1:] == ["<Figure size 640x480 with 1 Axes>", "done"]
    # 按块时每个文字块各自剥：回车只盖本块里的行。
    assert woke.blocks()[0] == "In [4]:\n50%|#####"


def test_over_the_limit_the_whole_cell_with_its_pictures_becomes_the_notice() -> None:
    rows = "row 1\n" * 3000
    woke = page([rows, FIGURE, rows])
    blocks = woke.blocks()
    assert all(isinstance(block, str) for block in blocks) and len(blocks) == 1
    lines = repr(woke).splitlines()
    assert lines[1].startswith("输出已省略：6,001 行") and "1 张图" in lines[1], lines[1]
    assert any("Outputs.raw(4)" in line for line in lines), lines
    assert lines[-1] == "如果事先就知道要完整读（连字带图）：交格子时第一行写 %%loommux --full-output。"
    # --full-output：整格连图交出。
    whole = page([rows, FIGURE, rows], full_output=True).blocks()
    assert [type(block).__name__ for block in whole] == ["str", "Picture", "str"]


SHOWN = Picture("image/png", "iVBOR", "<Figure size 640x480 with 1 Axes>")
ENDED = {"status": "ok", "output": [FIGURE], "error": None, "full_output": False, "ticket": "cell-1"}


@pytest.mark.parametrize(
    ("said", "head"),
    [
        ({"slot": "glance"}, "看一眼:"),
        ({"watches": ("train",)}, "watch train:"),
        ({"ticket": "cell-0", "entry": ENDED | {"number": 3, "notices": []}}, "In [3] · 之后 In [4] 已交进来:"),
    ],
    ids=["look", "named-watch", "recalled-cell"],
)
def test_a_picture_is_its_own_block_whatever_the_page_draws(said: dict[str, Any], head: str) -> None:
    woke = page([])
    woke.state.update(glance=ENDED, glance_output=[FIGURE], watches={"train": ENDED})
    assert Wakeup("reached", woke.state, **said).blocks() == [head, SHOWN]


def test_a_picture_in_a_letter_stands_inside_the_envelope_as_its_own_block() -> None:
    woke = page(["done\n"])
    woke.state["watches"]["train"] = ENDED | {"belongs": "cell-1"}
    assert woke.blocks() == ["In [4]:\ndone\n<notice>\n📬 watch train:", SHOWN, "</notice>"]


def test_a_display_without_a_bitmap_joins_the_words_around_it() -> None:
    bare = Display(data={"text/plain": "<Table>"})
    assert segments.blocks(["a\n", bare, "b\n"]) == ["a\n<Table>\nb\n"]


def test_a_notice_without_pictures_reads_as_before() -> None:
    text = "row 1\n" * 3000
    assert delivery.omitted_cell(delivery.visible(text), 4).splitlines()[-1] == (
        "如果事先就知道要完整读：交格子时第一行写 %%loommux --full-output。"
    )


def test_ipython_shows_the_page_block_by_block(monkeypatch: pytest.MonkeyPatch) -> None:
    # 托管它的 kernel 再经 MCP 交出去时，图一路到达读的人眼前：字与图照块依次显示。
    shown: list[Any] = []
    monkeypatch.setattr(IPython.display, "display", lambda data, raw: shown.append((data, raw)))
    page(["epoch 1\n", FIGURE, "done\n"])._ipython_display_()
    assert all(raw for _, raw in shown)
    assert [data for data, _ in shown] == [
        {"text/plain": "In [4]:\nepoch 1"},
        {"image/png": "iVBOR", "text/plain": "<Figure size 640x480 with 1 Axes>"},
        {"text/plain": "done"},
    ]
