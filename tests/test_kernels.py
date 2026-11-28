"""kernel 里的 Kernels（docs/explanation/design.rst 的“kernel 里的 Kernels”）：连回守护者，管别的 kernel。

前几条用一个假的连接核对“只连一次”；后几条起真实的守护者、kernel 与门：守护者带着门的地址，kernel 里的 Kernels 连它。
"""

import re
import socket
import subprocess
import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import anyio
import pytest
from hypermorph import ObjectHandle, PythonClient, Runtime
from hypermorph.http.server import RuntimeServer

import kernel_wait
from kernel_wait import kernels

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


def nobody_stops() -> None:
    pass


def test_the_extension_does_not_bring_the_client_into_every_boot() -> None:
    # 子进程：要看的是一个从未导入过 Hypermorph 的解释器。
    check = "import sys, kernel_wait.kernels; assert not {'hypermorph', 'httpx'} & set(sys.modules), sorted(sys.modules)"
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
        await anyio.sleep(0.05)
        fake.release.set()
    assert fake.calls == 1 and sorted(results) == ["a→b", "a→c"]
    assert "已连上" in repr(entry)


async def test_a_caller_who_leaves_does_not_take_the_connection_with_it(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _Counting()
    monkeypatch.setattr(kernels, "_connect", fake)
    entry = kernels.Kernels("a", "http://127.0.0.1:9")
    with anyio.move_on_after(0.05):
        await entry.get("b")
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


@asynccontextmanager
async def _daemon(tmp_path: Path, *, door: bool = True) -> AsyncIterator[tuple[PythonClient, ObjectHandle[Any]]]:
    """守护者与一个空闲的 kernel ``a``；``door`` 为真时先开门，把门的地址交给守护者。交回本地客户端与 a 的句柄。"""

    async with Runtime() as runtime, anyio.create_task_group() as tasks:
        url = None
        if door:
            listener = socket.create_server(("127.0.0.1", 0))
            listener.setblocking(False)
            port = listener.getsockname()[1]
            app = kernel_wait.create_app(runtime, browser=tmp_path / "unbuilt")
            server = RuntimeServer(app, runtime, port=port, runtime_owner="external")
            await tasks.start(server.serve, [listener])
            url = f"http://127.0.0.1:{port}"
        async with kernel_wait.daemon(runtime, nobody_stops, url=url) as keeper, PythonClient.local(runtime) as client:
            await runtime.submit(keeper.create, "a", str(tmp_path))
            a = await client.get("a")
            assert (await kernel_wait.wait(a, kernel_wait.is_idle, timeout=30)).reason == "reached"
            yield client, a
        tasks.cancel_scope.cancel()


async def test_a_kernel_creates_a_sibling_and_runs_a_cell_in_it(tmp_path: Path) -> None:
    (tmp_path / "sub").mkdir()
    source = """%%kernel_wait --wait 60 --silence 60
import kernel_wait
b = await Kernels.create("b")
print(Kernels.name, (await kernel_wait.wait(b, kernel_wait.is_idle, timeout=30)).reason)
print((await kernel_wait.cell(b, "21 * 2")).output, end="")
c = await Kernels.create("c", cwd="sub")
try:
    await Kernels.create("a")
except Exception as refused:
    print(type(refused).__name__)"""
    async with _daemon(tmp_path) as (client, a):
        woke = await kernel_wait.cell(a, source)
        assert woke.output == "a reached\n42\nNameTakenError\n", repr(woke)
        # 兄弟是守护者的孩子：工作目录省略时取领它的那个 kernel 的，相对路径按它解析。
        assert (await (await client.get("b")).snapshot())["cwd"] == str(tmp_path)
        assert (await (await client.get("c")).snapshot())["cwd"] == str(tmp_path / "sub")


async def test_waiting_on_a_sibling_as_a_watch_frees_the_shell(tmp_path: Path) -> None:
    source = """%%kernel_wait --watch b --wait 60 --silence 60
import kernel_wait
b = await Kernels.create("b")
await kernel_wait.wait(b, kernel_wait.is_idle, timeout=30)
watches.start("b", kernel_wait.cell(b, "import time; time.sleep(1); print('hi from b')"));"""
    async with _daemon(tmp_path) as (_client, a):
        woke = await kernel_wait.cell(a, source)
        cell, watch = woke.state["cell"], woke.state["watches"]["b"]
        assert cell["status"] == "ok" and watch["status"] == "ok", repr(woke)
        # 这一格在 b 跑完之前就结束了；b 醒来那一页是监视的返回值，进了监视的输出。
        assert cell["finished"] < watch["finished"], repr(woke)
        assert re.match(r"In \[1\] · \d+(\.\d)? m?s:\nhi from b", watch["output"]), watch["output"]


async def test_a_look_uses_kernels_and_the_shell_reuses_the_connection(tmp_path: Path) -> None:
    async with _daemon(tmp_path) as (_client, a):
        # 第一次连发生在子壳的线程里（另一个事件循环），主壳接着用同一条连接。
        seen = await kernel_wait.look(a, "(await Kernels.get('a')).descriptor.qualname", timeout=30, silence=30)
        assert seen.output == "'Kernel'\n", repr(seen)
        woke = await kernel_wait.cell(a, "print((await Kernels.get('board')).descriptor.qualname)\nrepr(Kernels).splitlines()[0]")
        assert woke.output.splitlines()[0] == "Board" and "已连上" in woke.output, repr(woke)


async def test_without_a_door_kernels_says_why(tmp_path: Path) -> None:
    source = "try:\n    await Kernels.get('a')\nexcept RuntimeError as refused:\n    print(refused)"
    async with _daemon(tmp_path, door=False) as (_client, a):
        woke = await kernel_wait.cell(a, source)
        assert "没有交出地址" in woke.output and "url=door.address" in woke.output, repr(woke)


async def test_a_kernel_puts_what_it_creates_into_its_own_group(tmp_path: Path) -> None:
    # 组由创建的人主动说：parent=Kernels.name，身份是 a/b，a 被回收时它随之回收（design.rst 的“一组 kernel”）。
    source = """%%kernel_wait --wait 60 --silence 60
import kernel_wait
b = await Kernels.create("b", parent=Kernels.name)
print(b.descriptor.object_id)
for parent, name in (("nobody", "x"), (None, "a/x")):
    try:
        await Kernels.create(name, parent=parent)
    except Exception as refused:
        print(type(refused).__name__)"""
    async with _daemon(tmp_path) as (client, a):
        woke = await kernel_wait.cell(a, source)
        assert woke.output == "a/b\nNoParentError\nSlashInNameError\n", repr(woke)
        b = await client.get("a/b")
        await a.recycle()
        assert (await kernel_wait.wait(b, lambda _state: False, timeout=30, silence=30)).reason == "ended"
