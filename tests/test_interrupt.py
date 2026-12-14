"""中断只打前台（:ref:`中断只打前台`），落在开头钩子里的也算（:ref:`落在开头钩子里的中断`）：起真实的守护者与 kernel。

证明的规格：:ref:`命令 <kernel 对象::命令>`、:ref:`收束与所有权`。
"""

import os
import signal
from contextlib import suppress
from pathlib import Path
from typing import Any

import anyio
from hypermorph import ObjectHandle

import loommux


async def _running(build: ObjectHandle[Any], source: str) -> str:
    ticket = str(await build.submit(source))
    running = await loommux.wait(build, lambda state: state["cell"]["status"] == "running", timeout=10)
    assert running.reason == "reached", running
    return ticket


def _untouched_by_sigint(pid: int) -> bool:
    """进程还活着（不是僵尸），也没有一个待处理的 SIGINT。

    信号一发出，就记在目标进程的待处理集合里，直到它被调度到、按默认动作退出。中断已经办完（前台那一格以 error 结束）
    以后看这一眼，若整组都挨了 SIGINT，子进程要么已经退出，要么 SIGINT 还在待处理：不用再等一段时间看它死不死。
    """

    status = dict(line.split(":", 1) for line in Path(f"/proc/{pid}/status").read_text().splitlines() if ":" in line)
    pending = int(status["SigPnd"], 16) | int(status["ShdPnd"], 16)
    return not status["State"].strip().startswith("Z") and not pending & (1 << (signal.SIGINT - 1))


# 监视等前台那一格开始执行才起子进程：执行格子时 kernel 换上的是 Python 处理函数，子进程 exec 以后复位为默认，
# 收到 SIGINT 就退出。两格之间起的子进程继承了“忽略”，整组的 SIGINT 也打不死它，测不出区别。
# remind：登记它的那一格此刻不等它，它要到测试结束才收（loommux#044）。
_WATCH_SPAWNS_DURING_THE_CELL = """
import anyio
spawn_now, spawned = anyio.Event(), []
async def helper():
    await spawn_now.wait()
    async with await anyio.open_process(['sleep', '600']) as process:
        spawned.append(process.pid)
        return await process.wait()
watches.start('helper', helper(), remind=600)
"""


async def test_an_interrupt_ends_the_foreground_cell_and_spares_what_a_watch_started(idle_kernel) -> None:
    child: int | None = None
    try:
        async with idle_kernel() as build:
            registered = await loommux.cell(build, _WATCH_SPAWNS_DURING_THE_CELL)
            assert (registered.reason, registered.state["cell"]["status"]) == ("reached", "ok"), registered
            ticket = await _running(
                build,
                "spawn_now.set()\nwhile not spawned:\n    await anyio.sleep(0.01)\nprint(spawned[0])\nawait anyio.sleep_forever()",
            )
            started = await loommux.wait(build, lambda state: loommux.as_text(state["output"]).strip().isdigit(), timeout=10)
            assert started.reason == "reached", started
            child = int(started.output)
            await build.interrupt()
            woke = await loommux.wait(build, loommux.cell_finished(ticket), timeout=10)
            assert woke.reason == "reached" and woke.state["cell"]["status"] == "error", woke
            assert _untouched_by_sigint(child), "监视起的子进程收到了中断"
            assert (await build.snapshot()).to_dict()["watches"]["helper"]["status"] == "running"
    finally:
        if child is not None:
            with suppress(ProcessLookupError):
                os.kill(child, signal.SIGKILL)


# 格子执行期间起的子进程：exec 以后 SIGINT 复位为默认处置，对整组发 SIGINT 就会打死它。
_CELL_SPAWNS_A_CHILD = """
import subprocess, anyio
child = subprocess.Popen(['sleep', '600'])
print(child.pid, flush=True)
await anyio.sleep_forever()
"""


async def test_an_interrupt_ends_the_foreground_cell_and_spares_what_the_cell_itself_started(idle_kernel) -> None:
    child: int | None = None
    try:
        async with idle_kernel() as build:
            ticket = await _running(build, _CELL_SPAWNS_A_CHILD)
            started = await loommux.wait(build, lambda state: loommux.as_text(state["output"]).strip().isdigit(), timeout=10)
            assert started.reason == "reached", started
            child = int(started.output)
            await build.interrupt()
            woke = await loommux.wait(build, loommux.cell_finished(ticket), timeout=10)
            assert woke.reason == "reached" and woke.state["cell"]["status"] == "error", woke
            assert _untouched_by_sigint(child), "格子自己起的子进程收到了中断"
    finally:
        if child is not None:
            with suppress(ProcessLookupError):
                os.kill(child, signal.SIGKILL)


