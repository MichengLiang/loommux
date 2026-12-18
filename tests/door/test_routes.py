"""门（:ref:`门`）：三条路由替隔着网络的读者等，交回醒来那一页。

起真实的守护者、kernel 与 HTTP 服务器：路由交回的那一页与 IPython 里显示的 Wakeup 逐字相同；读的人断开，服务端的等待
随之取消，格子照常跑完。

见 :ref:`一组 kernel：号就是组，回收带走子树`、:ref:`在场：有人一直踩，就别收`。
"""

import re
from typing import Any

import anyio
import httpx
import pytest
from becoming import becomes
from gates import GateFactory
from keepers import DaemonFactory

import loommux
from loommux.door.app import CellRequest, LookRequest, WaitRequest
from loommux.observer import waiting


async def test_the_cell_route_hands_back_the_page_an_observer_in_ipython_sees(daemon: DaemonFactory) -> None:
    async with daemon(door=True) as hosted, hosted.http() as http:
        build = await hosted.kernel()
        answer = await http.post("/kernels/1/cell", json={"source": "for i in range(4000): print(i, 'x' * 40)"})
        assert answer.status_code == 200, answer.text
        assert answer.headers["content-type"].startswith("text/plain")
        # 这一页是哪一格的、为什么醒：正文由 Python 画，这几样也由它说在响应头上。
        assert answer.headers["loommux-slot"] == "cell"
        assert answer.headers["loommux-ticket"] == "cell-1"
        assert answer.headers["loommux-reason"] == "reached"
        page = answer.text
        assert re.fullmatch(r"Out\[1\] · (\d+ ms|\d+\.\d s):", page.splitlines()[0]), page
        assert "输出已省略" in page and "x" * 40 not in page
        # 同一刻在 IPython 里等这一格，显示出来的就是这一页。
        here = await loommux.wait(build, loommux.cell_finished("cell-1"))
        assert repr(here) == page
        # 原文照旧整段留在状态里。
        assert here.output.count("\n") == 4000

        whole = await http.post("/kernels/1/cell", json={"source": "%%loommux --full-output\nfor i in range(4000): print(i)"})
        assert whole.status_code == 200 and "输出已省略" not in whole.text, whole.text[:300]
        assert whole.text.splitlines()[-1] == "3999", whole.text[-300:]


async def test_the_look_route_hands_back_the_glance(daemon: DaemonFactory) -> None:
    async with daemon(door=True) as hosted, hosted.http() as http:
        await hosted.kernel()
        answer = await http.post("/kernels/1/look", json={"source": "1 + 1"})
        assert answer.status_code == 200, answer.text
        # 一眼的那一页：槽是 look，没有票（一眼不进历史）。
        assert answer.headers["loommux-slot"] == "look"
        assert "loommux-ticket" not in answer.headers
        assert answer.headers["loommux-reason"] == "reached"
        assert re.fullmatch(r"看一眼 · (\d+ ms|\d+\.\d s):", answer.text.splitlines()[0]) and answer.text.splitlines()[1:] == ["2"], (
            answer.text
        )


