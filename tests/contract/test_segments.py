"""一格的输出是一串分段：并进的规则，终端与按块的两种取法（:ref:`存：一串分段`、:ref:`取：各扇门各取所需`）。"""

import loommux
from loommux.contract import segments
from loommux.contract.segments import Display, Picture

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


def test_a_display_without_a_bitmap_joins_the_words_around_it() -> None:
    bare = Display(data={"text/plain": "<Table>"})
    assert segments.blocks(["a\n", bare, "b\n"]) == ["a\n<Table>\nb\n"]
