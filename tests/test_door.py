"""门（docs/reference/spec.rst 的“门”）：三条路由替隔着网络的读者等，交回醒来那一页。

起真实的守护者、kernel 与 HTTP 服务器：路由交回的那一页与 IPython 里显示的 Wakeup 逐字相同；读的人断开，服务端的等待
随之取消，格子照常跑完。
"""

import re
import socket
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import anyio
import httpx
import pytest
from hypermorph import ObjectHandle, PythonClient, Runtime
from hypermorph.http.server import RuntimeServer

import kernel_wait
from kernel_wait import waiting

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


def nobody_stops() -> None:
    pass


@asynccontextmanager
async def _door(tmp_path: Path) -> AsyncIterator[tuple[httpx.AsyncClient, ObjectHandle[Any]]]:
    """守护者、一个空闲的 kernel ``build``，与挂着 create_app 的服务器；交回连着它的 HTTP 客户端与 build 的本地句柄。"""

    async with Runtime() as runtime, kernel_wait.daemon(runtime, nobody_stops) as keeper, PythonClient.local(runtime) as client:
        await runtime.submit(keeper.create, "build", str(tmp_path))
        build = await client.get("build")
        assert (await kernel_wait.wait(build, kernel_wait.is_idle, timeout=30)).reason == "reached"
        listener = socket.create_server(("127.0.0.1", 0))
        listener.setblocking(False)
        port = listener.getsockname()[1]
        server = RuntimeServer(kernel_wait.create_app(runtime, browser=tmp_path / "unbuilt"), runtime, port=port, runtime_owner="external")
        async with anyio.create_task_group() as tasks:
            await tasks.start(server.serve, [listener])
            # 回环地址直连：不读环境里的代理设置。
            async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}", trust_env=False, timeout=30) as http:
                yield http, build
            await server.shutdown()


async def test_the_cell_route_hands_back_the_page_an_observer_in_ipython_sees(tmp_path: Path) -> None:
    async with _door(tmp_path) as (http, build):
        answer = await http.post("/kernels/build/cell", json={"source": "for i in range(4000): print(i, 'x' * 40)"})
        assert answer.status_code == 200, answer.text
        assert answer.headers["content-type"].startswith("text/plain")
        # 这一页是哪一格的、为什么醒：正文由 Python 画，这几样也由它说在响应头上。
        assert answer.headers["x-kernel-wait-slot"] == "cell"
        assert answer.headers["x-kernel-wait-ticket"] == "cell-1"
        assert answer.headers["x-kernel-wait-reason"] == "reached"
        page = answer.text
        assert re.fullmatch(r"In \[1\] · (\d+ ms|\d+\.\d s):", page.splitlines()[0]), page
        assert "输出已省略" in page and "x" * 40 not in page
        # 同一刻在 IPython 里等这一格，显示出来的就是这一页。
        here = await kernel_wait.wait(build, kernel_wait.cell_finished("cell-1"))
        assert repr(here) == page
        # 原文照旧整段留在状态里。
        assert here.output.count("\n") == 4000

        whole = await http.post("/kernels/build/cell", json={"source": "%%kernel_wait --full-output\nfor i in range(4000): print(i)"})
        assert whole.status_code == 200 and "输出已省略" not in whole.text, whole.text[:300]
        assert whole.text.splitlines()[-1] == "3999", whole.text[-300:]


async def test_the_look_route_hands_back_the_glance(tmp_path: Path) -> None:
    async with _door(tmp_path) as (http, _build):
        answer = await http.post("/kernels/build/look", json={"source": "1 + 1"})
        assert answer.status_code == 200, answer.text
        # 一眼的那一页：槽是 look，没有票（一眼不进历史）。
        assert answer.headers["x-kernel-wait-slot"] == "look"
        assert "x-kernel-wait-ticket" not in answer.headers
        assert answer.headers["x-kernel-wait-reason"] == "reached"
        assert re.fullmatch(r"看一眼 · (\d+ ms|\d+\.\d s):", answer.text.splitlines()[0]) and answer.text.splitlines()[1:] == ["2"], (
            answer.text
        )


