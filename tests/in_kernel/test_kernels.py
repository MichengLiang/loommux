"""kernel 里的 Kernels（:ref:`kernel 里的 Kernels：每一生知道自己是谁、守护者在哪`）：连回守护者，管别的 kernel。

前几条用一个假的连接核对“只连一次”；后几条起真实的守护者、kernel 与门：守护者带着门的地址，kernel 里的 Kernels 连它。

见 :ref:`一组 kernel：号就是组，回收带走子树`。
"""

import re
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import anyio
import pytest
from becoming import becomes, ended
from cells import ran
from gates import GateFactory
from keepers import DaemonFactory

import loommux
from loommux.in_kernel.prelude import kernels


@pytest.mark.integration
def test_the_extension_does_not_bring_the_client_into_every_boot() -> None:
    # 子进程：要看的是一个从未导入过 Hypermorph 的解释器。
    check = "import sys, loommux.in_kernel.prelude.kernels; assert not {'hypermorph', 'httpx'} & set(sys.modules), sorted(sys.modules)"
    subprocess.run([sys.executable, "-c", check], check=True)


class _Counting:
    """假的连接：数连了几次，``get`` 交回名字；``fail`` 次以前的连都失败。"""

    def __init__(self, fail: int = 0) -> None:
        self.calls = 0
        self.fail = fail
        self.release = anyio.Event()

    async def __call__(self, url: str, caller: str) -> Any:
        self.calls += 1
        await self.release.wait()
        if self.calls <= self.fail:
            raise ConnectionRefusedError(url)

        async def get(name: str) -> str:
            return f"{caller}→{name}"

        return SimpleNamespace(client=SimpleNamespace(get=get))


