"""``Out``：kernel 里读这一生每一格的输出。起真实的守护者与 kernel。

设计见 :ref:`在 kernel 里读这一生的输出`、:ref:`回看：Out`。"""

from types import SimpleNamespace
from typing import Any, cast

import pytest
from becoming import becomes
from cells import ran
from gates import GateFactory
from keepers import KernelFactory

import loommux
from loommux.in_kernel import history as recorder
from loommux.in_kernel.prelude import outputs


def test_without_a_recorder_the_name_is_left_alone_and_the_reason_is_told(monkeypatch: pytest.MonkeyPatch) -> None:
    # 名字没换，它就仍是 IPython 给值缓存起的别名；换上一个什么都读不到的，用的人才摸不着头脑。
    monkeypatch.setattr(recorder, "_reader", None)
    pushed: list[object] = []
    shell = cast("Any", SimpleNamespace(push=lambda *names, **_: pushed.append(names)))
    with pytest.raises(RuntimeError, match="没有加载成"):
        outputs.load_ipython_extension(shell)
    assert not pushed


async def test_the_previous_cell_is_there_right_after_cell_wakes(idle_kernel: KernelFactory) -> None:
    # 以前紧接着去读历史库，30 次里 22 次还没写下：记录线程与守护者的读者各自收到收尾消息。经收件箱读，一次不缺。
    async with idle_kernel() as build:
        for _ in range(20):
            printed = await loommux.cell(build, "print('A' * 2000)", done_within=30)
            number = printed.state["cell"]["number"]
            read = await loommux.cell(build, f"print(len(Out[{number}]))", done_within=30)
            assert read.output == "2001\n", (number, read)


async def test_a_look_reads_the_tail_of_a_cell_still_running(idle_kernel: KernelFactory, gate: GateFactory) -> None:
    # 打印到一半停在闸门上：一眼读末尾时它一定还在跑，不赌一眼落在它跑完之前。
    halfway = gate("halfway")
    source = (
        "for i in range(4):\n    print(f'second {i}', flush=True)\n"
        + halfway.holds
        + "for i in range(4, 15):\n    print(f'second {i}', flush=True)\n"
    )
    async with idle_kernel() as build:
        ticket = str(await build.submit(source))
        running = await becomes(build, lambda state: "second 3" in loommux.as_text(state["output"]))
        number = running["cell"]["number"]
        try:
            seen = await loommux.look(build, f"Out[{number}].splitlines()[-2:]", done_within=10)
            assert seen.state["glance"]["status"] == "ok" and seen.state["cell"]["status"] == "running", seen
            assert seen.output == "['second 2', 'second 3']\n", seen
        finally:
            halfway.open()
        await becomes(build, loommux.cell_finished(ticket))
        # 作为最后一个表达式时照原文显示：它是一份输出，不带引号、不把换行写成 \n。
        whole = await loommux.look(build, f"Out[{number}]", done_within=10)
        assert whole.output.startswith("second 0\nsecond 1\n") and "second 14" in whole.output, whole


async def test_raw_keeps_the_escapes_and_the_index_shows_what_a_reader_sees(idle_kernel: KernelFactory) -> None:
    async with idle_kernel() as build:
        colored = await loommux.cell(build, r"print('\x1b[31mred\x1b[0m')", done_within=30)
        number = colored.state["cell"]["number"]
        read = await loommux.cell(build, f"print(repr(Out.raw({number})), repr(Out[{number}]))", done_within=30)
        assert read.output == "['\\x1b[31mred\\x1b[0m\\n'] 'red\\n'\n", read


async def test_out_holds_every_cell_while_the_values_stay_in_the_underscores(idle_kernel: KernelFactory) -> None:
    # Out 原是值缓存 _oh 的别名；换成这一生的输出以后，只打印的那一格也有，值照旧在 _n、_、_oh，%history -o 照常。
    async with idle_kernel() as build:
        printed = (await loommux.cell(build, "print('hi')", done_within=30)).state["cell"]["number"]
        valued = (await loommux.cell(build, "print('then')\n41 + 1", done_within=30)).state["cell"]["number"]
        read = await loommux.cell(build, f"print(repr(Out[{printed}]), repr(Out[{valued}]), _{valued}, _oh[{valued}], _)", done_within=30)
        assert read.output == "'hi\\n' 'then\\n42\\n' 42 42 42\n", read
        history = await loommux.cell(build, f"%history -o -n {valued}", done_within=30)
        assert history.output.splitlines()[-1] == "42", history
        # 名字换回 Out，用的人带着字典的手感来：它是格子号到输出的映射；判断在不在只看号，True 不当成第 1 格。
        mapping = f"print({{{printed}, {valued}}} <= set(Out), {printed} in Out, 999 in Out, True in Out, len(Out) == len(list(Out)), Out.get(999))"
        assert (await loommux.cell(build, mapping, done_within=30)).output == "True True False False True None\n"
        # 清值缓存的正门只清 _oh：一格的输出照旧在 Out 里。
        await loommux.cell(build, "%reset -f out", done_within=30)
        after = await loommux.cell(build, f"print(repr(Out[{valued}]), dict(_oh))", done_within=30)
        assert after.output == "'then\\n42\\n' {}\n", after


