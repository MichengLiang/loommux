"""回执一定发出（:ref:`回执一定发出`）：起真实的守护者与 kernel。

中断或异常冲出 ipykernel 的执行请求处理函数、回执还没发时，kernel 补一份，这一格以错误结束（loommux#026）。

证明的规格：:ref:`loommux 规格::kernel 里`、:ref:`kernel 进程 <loommux 规格::kernel 进程>`。
"""

import hashlib
import logging
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import anyio
import pytest
from gates import Gate
from hypermorph import ObjectHandle

import loommux
from loommux.in_kernel import reply
from loommux.in_kernel.interrupt import BEFORE_BODY
from loommux.in_kernel.reply import AFTER_BODY

# 开机文件：正文前后的几处各停一下。带记号的格子在 ipykernel 替 IPython 做输入转换时（stuck before）、IPython 的 _run_cell 自己再转换
# 一次时（stuck inside）、或组装回执的 finish_metadata 里（正文之后，stuck after）先写一扇门说“到了”，再等测试开另一扇；中断不来它就
# 不走。另一个记号让 finish_metadata 抛出。
_STOPS = """
import functools as _functools, os as _os, sys as _sys, time as _time

def _stop(reached):
    open(reached, "w").close()
    while not _os.path.exists({door!r}):
        _time.sleep(0.01)

_shell = get_ipython()
_transform = _shell.transform_cell

@_functools.wraps(_transform)
def _transforming(code, *args, **kwargs):
    if "# stuck before" in code or ("# stuck inside" in code and _sys._getframe(1).f_code.co_name == "_run_cell"):
        _stop({before!r})
    return _transform(code, *args, **kwargs)

_shell.transform_cell = _transforming
_finish = _shell.kernel.finish_metadata

@_functools.wraps(_finish)
def _finishing(parent, *args, **kwargs):
    code = parent["content"].get("code", "")
    if "# stuck after" in code:
        _stop({after!r})
    if "# explode after" in code:
        raise RuntimeError("finish_metadata exploded")
    return _finish(parent, *args, **kwargs)

_shell.kernel.finish_metadata = _finishing
"""


async def _stopped(build: ObjectHandle[Any], source: str, reached: Gate) -> Any:
    ticket = str(await build.submit(source))
    with anyio.fail_after(10):
        # 门是 kernel 里写下的文件，外部状态，只能隔一会儿看一眼。
        while not reached.path.exists():  # noqa: ASYNC110
            await anyio.sleep(0.01)
    reached.path.unlink()
    # 门说的是 kernel 到了那里；“开始执行”的消息这时可能还在去守护者的路上，守护者看到它以前照规矩拒收中断。
    running = await loommux.wait(
        build, lambda state: state["cell"]["ticket"] == ticket and state["cell"]["status"] == "running", timeout=10
    )
    assert running.reason == "reached", running
    await build.interrupt()
    woke = await loommux.wait(build, loommux.cell_finished(ticket), timeout=10)
    assert woke.reason == "reached", woke
    return woke


@pytest.mark.parametrize(
    ("content", "counted_to", "landed"),
    [
        ({"code": "x = 1"}, 7, "before"),
        ({"code": "x = 1"}, 8, "after"),
        # 不计号的执行：号不推进，从号上看不出正文跑没跑。
        ({"code": "x = 1", "store_history": False}, 7, "uncounted"),
        ({"code": "x = 1", "silent": True}, 7, "uncounted"),
        ({"code": "   \n"}, 7, "uncounted"),
    ],
)
def test_where_it_landed_is_read_from_the_cell_number_only_for_counted_cells(content: dict[str, Any], counted_to: int, landed: str) -> None:
    """处理函数开始时 IPython 的号是 7；冲出来时推进到了几，说明正文跑过没有。"""

    closing = reply._Closing(SimpleNamespace(execution_count=counted_to), reply._Sent())  # pyright: ignore[reportPrivateUsage, reportArgumentType]
    assert closing._landed({"content": content}, 7) == landed  # pyright: ignore[reportPrivateUsage]


async def _recorded(build: ObjectHandle[Any], number: int) -> str:
    """守护者那边读这一生的历史：这一格的输出写下了（记录线程与读者各自收尾，没有先后，所以有界地等），交回其中的字。"""

    with anyio.fail_after(10):
        while True:
            [entry] = await build.history(number, number)
            if entry["output"] is not None:
                return "".join(piece for piece in entry["output"] if isinstance(piece, str))
            await anyio.sleep(0.05)


