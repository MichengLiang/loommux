"""交付规则：看得见的字、o200k 的 token 数与上界、提示语（docs/reference/spec.rst 的“醒来那一页”）。"""

from kernel_wait.contract import delivery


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


def test_a_cell_prompt_points_at_its_history_or_at_the_slot_when_it_has_no_number() -> None:
    assert "Outputs[7]" in delivery.omitted_cell("x", 7) and "history(7, 7)" in delivery.omitted_cell("x", 7)
    assert "kernel 对象的 output 上" in delivery.omitted_cell("x", None)


def test_a_watch_prompt_says_how_to_register_it_for_full_output() -> None:
    assert delivery.omitted_watch("x", "test").splitlines()[1:] == [
        '原文在 kernel 对象的 watches["test"]["output"] 上，同名的新监视登记时覆盖它。',
        '要一次读完，登记时写 watches.start("test", …, full_output=True)。',
    ]