async def test_the_wait_route_keeps_waiting_on_the_main_shell_or_a_named_watch(daemon: DaemonFactory, gate: GateFactory) -> None:
    # 格子停在闸门上，闹钟一定先响；交回“还在跑”以后才放它走。
    held = gate("cell")
    async with daemon(door=True) as hosted, hosted.http() as http:
        await hosted.kernel()
        early = await http.post("/kernels/1/cell", json={"source": held.holds + "print('done')", "done_within": 0.3})
        assert early.status_code == 200, early.text
        assert re.fullmatch(r"Out\[1\] · \d+ ms · 还在跑 · 过了预计的 0.3 s · 接着等用 wait", early.text.splitlines()[0]), early.text
        # 闹钟先响：槽是 cell，醒来的原因是 timeout；这一页仍然认得自己等的票（这一格还没结束）。
        assert early.headers["loommux-slot"] == "cell"
        assert early.headers["loommux-ticket"] == "cell-1"
        assert early.headers["loommux-reason"] == "timeout"
        held.open()
        # 交回“还在跑”以后接着等：不带票号，等的是主壳此刻的这一格。
        later = await http.post("/kernels/1/wait", json={"done_within": 30, "longest_quiet": 30})
        assert later.status_code == 200 and later.text.splitlines()[1:] == ["done"], later.text
        assert later.headers["loommux-reason"] == "reached" and "loommux-ticket" not in later.headers, later.headers

        source = "import anyio\nasync def run():\n    await anyio.sleep(1)\n    print('3 passed')\nwatches.start('test', run())"
        registered = await http.post("/kernels/1/cell", json={"source": source})
        assert registered.status_code == 200, registered.text
        watched = await http.post("/kernels/1/wait", json={"watches": ["test"], "done_within": 30, "longest_quiet": 30})
        assert watched.status_code == 200 and watched.text.splitlines() == [watched.text.splitlines()[0], "3 passed"], watched.text
        assert re.fullmatch(r"watch test · (\d+ ms|\d+\.\d s)( · 预计 30 s · 估大了 \d+ 倍)?:", watched.text.splitlines()[0]), watched.text

        missing = await http.post("/kernels/nobody/wait", json={})
        assert missing.status_code == 404, missing.text


async def test_refusals_say_why_and_submit_nothing(daemon: DaemonFactory, gate: GateFactory) -> None:
    async with daemon(door=True) as hosted, hosted.http() as http:
        build = await hosted.kernel()
        for name in ("nobody", "board", "daemon"):
            missing = await http.post(f"/kernels/{name}/cell", json={"source": "1"})
            assert missing.status_code == 404 and name in missing.text, missing.text
            # 没有页，也就没有这一页的那几样。
            assert "loommux-slot" not in missing.headers

        wrong = await http.post("/kernels/1/cell", json={"source": "%%loommux --done-within\n1"})
        assert wrong.status_code == 422, wrong.text
        assert "loommux-slot" not in wrong.headers
        elsewhere = await http.post("/kernels/1/cell", json={"source": "%%loommux --kernel 2\n1"})
        assert elsewhere.status_code == 422 and "两处指的不是同一台" in elsewhere.text, elsewhere.text
        assert (await build.snapshot()).to_dict()["cell"] is None, "格子头不对时什么都不交"

        held = gate("busy")
        ticket = str(await build.submit(held.holds))
        busy = await http.post("/kernels/1/cell", json={"source": "1"})
        held.open()
        assert busy.status_code == 409 and "还没跑完" in busy.text, busy.text
        assert "loommux-slot" not in busy.headers
        await becomes(build, loommux.cell_finished(ticket))


async def test_a_reader_who_leaves_abandons_the_wait_and_the_cell_runs_on(
    monkeypatch: pytest.MonkeyPatch, daemon: DaemonFactory, gate: GateFactory
) -> None:
    abandoned = anyio.Event()
    original = waiting.cell

    async def watched(*args: Any, **kwargs: Any) -> waiting.Wakeup:
        try:
            return await original(*args, **kwargs)
        except anyio.get_cancelled_exc_class():
            abandoned.set()
            raise

    monkeypatch.setattr(waiting, "cell", watched)
    held = gate("cell")
    async with daemon(door=True) as hosted, hosted.http() as http:
        build = await hosted.kernel()
        source = held.holds + "print('done')"
        # 读者在格子跑着的时候走开：看到它在跑，再取消这次请求，不靠请求的超时与格子睡多久比快慢。
        async with anyio.create_task_group() as tasks:
            tasks.start_soon(lambda: http.post("/kernels/1/cell", json={"source": source, "done_within": 30, "longest_quiet": 30}))
            await becomes(build, lambda state: (state["cell"] or {}).get("status") == "running")
            tasks.cancel_scope.cancel()
        with anyio.fail_after(5):
            await abandoned.wait()
        held.open()
        woke = await loommux.wait(build, loommux.cell_finished("cell-1"), done_within=10)
        assert woke.reason == "reached" and woke.output == "done\n", woke


