"""交付规则：看得见的字、o200k 的 token 数与上界、提示语（:ref:`醒来那一页`）。"""

import pytest

from loommux.contract import delivery


def test_the_limit_is_8192_o200k_tokens_inclusive() -> None:
    # " x" 在 o200k_base 里是一个 token：上界上的那一段整段交出，多一个就不行。
    at_limit = " x" * delivery.LIMIT
    assert delivery.tokens(at_limit) == delivery.LIMIT
    assert delivery.deliver(at_limit, full_output=False) == (at_limit, True)
    assert delivery.deliver(at_limit + " x", full_output=False)[1] is False


def test_full_output_delivers_whole_whatever_the_size() -> None:
    assert delivery.deliver(" x" * 20_000, full_output=True)[1] is True


def test_tokens_are_counted_on_what_a_reader_sees() -> None:
    # 颜色不算；进度条重写的那几千遍也不算（实测：原样 55,901 token，看得见的 22）。
    colored = "\n".join(f"\x1b[1;31mE\x1b[0m   \x1b[31massert {i} == {i + 1}\x1b[0m  tests/test_x.py:{i}" for i in range(300))
    text, whole = delivery.deliver(colored, full_output=False)
    assert "\x1b" not in text and whole
    assert delivery.tokens(colored) > delivery.LIMIT >= delivery.tokens(text)


def test_special_token_spellings_are_ordinary_text() -> None:
    assert delivery.tokens("<|endoftext|>") > 1


def test_a_prompt_counts_lines_letters_and_size_of_the_visible_text() -> None:
    text = "数据\n" * 1000
    assert delivery.omitted_glance(text).splitlines()[0] == ("输出已省略：1,000 行，3,000 字，6.84 KiB；超过 8,192 token 的上限。")
    assert delivery.omitted_glance("x").splitlines()[0].startswith("输出已省略：1 行，1 字，1 B；")


@pytest.mark.parametrize(
    ("size", "written"),
    [(1023, "1,023 B"), (1024, "1 KiB"), (1536, "1.5 KiB"), (10 * 1024, "10 KiB"), (1024**2, "1 MiB")],
)
def test_the_size_is_written_in_the_largest_unit_it_reaches_without_trailing_zeros(size: int, written: str) -> None:
    assert f"{size:,} 字，{written}；" in delivery.omitted_glance("x" * size)


def test_a_prompt_for_an_output_with_pictures_counts_them_and_says_where_they_are() -> None:
    # 有图时各多说的那几处；别的行与没有图时一样。
    def added(pictured: str, plain: str) -> list[str]:
        return [line for line in pictured.splitlines() if line not in plain.splitlines()]

    summary = "输出已省略：1 行，1 字，1 B，2 张图；超过 8,192 token 的上限。"
    assert added(delivery.omitted_cell("x", None, 2), delivery.omitted_cell("x", None)) == [
        summary,
        "图在 kernel 对象的 output 上（Wakeup.parts），照先后与字排在一起。",
        "如果事先就知道要完整读（连字带图）：交格子时第一行写 %%loommux --full-output。",
    ]
    assert added(delivery.omitted_glance("x", 2), delivery.omitted_glance("x")) == [
        summary,
        "如果要完整读（连字带图）：再看一眼，第一行写 %%loommux --full-output。",
    ]
    assert added(delivery.omitted_watch("x", "test", 2), delivery.omitted_watch("x", "test")) == [
        summary,
        '如果这一次就要完整读：看一眼，第一行写 %%loommux --full-output，下面 print(await watches["test"].output())（图处是占位符）。',
        '如果事先就知道要完整读（连字带图）：登记时写 watches.start("test", …, full_output=True)。',
    ]


def test_a_cell_prompt_gives_one_ready_action_per_situation_or_points_at_the_slot_without_a_number() -> None:
    assert delivery.omitted_cell("x", 7).splitlines()[1:] == [
        "原文都在 Outputs[7] 里，不用重跑这一格。",
        "如果这一次就要完整读：交一格，第一行写 %%loommux --full-output，下面 print(Outputs[7])。",
        '如果不确定要不要全读：先交一格用 Python 找位置，例如 Outputs[7].splitlines()[-40:]、[l for l in Outputs[7].splitlines() if "Error" in l]，'
        "再读需要的那一段。",
        "如果事先就知道要完整读：交格子时第一行写 %%loommux --full-output。",
    ]
    assert delivery.omitted_cell("x", None).splitlines()[1:] == [
        "这一格不在这一生的历史里：原文在 kernel 对象的 output 上（Wakeup.output），下一格会覆盖它。",
        "如果事先就知道要完整读：交格子时第一行写 %%loommux --full-output。",
    ]


def test_a_watch_prompt_reads_the_watch_itself_and_says_how_to_register_it_for_full_output() -> None:
    assert delivery.omitted_watch("x", "test").splitlines()[1:] == [
        '原文都在 await watches["test"].output() 里，不用重新登记。',
        "再交一格它就退场、读不到了，所以读它走看一眼；结局也在登记它的人手里（start 交回的 Watch 的 result）。",
        '如果这一次就要完整读：看一眼，第一行写 %%loommux --full-output，下面 print(await watches["test"].output())。',
        '如果不确定要不要全读：先在看一眼里用 Python 找位置，例如 (await watches["test"].output()).splitlines()[-40:]，再读需要的那一段。',
        '如果事先就知道要完整读：登记时写 watches.start("test", …, full_output=True)。',
    ]


def test_a_notice_without_pictures_reads_as_before() -> None:
    text = "row 1\n" * 3000
    assert delivery.omitted_cell(delivery.visible(text), 4).splitlines()[-1] == (
        "如果事先就知道要完整读：交格子时第一行写 %%loommux --full-output。"
    )