async def test_the_wait_route_keeps_waiting_on_the_main_shell_or_a_named_watch(tmp_path: Path) -> None:
    async with _door(tmp_path) as (http, _build):
        early = await http.post("/kernels/build/cell", json={"source": "import time\ntime.sleep(1.5)\nprint('done')", "timeout": 0.3})
        assert early.status_code == 200 and re.fullmatch(r"In \[1\] · \d+ ms · 还在跑", early.text.splitlines()[0]), early.text
        # 闹钟先响：槽是 cell，醒来的原因是 timeout；这一页仍然认得自己等的票（这一格还没结束）。
        assert early.headers["x-kernel-wait-slot"] == "cell"
        assert early.headers["x-kernel-wait-ticket"] == "cell-1"
        assert early.headers["x-kernel-wait-reason"] == "timeout"
        # 交回“还在跑”以后接着等：不带票号，等的是主壳此刻的这一格。
        later = await http.post("/kernels/build/wait", json={"timeout": 30, "silence": 30})
        assert later.status_code == 200 and later.text.splitlines()[1:] == ["done"], later.text
        assert later.headers["x-kernel-wait-reason"] == "reached" and "x-kernel-wait-ticket" not in later.headers, later.headers

        source = "import anyio\nasync def run():\n    await anyio.sleep(1)\n    print('3 passed')\nwatches.start('test', run())"
        registered = await http.post("/kernels/build/cell", json={"source": source})
        assert registered.status_code == 200, registered.text
        watched = await http.post("/kernels/build/wait", json={"watches": ["test"], "timeout": 30, "silence": 30})
        assert watched.status_code == 200 and watched.text.splitlines() == [watched.text.splitlines()[0], "3 passed"], watched.text
        assert re.fullmatch(r"watch test · (\d+ ms|\d+\.\d s):", watched.text.splitlines()[0]), watched.text

        missing = await http.post("/kernels/nobody/wait", json={})
        assert missing.status_code == 404, missing.text


async def test_refusals_say_why_and_submit_nothing(tmp_path: Path) -> None:
    async with _door(tmp_path) as (http, build):
        for name in ("nobody", "board", "daemon"):
            missing = await http.post(f"/kernels/{name}/cell", json={"source": "1"})
            assert missing.status_code == 404 and name in missing.text, missing.text
            # 没有页，也就没有这一页的那几样。
            assert "x-kernel-wait-slot" not in missing.headers

        wrong = await http.post("/kernels/build/cell", json={"source": "%%kernel_wait --wait\n1"})
        assert wrong.status_code == 422, wrong.text
        assert "x-kernel-wait-slot" not in wrong.headers
        twice = await http.post("/kernels/build/cell", json={"source": "%%kernel_wait --wait 5\n1", "timeout": 5})
        assert twice.status_code == 422 and "--wait" in twice.text, twice.text
        elsewhere = await http.post("/kernels/build/cell", json={"source": "%%kernel_wait --kernel other\n1"})
        assert elsewhere.status_code == 422 and "两处指的不是同一台" in elsewhere.text, elsewhere.text
        assert (await build.snapshot()).to_dict()["cell"] is None, "格子头不对时什么都不交"

        ticket = str(await build.submit("import time\ntime.sleep(3)"))
        busy = await http.post("/kernels/build/cell", json={"source": "1"})
        assert busy.status_code == 409 and ticket in busy.text, busy.text
        assert "x-kernel-wait-slot" not in busy.headers
        assert (await kernel_wait.wait(build, kernel_wait.cell_finished(ticket), timeout=10)).reason == "reached"


