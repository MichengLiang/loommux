"""输出超了上界时的提示语，照它写的做就拿得回原文（:ref:`交付：产出原样，交到读的人眼前那一次有上界`）。

提示语按读的人的处境分路，“这一次就要完整读”那一句写着一段现成的代码。这里起真实的守护者、门与 kernel，从醒来那一页的
提示语里把那段代码与它指的门（交一格、看一眼）原样抠出来，照它做，核对交回的是全文：提示语改了措辞、指错了地方，这几条当场失败。

证明的规格：:ref:`醒来那一页 <loommux 规格::醒来那一页>`。
"""

import re

import pytest

import loommux

# 3,000 行、每行四十多个字：远超 8,192 token，一定换成提示语。照提示语 print 出来的原文，末尾多 print 自己的一个换行。
BIG = 'for i in range(3000): print(f"line {i:04d} " + "x" * 40)'
WHOLE = "".join(f"line {i:04d} {'x' * 40}\n" for i in range(3000))


def _this_time(page: str) -> tuple[str, str]:
    """提示语里“这一次就要完整读”那一句：它指的门（交一格、看一眼或再看一眼），与第一行的格子头、下面那一行。"""

    found = re.search(
        r"如果(?:这一次就)?要完整读：(交一格|看一眼|再看一眼)，第一行写 (%%loommux --full-output)(?:，下面 (.+?))?(?:（图处是占位符）)?。$",
        page,
        re.M,
    )
    assert found is not None, page
    door, header, body = found.groups()
    return door, header if body is None else f"{header}\n{body}"


@pytest.mark.integration
async def test_a_cell_over_the_limit_is_read_whole_by_the_cell_its_prompt_gives(daemon) -> None:
    # 提示语出现时那一格已经跑完，主壳空着：路走交一格，读它的这一格进历史也无妨。
    async with daemon() as hosted:
        build = await hosted.kernel()
        page = repr(await loommux.cell(build, BIG, timeout=30, silence=30))
        assert "输出已省略：3,000 行" in page, page
        door, code = _this_time(page)
        assert door == "交一格", page
        woke = await loommux.cell(build, code, timeout=30, silence=30)
        assert woke.output == WHOLE + "\n"
        # 只读 Outputs[n]、不写格子头，交回的那一页又被换成提示语：两样要写在一起。
        again = repr(await loommux.cell(build, "print(Outputs[1])", timeout=30, silence=30))
        assert "输出已省略" in again, again


@pytest.mark.integration
async def test_a_look_over_the_limit_is_read_whole_by_looking_again_as_its_prompt_says(daemon) -> None:
    async with daemon() as hosted:
        build = await hosted.kernel()
        page = repr(await loommux.look(build, BIG, timeout=30, silence=30))
        assert "输出已省略：3,000 行" in page, page
        door, header = _this_time(page)
        assert (door, header) == ("再看一眼", "%%loommux --full-output")
        woke = await loommux.look(build, f"{header}\n{BIG}", timeout=30, silence=30)
        assert woke.output == WHOLE


@pytest.mark.integration
async def test_a_watch_over_the_limit_is_read_whole_through_the_watch_itself(daemon) -> None:
    # 监视的原文在守护者那一侧：kernel 里的 Kernels 要连回它，所以先开门。
    async with daemon(door=True) as hosted:
        build = await hosted.kernel()
        start = f"async def chatty():\n    {BIG}\nwatches.start('chatty', chatty());"
        page = repr(await loommux.cell(build, start, watches=("chatty",), timeout=30, silence=30))
        assert "watch chatty" in page and "输出已省略：3,000 行" in page, page
        # 再交一格它就退场，原文读不到了：路走看一眼。
        door, code = _this_time(page)
        assert door == "看一眼", page
        woke = await loommux.look(build, code, timeout=30, silence=30)
        assert woke.output == WHOLE + "\n"


@pytest.mark.integration
async def test_a_watch_replaced_under_its_name_says_so_instead_of_reading_the_new_one(daemon) -> None:
    async with daemon(door=True) as hosted:
        build = await hosted.kernel()
        first = "async def say(word):\n    print(word)\nold = watches.start('w', say('old'));"
        await loommux.cell(build, first, watches=("w",), timeout=30, silence=30)
        # cell 在监视结束时就醒（wait -n），登记它的那一格可能还差一点收尾：等它空闲再交下一格。
        assert (await loommux.wait(build, loommux.is_idle, timeout=30)).reason == "reached"
        await loommux.cell(build, "watches.start('w', say('new'));", watches=("w",), timeout=30, silence=30)
        # 在看一眼里读：再交一格，结束的 w 可能随之退场（它在那一格里结束时）；看一眼不交格子。
        woke = await loommux.look(
            build,
            "print(await watches['w'].output(), end='')\ntry:\n    await old.output()\nexcept LookupError as e:\n    print(e)",
            timeout=30,
            silence=30,
        )
        assert woke.output == "new\n监视 'w' 的名字下已经是后来登记的那一个，守护者那里只留着它的输出\n", woke