async def test_out_as_the_last_expression_reads_as_the_output_itself(idle_kernel: KernelFactory) -> None:
    async with idle_kernel() as build:
        number = (await loommux.cell(build, "print('a')\nprint('b')", done_within=30)).state["cell"]["number"]
        shown = await loommux.cell(build, f"Out[{number}]", done_within=30)
        assert shown.output == "a\nb\n", shown
        # 只在显示这一处不同：repr() 照旧是标准的字面量。
        literal = await loommux.cell(build, f"print(repr(Out[{number}]))", done_within=30)
        assert literal.output == "'a\\nb\\n'\n", literal
        # 放进列表里照 repr 写：几份输出排在一起，要分得出边界。
        listed = await loommux.cell(build, f"[Out[{number}], Out[{number}]]", done_within=30)
        assert listed.output == "['a\\nb\\n', 'a\\nb\\n']\n", listed


_PICTURE = (
    "import base64, io\nfrom PIL import Image\nfrom IPython.display import display\n"
    "b = io.BytesIO(); Image.new('RGB', (4, 4), 'red').save(b, 'PNG')\n"
    "print('before')\ndisplay({'image/png': base64.b64encode(b.getvalue()).decode(), 'text/plain': '<red>'}, raw=True)\nprint('after')"
)


async def test_raw_hands_back_the_pictures_in_their_place_and_they_show_themselves(idle_kernel: KernelFactory) -> None:
    # Out[n] 是终端那一页：图处是它的 text/plain；raw 交回一串，图是会显示自己的 RichOutput（:ref:`回看：Out`）。
    async with idle_kernel() as build:
        drawn = await loommux.cell(build, _PICTURE, done_within=30)
        number = drawn.state["cell"]["number"]
        assert drawn.output == "before\n<red>\nafter\n", drawn
        read = await loommux.cell(
            build, f"print(repr(Out[{number}]))\nprint([type(p).__name__ for p in Out.raw({number})])", done_within=30
        )
        assert read.output == "'before\\n<red>\\nafter\\n'\n['str', 'RichOutput', 'str']\n", read
        # 在一眼里把那一张作为最后一个表达式，它就再显示一次：一眼的输出里又是那一张图。
        again = await loommux.look(build, f"Out.raw({number})[1]", done_within=10)
        (picture,) = [part for part in again.parts if not isinstance(part, str)]
        assert picture["data"]["text/plain"] == "<red>" and picture["data"]["image/png"].startswith("iVBOR"), again


async def test_a_look_or_a_number_never_run_is_a_key_error(idle_kernel: KernelFactory) -> None:
    async with idle_kernel() as build:
        last = (await loommux.cell(build, "1", done_within=30)).state["cell"]["number"]
        await loommux.look(build, "print('look')", done_within=10)
        # 一眼带的号与下一格相同，可它不进历史；下一格还没交，这个号谁都没有。
        missing = await loommux.look(build, f"try:\n    Out[{last + 1}]\nexcept KeyError:\n    print('KeyError')", done_within=10)
        assert missing.output == "KeyError\n", missing
        never = await loommux.cell(build, "try:\n    Out[999]\nexcept KeyError:\n    print('KeyError')", done_within=30)
        assert never.output == "KeyError\n", never


async def test_out_belongs_to_the_kernel_not_to_the_namespace_listing(idle_kernel: KernelFactory) -> None:
    async with idle_kernel() as build:
        await ran(build, "mine = 1")
        who = await loommux.cell(build, "%who", done_within=30)
        assert "mine" in who.output and "Out" not in who.output, who
        shown = await loommux.cell(build, "Out", done_within=30)
        assert "Out[n]" in shown.output and "Out[1] 到 Out[" in shown.output, shown