async def test_a_kernel_in_a_group_is_reached_by_its_whole_number(daemon: DaemonFactory) -> None:
    # 组里的号带 /：三条路由收下整段号。
    async with daemon(door=True) as hosted, hosted.http() as http:
        await hosted.kernel()
        created = await http.post("/objects/daemon/commands/create", json={"description": "b", "parent": "1"})
        assert created.status_code == 200 and created.json()["value"] == "1/1", created.text
        woke = await http.post("/kernels/1/1/wait", json={"done_within": 30, "longest_quiet": 30})
        assert woke.status_code == 200, woke.text
        answer = await http.post("/kernels/1/1/cell", json={"source": "21 * 2"})
        assert answer.status_code == 200 and answer.text.splitlines()[1:] == ["42"], answer.text
        missing = await http.post("/kernels/1/9/cell", json={"source": "1"})
        assert missing.status_code == 404 and "没有号为 1/9 的 kernel" in missing.text, missing.text
        # 写的不是号：门照号的写法拒，说出怎样写。
        astray = await http.post("/kernels/1/b/cell", json={"source": "1"})
        assert astray.status_code == 404 and "不是 kernel 的号" in astray.text, astray.text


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


async def test_a_hold_counts_while_its_connection_is_open(daemon: DaemonFactory) -> None:
    # 按住：连接开着算一处，断开就摘掉，不要按住的一方说“松开”。
    async with daemon(door=True) as hosted, hosted.http() as http:
        await hosted.kernel()
        async with http.stream("POST", "/kernels/1/attend") as held:
            assert held.status_code == 200 and held.headers["content-type"].startswith("text/event-stream"), held.headers
            assert "content-length" not in held.headers
            lines = held.aiter_lines()
            assert await anext(lines) == "event: attending"
            assert (await anext(lines)).startswith("data: 按住 1")
            await _attendees_become(http, "1", 1)
        entry = await _attendees_become(http, "1", 0)
        assert entry["last_seen"] is not None, "按住过的一家留在有声明的一组"

        for name in ("nobody", "board", "presence"):
            missing = await http.post(f"/kernels/{name}/attend")
            assert missing.status_code == 404 and name in missing.text, missing.text


async def test_a_recycled_kernel_ends_its_holds_and_a_new_number_starts_undeclared(daemon: DaemonFactory) -> None:
    async with daemon(door=True) as hosted, hosted.http() as http:
        build = await hosted.kernel()
        async with http.stream("POST", "/kernels/1/attend") as held:
            lines = held.aiter_lines()
            assert await anext(lines) == "event: attending"
            await _attendees_become(http, "1", 1)
            await build.recycle()
            rest = [line async for line in lines]
        assert rest[rest.index("event: ended") + 1] == "data: kernel 1 被回收了，按住随之结束", rest
        # 再申请的是 2 号，它从没声明过。在场簿在回收开始时就删掉那一条，对象要等进程收完。
        await _ended(http, "1")
        assert "1" not in await _presence(http)
        created = await http.post("/objects/daemon/commands/create", json={"description": "build"})
        assert created.status_code == 200 and created.json()["value"] == "2", created.text
        assert await _presence(http) == {}


@pytest.mark.parametrize("body", [CellRequest, LookRequest, WaitRequest])
def test_a_route_refuses_what_it_does_not_know_and_points_the_old_names_to_the_new(body: Any) -> None:
    # pydantic 默认丢掉不认的字段：{"timeout": 30} 原来被静默收下，照默认的 10 秒等（审读 2026-12-18）。
    required = {"source": "1"} if body is not WaitRequest else {}
    with pytest.raises(ValueError, match="timeout= 改名 done_within="):
        body.model_validate(required | {"timeout": 30})
    with pytest.raises(ValueError, match="silence= 改名 longest_quiet="):
        body.model_validate(required | {"silence": 8})
    with pytest.raises(ValueError, match="extra"):
        body.model_validate(required | {"done_whitin": 30})