async def test_a_reader_who_leaves_abandons_the_wait_and_the_cell_runs_on(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    abandoned = anyio.Event()
    original = waiting.cell

    async def watched(*args: Any, **kwargs: Any) -> waiting.Wakeup:
        try:
            return await original(*args, **kwargs)
        except anyio.get_cancelled_exc_class():
            abandoned.set()
            raise

    monkeypatch.setattr(waiting, "cell", watched)
    async with _door(tmp_path) as (http, build):
        source = "import time\ntime.sleep(3)\nprint('done')"
        with pytest.raises(httpx.ReadTimeout):
            await http.post("/kernels/build/cell", json={"source": source, "timeout": 30, "silence": 30}, timeout=1)
        with anyio.fail_after(5):
            await abandoned.wait()
        woke = await kernel_wait.wait(build, kernel_wait.cell_finished("cell-1"), timeout=10)
        assert woke.reason == "reached" and woke.output == "done\n", woke


async def test_a_kernel_in_a_group_is_reached_by_its_whole_identity(tmp_path: Path) -> None:
    # 组里的 kernel 身份带 /（design.rst 的“一组 kernel”）：三条路由收下整段身份。
    async with _door(tmp_path) as (http, _build):
        created = await http.post("/objects/daemon/commands/create", json={"name": "b", "parent": "build"})
        assert created.status_code == 200, created.text
        woke = await http.post("/kernels/build/b/wait", json={"timeout": 30, "silence": 30})
        assert woke.status_code == 200, woke.text
        answer = await http.post("/kernels/build/b/cell", json={"source": "21 * 2"})
        assert answer.status_code == 200 and answer.text.splitlines()[1:] == ["42"], answer.text
        missing = await http.post("/kernels/build/nobody/cell", json={"source": "1"})
        assert missing.status_code == 404 and "build/nobody" in missing.text, missing.text


async def _presence(http: httpx.AsyncClient) -> dict[str, Any]:
    return (await http.get("/objects/presence/snapshot")).json()["state"]["kernels"]


async def _attendees_become(http: httpx.AsyncClient, name: str, count: int) -> dict[str, Any]:
    """用对象协议的长轮询等在场簿：每次带上见过的游标，等到这一条的按住数变成 count。"""

    query: dict[str, str] = {"timeout": "5"}
    with anyio.fail_after(5):
        while True:
            answer = (await http.get("/objects/presence/wait", params=query)).json()
            if (entry := answer["snapshot"]["state"]["kernels"].get(name)) is not None and entry["attendees"] == count:
                return entry
            query["after"] = answer["cursor"]


async def _ended(http: httpx.AsyncClient, name: str) -> None:
    """等这个对象这一生结束：长轮询说 ended，或者它已经不在（404）。"""

    query: dict[str, str] = {"timeout": "30"}
    with anyio.fail_after(30):
        while (answer := await http.get(f"/objects/{name}/wait", params=query)).status_code != 404:
            if answer.json()["reason"] == "ended":
                return
            query["after"] = answer.json()["cursor"]


async def test_a_hold_counts_while_its_connection_is_open(tmp_path: Path) -> None:
    # 按住（design.rst 的“在场”的“按住由门来翻译”）：连接开着算一处，断开就摘掉，不要按住的一方说“松开”。
    async with _door(tmp_path) as (http, _build):
        async with http.stream("POST", "/kernels/build/attend") as held:
            assert held.status_code == 200 and held.headers["content-type"].startswith("text/event-stream"), held.headers
            assert "content-length" not in held.headers
            lines = held.aiter_lines()
            assert await anext(lines) == "event: attending"
            assert (await anext(lines)).startswith("data: 按住 build")
            await _attendees_become(http, "build", 1)
        entry = await _attendees_become(http, "build", 0)
        assert entry["last_seen"] is not None, "按住过的一家留在有声明的一组"

        for name in ("nobody", "board", "presence"):
            missing = await http.post(f"/kernels/{name}/attend")
            assert missing.status_code == 404 and name in missing.text, missing.text


async def test_a_recycled_kernel_ends_its_holds_and_a_new_life_starts_undeclared(tmp_path: Path) -> None:
    async with _door(tmp_path) as (http, build):
        async with http.stream("POST", "/kernels/build/attend") as held:
            lines = held.aiter_lines()
            assert await anext(lines) == "event: attending"
            await _attendees_become(http, "build", 1)
            await build.recycle()
            rest = [line async for line in lines]
        assert rest[rest.index("event: ended") + 1] == "data: kernel build 被回收了，按住随之结束", rest
        # 同名再开的是新的一生：旧连接的记号落不到它上面，它从没声明过。在场簿在回收开始时就删掉那一条，对象要等进程收完。
        await _ended(http, "build")
        assert "build" not in await _presence(http)
        created = await http.post("/objects/daemon/commands/create", json={"name": "build"})
        assert created.status_code == 200, created.text
        assert "build" not in await _presence(http)