async def test_an_interrupt_ends_an_awaiting_cell_with_nothing_else_waking_the_loop(idle_kernel) -> None:
    """kernel 里没有任何别的动静：没有登记唤醒时，信号叫不醒事件循环，中断一直生效不了。

    见 :ref:`判据只取决于被测的树`。
    """

    async with idle_kernel() as build:
        ticket = await _running(build, "import anyio\nprint('parked', flush=True)\nawait anyio.sleep_forever()")
        parked = await loommux.wait(build, lambda state: "parked" in loommux.as_text(state["output"]), timeout=10)
        assert parked.reason == "reached", parked
        # 让事件循环安静一会儿再中断：格子刚打印完，循环还有事在办，没有唤醒也照样很快生效，缺陷现不了形（2026-12-01 实测：
        # 去掉唤醒扩展，打印完立刻中断 0.15 s 生效，安静 0.5 s 后卡满时限）。这段窗口是被测的条件，不是在等别的任务。
        await anyio.sleep(0.5)
        await build.interrupt()
        # 时限只防挂住：正确的实现约 0.15 s。
        woke = await loommux.wait(build, loommux.cell_finished(ticket), timeout=10, silence=10)
        assert woke.reason == "reached", woke
        assert "CancelledError" in (woke.state["cell"]["error"] or ""), woke


# 开机文件：带记号的格子停在 pre_run_cell 的钩子里（像体征那样，每一格之前先办点事），先写一扇门说“停住了”，再等测试开另一扇。
_HELD_IN_A_HOOK = """
import os as _os, time as _time

def _held(info):
    if "# held in a hook" in (info.raw_cell or ""):
        open({reached!r}, "w").close()
        while not _os.path.exists({door!r}):
            _time.sleep(0.01)

get_ipython().events.register("pre_run_cell", _held)
"""


async def test_an_interrupt_in_an_opening_hook_ends_the_cell_before_its_code(tmp_path: Path, daemon, gate) -> None:
    """loommux#025：中断落在 ``pre_run_cell`` 的回调里，IPython 把它当回调出错、接着执行正文。

    格子停在钩子里由门确定地造出来，不靠时机；钩子一直等门，中断不来它就不走。
    """

    reached, door = gate("reached"), gate("door")
    ran = tmp_path / "ran"
    startup = tmp_path / "held_in_a_hook.py"
    startup.write_text(_HELD_IN_A_HOOK.format(reached=str(reached.path), door=str(door.path)))

    async def interrupted_in_the_hook(build: ObjectHandle[Any], source: str) -> dict[str, Any]:
        ticket = await _running(build, source)
        with anyio.fail_after(10):
            # 门是 kernel 里写下的文件，外部状态，只能隔一会儿看一眼。
            while not reached.path.exists():  # noqa: ASYNC110
                await anyio.sleep(0.01)
        reached.path.unlink()
        # 停着的时候看一眼照常回答：它在子壳的线程里也触发开头的事件，不碰主线程记下的那一笔。
        seen = await loommux.look(build, "1 + 1", timeout=20, silence=20)
        assert seen.output == "2\n", seen
        await build.interrupt()
        woke = await loommux.wait(build, loommux.cell_finished(ticket), timeout=10)
        assert woke.reason == "reached", woke
        return woke.state["cell"]

    async with daemon(startup=[startup]) as hosted:
        build = await hosted.kernel()
        # 语法错误的格子走不到 AST 变换，它在钩子里挨的那一下不兑现；下一格照常执行，不替它挨。
        broken = await interrupted_in_the_hook(build, "# held in a hook\ndef broken(:\n    pass")
        assert broken["status"] == "error" and broken["error"].startswith("SyntaxError"), broken
        assert (await loommux.cell(build, "print('next')")).output == "next\n"

        source = f"# held in a hook\nopen({str(ran)!r}, 'w').close()"
        cell = await interrupted_in_the_hook(build, source)
        assert cell["status"] == "error", cell
        assert cell["error"] == "KeyboardInterrupt: 中断落在正文执行之前，这一格的代码一行也没有执行", cell
        assert not ran.exists(), "中断落在钩子里，正文照样执行了"
        # 原文照常进历史，格子号照常推进。核对的这一格里也写着记号：先开门，钩子不再停它。
        door.open()
        assert (await loommux.cell(build, f"print(In[{cell['number']}].rstrip() == {source!r})")).output == "True\n"


async def test_input_ends_the_cell_instead_of_waiting_for_a_keyboard(idle_kernel) -> None:
    # 没有一扇门送得进键盘输入：不拒绝的话，这一格永远在跑。
    async with idle_kernel() as build:
        woke = await loommux.cell(build, "input('名字？')", timeout=20, silence=20)
        assert woke.reason == "reached" and woke.state["cell"]["status"] == "error", woke
        assert "StdinNotImplementedError" in woke.state["cell"]["error"], woke