async def test_concurrent_first_uses_connect_once(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _Counting()
    monkeypatch.setattr(kernels, "_connect", fake)
    entry = kernels.Kernels("a", "http://127.0.0.1:9")
    assert "第一次用时连" in repr(entry)
    results: list[Any] = []

    async def use(name: str) -> None:
        results.append(await entry.get(name))

    async with anyio.create_task_group() as tasks:
        tasks.start_soon(use, "b")
        tasks.start_soon(use, "c")
        # 两次 get 都已走到“正在连”：先到的在连，后到的等它（第一次连还没回来）。
        await anyio.wait_all_tasks_blocked()
        fake.release.set()
    assert fake.calls == 1 and sorted(results) == ["a→b", "a→c"]
    assert "已连上" in repr(entry)


async def test_a_caller_who_leaves_does_not_take_the_connection_with_it(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _Counting()
    monkeypatch.setattr(kernels, "_connect", fake)
    entry = kernels.Kernels("a", "http://127.0.0.1:9")
    async with anyio.create_task_group() as tasks:
        tasks.start_soon(entry.get, "b")
        # 它已经在连、正等连接回来：这时走开。
        await anyio.wait_all_tasks_blocked()
        assert fake.calls == 1
        tasks.cancel_scope.cancel()
    fake.release.set()
    assert await entry.get("c") == "a→c" and fake.calls == 1


async def test_a_failed_connection_is_tried_again_next_time(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _Counting(fail=1)
    fake.release.set()
    monkeypatch.setattr(kernels, "_connect", fake)
    entry = kernels.Kernels("a", "http://127.0.0.1:9")
    with pytest.raises(ConnectionRefusedError):
        await entry.get("b")
    assert await entry.get("b") == "a→b" and fake.calls == 2


async def test_without_an_address_it_says_how_to_give_one() -> None:
    entry = kernels.Kernels("a", None)
    assert "没有交出地址" in repr(entry)
    with pytest.raises(RuntimeError, match=re.escape("url=door.address")):
        await entry.get("b")


async def test_a_kernel_creates_a_sibling_and_runs_a_cell_in_it(tmp_path: Path, daemon: DaemonFactory) -> None:
    (tmp_path / "sub").mkdir()
    source = """%%loommux --done-within 60 --longest-quiet 60
import loommux
b = await Kernels.create("b")
print(Kernels.id, b.descriptor.object_id, (await loommux.wait(b, loommux.is_idle, done_within=30)).reason)
print((await loommux.cell(b, "21 * 2")).output, end="")
c = await Kernels.create("c", cwd="sub")
print(c.descriptor.object_id, (await c.snapshot())["description"])
try:
    await Kernels.create("x", parent="9")
except Exception as refused:
    print(type(refused).__name__)"""
    async with daemon(door=True) as hosted:
        a = await hosted.kernel("a")
        woke = await loommux.cell(a, source)
        assert woke.output == "1 2 reached\n42\n3 c\nNoParentError\n", repr(woke)
        # 兄弟是守护者的孩子：工作目录省略时取领它的那个 kernel 的，相对路径按它解析。
        assert (await (await hosted.client.get("2")).snapshot())["cwd"] == str(tmp_path)
        assert (await (await hosted.client.get("3")).snapshot())["cwd"] == str(tmp_path / "sub")


async def test_waiting_on_a_sibling_as_a_watch_frees_the_shell(daemon: DaemonFactory) -> None:
    source = """%%loommux --watch b --done-within 60 --longest-quiet 60
import loommux
b = await Kernels.create("b")
await loommux.wait(b, loommux.is_idle, done_within=30)
watches.start("b", loommux.cell(b, "import time; time.sleep(1); print('hi from b')"));"""
    async with daemon(door=True) as hosted:
        a = await hosted.kernel("a")
        woke = await loommux.cell(a, source)
        cell, watch = woke.state["cell"], woke.state["watches"]["b"]
        assert cell["status"] == "ok" and watch["status"] == "ok", repr(woke)
        # 这一格在 b 跑完之前就结束了；b 醒来那一页是监视的返回值，进了监视的输出。
        assert cell["finished"] < watch["finished"], repr(woke)
        assert re.match(r"Out\[1\] · \d+(\.\d)? m?s:\nhi from b", loommux.as_text(watch["output"])), watch["output"]


async def test_a_look_uses_kernels_and_the_shell_reuses_the_connection(daemon: DaemonFactory) -> None:
    async with daemon(door=True) as hosted:
        a = await hosted.kernel("a")
        # 第一次连发生在子壳的线程里（另一个事件循环），主壳接着用同一条连接。
        seen = await loommux.look(a, "(await Kernels.get(Kernels.id)).descriptor.qualname", done_within=30, longest_quiet=30)
        assert seen.output == "'Kernel'\n", repr(seen)
        woke = await loommux.cell(a, "print((await Kernels.get('board')).descriptor.qualname)\nrepr(Kernels).splitlines()[0]")
        assert woke.output.splitlines()[0] == "Board" and "已连上" in woke.output, repr(woke)


async def test_a_kernel_changes_its_own_description_and_anothers(daemon: DaemonFactory) -> None:
    # 任务变了改一句：Kernels.set_description 改自己的，句柄的 set_description 改别的；号不变。
    source = """%%loommux --done-within 60 --longest-quiet 60
await Kernels.set_description("改跑测试")
b = await Kernels.create("b")
await b.set_description("改看日志")
print(Kernels.id, b.descriptor.object_id)"""
    async with daemon(door=True) as hosted:
        a = await hosted.kernel("a")
        woke = await loommux.cell(a, source)
        assert woke.output == "1 2\n", repr(woke)
        assert (await a.snapshot())["description"] == "改跑测试"
        assert (await (await hosted.client.get("2")).snapshot())["description"] == "改看日志"


async def test_a_kernel_writes_to_another_even_while_it_is_being_looked_at(daemon: DaemonFactory, gate: GateFactory) -> None:
    held = gate()
    async with daemon(door=True) as hosted:
        a = await hosted.kernel("a")
        await ran(
            a, 'import loommux\nb = await Kernels.create("写文档")\nawait loommux.wait(b, loommux.is_idle, done_within=30);', within=40
        )
        b = await hosted.client.get("2")
        # 看一眼占着子壳的那一刻，信照样投得进：它走 kernel 对象的信箱，不进那台的进程。
        ticket = await b.look(held.holds)
        woke = await loommux.cell(
            a,
            'await Kernels.post(2, "store.py 改完了")\ntry:\n    await Kernels.post(2, " x" * 9000)\nexcept Exception as refused:\n    print(type(refused).__name__)',
        )
        assert woke.output == "LetterTooLongError\n", repr(woke)
        assert (await b.snapshot())["glance"]["ticket"] == ticket
        held.open()
        read = await loommux.cell(b, "1 + 1", done_within=30)
        assert read.notices == ["✉ 来自 kernel 1（a）：store.py 改完了"], repr(read)


async def test_a_letter_brings_back_whoever_is_waiting_on_that_kernel(daemon: DaemonFactory, gate: GateFactory) -> None:
    # loommux#067，从头到尾走一遍：等着 b 的人，信一到就先回来，不等它跑完；读过了接着等，等得到结果。
    held = gate()
    async with daemon(door=True) as hosted:
        a, b = await hosted.kernel("a"), await hosted.kernel("b")
        pages: list[loommux.Wakeup] = []

        async def wait() -> None:
            pages.append(await loommux.cell(b, f"{held.holds}print('编译好了')", done_within=60, longest_quiet=60))

        with anyio.fail_after(30):
            async with anyio.create_task_group() as tasks:
                tasks.start_soon(wait)
                await becomes(b, lambda state: state["cell"] is not None and state["cell"]["status"] == "running")
                await ran(a, 'await Kernels.post(2, "接口又改了")')
        (woke,) = pages
        assert (woke.reason, woke.notices) == ("called", ["✉ 来自 kernel 1（a）：接口又改了"]), repr(woke)
        held.open()
        done = await loommux.wait(b, done_within=30, longest_quiet=30)
        assert (done.reason, done.output, done.notices) == ("reached", "编译好了\n", []), repr(done)


async def test_without_a_door_kernels_says_why(daemon: DaemonFactory) -> None:
    source = "try:\n    await Kernels.get('1')\nexcept RuntimeError as refused:\n    print(refused)"
    async with daemon() as hosted:
        a = await hosted.kernel("a")
        woke = await loommux.cell(a, source)
        assert "没有交出地址" in woke.output and "url=door.address" in woke.output, repr(woke)


async def test_a_kernel_puts_what_it_creates_into_its_own_group(daemon: DaemonFactory) -> None:
    # 组由创建的人主动说：parent=Kernels.id，孩子的号在 1 名下另起，是 1/1；1 被回收时它随之回收。
    source = """%%loommux --done-within 60 --longest-quiet 60
import loommux
b = await Kernels.create("b", parent=Kernels.id)
print(b.descriptor.object_id)
try:
    await Kernels.create("x", parent="9")
except Exception as refused:
    print(type(refused).__name__)"""
    async with daemon(door=True) as hosted:
        a = await hosted.kernel("a")
        woke = await loommux.cell(a, source)
        assert woke.output == "1/1\nNoParentError\n", repr(woke)
        b = await hosted.client.get("1/1")
        await a.recycle()
        await ended(b)