async def test_a_cell_whose_handler_ends_without_a_reply_still_ends(tmp_path: Path, daemon, gate, caplog: pytest.LogCaptureFixture) -> None:
    before, after, door = gate("before"), gate("after"), gate("door")
    ran = tmp_path / "ran"
    startup = tmp_path / "stops.py"
    startup.write_text(_STOPS.format(door=str(door.path), before=str(before.path), after=str(after.path)))

    async with daemon(startup=[startup]) as hosted:
        build = await hosted.kernel()

        # 正文之前：IPython 还没占号。这一格以那句中断结束，正文没有执行；它是 In[n]，下一格是 In[n+1]，输出不混。
        source = f"# stuck before\nopen({str(ran)!r}, 'w').close()"
        cell = (await _stopped(build, source, before)).state["cell"]
        assert cell["status"] == "error", cell
        assert cell["error"] == f"KeyboardInterrupt: {BEFORE_BODY}", cell
        assert not ran.exists(), "中断落在正文之前，正文照样执行了"
        number = cell["number"]
        following = await loommux.cell(build, "print('next')", timeout=30)
        assert following.state["cell"]["number"] == number + 1, following
        # 原文进了历史。核对的这一格里不能出现记号（钩子会再停它），比摘要。
        digest = hashlib.sha256(source.encode()).hexdigest()
        checked = await loommux.cell(
            build,
            "import hashlib\n"
            f"print(hashlib.sha256(In[{number}].rstrip().encode()).hexdigest() == {digest!r}, "
            f"'KeyboardInterrupt' in Outputs[{number}], 'next' in Outputs[{number}])",
            timeout=30,
        )
        assert checked.output == "True True False\n", checked
        # 守护者那边的历史也记下了补了回执的这一格：记录器认得补发的回执，与 Outputs、醒来那一页是同一份。
        assert BEFORE_BODY in await _recorded(build, number)

        # 正文之后：代码跑完了，回执还没发。输出照在，结局是这一句中断。
        woke = await _stopped(build, "# stuck after\nprint('body ran')", after)
        cell = woke.state["cell"]
        assert cell["status"] == "error", cell
        assert cell["error"] == f"KeyboardInterrupt: {AFTER_BODY}", cell
        assert woke.output.startswith("body ran\n"), woke
        recorded = await _recorded(build, cell["number"])
        assert recorded.startswith("body ran\n") and AFTER_BODY in recorded, recorded

        # 冲出来的是异常：它自己的名字与话。
        exploded = await loommux.cell(build, "# explode after\nprint(1)", timeout=30)
        assert exploded.state["cell"]["status"] == "error", exploded
        assert exploded.state["cell"]["error"] == "RuntimeError: finish_metadata exploded", exploded

        # 之后照常接下一格。
        assert (await loommux.cell(build, "print('still here')", timeout=30)).output == "still here\n"

    supplied = [record for record in caplog.records if getattr(record, "event", None) == "cell.reply_supplied"]
    assert [(record.levelno, record.fields["landed"]) for record in supplied] == [  # pyright: ignore[reportAttributeAccessIssue]
        (logging.WARNING, "before"),
        (logging.WARNING, "after"),
        (logging.WARNING, "after"),
    ]


async def test_an_interrupt_inside_ipythons_own_transform_shows_nothing_of_the_insides(tmp_path: Path, daemon, gate) -> None:
    """loommux#028：IPython 还没交回结果就被打断，``post_run_cell`` 收到的是 None；挂在上面的各样都接得住，输出里只有那句中断。"""

    before, door, done = gate("before"), gate("door"), gate("done")
    startup = tmp_path / "stops.py"
    startup.write_text(_STOPS.format(door=str(door.path), before=str(before.path), after=str(gate("after").path)))
    body = "\n".join(f"    {line}" for line in done.awaits.splitlines())

    async with daemon(startup=[startup]) as hosted:
        build = await hosted.kernel()
        await loommux.cell(build, f"async def job():\n{body}\nwatches.start('w', job(), remind=600);", timeout=30)
        woke = await _stopped(build, "# stuck inside\nprint('body ran')", before)
        assert woke.state["cell"]["error"] == f"KeyboardInterrupt: {BEFORE_BODY}", woke
        assert "Error in callback" not in woke.output and "AttributeError" not in woke.output, woke.output
        assert "body ran" not in woke.output, woke.output
        # 这一格算结束了：在它以后、下一格以前结束的监视，留给下一格。
        done.open()
        assert (await loommux.wait(build, watches=["w"], timeout=20, silence=20)).reason == "reached"
        assert (await loommux.cell(build, "print(watches['w'].status)", timeout=30)).output == "ok\n"
