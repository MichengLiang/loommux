"""kernel-wait 的八幕旅程：对着真实的网关与内核把故事走一遍，每一幕带断言。

运行：``just story``。任何一条断言不成立，脚本以非零状态退出。
"""

from __future__ import annotations

import socket
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from functools import partial
from typing import Any

import anyio
import httpx
import uvicorn

from kernel_wait.app import app
from kernel_wait.client import Client

# 故事里被等待的东西：一条分阶段的后台管线。它协作式地留下可以被等待的原语——
# 保持置位的 Event（先发生、后来等也不会漏），以及"状态加谓词"的 Condition。
PIPELINE = """
import anyio

class Pipeline:
    def __init__(self, items, *, needs_approval=True, break_at=None):
        self.items, self.needs_approval, self.break_at = items, needs_approval, break_at
        self.processed = 0
        self.progress = anyio.Condition()
        self.ready, self.approval = anyio.Event(), anyio.Event()
        self.shipped, self.broke = anyio.Event(), anyio.Event()

    async def run(self):
        print("warming up")
        await anyio.sleep(0.6)
        self.ready.set()
        for index in range(self.items):
            await anyio.sleep(0.25)
            if index == self.break_at:
                self.broke.set()
                raise RuntimeError(f"item {index} is malformed")
            async with self.progress:
                self.processed += 1
                self.progress.notify_all()
            print(f"processed {self.processed}/{self.items}")
        if self.needs_approval:
            print("waiting for approval to publish")
            await self.approval.wait()
        print("published")
        self.shipped.set()
        return {"processed": self.processed}

    async def reached(self, count):
        async with self.progress:
            await self.progress.wait_for(lambda: self.processed >= count)
        return f"{self.processed} items processed"
"""


def act(title: str) -> None:
    print(f"\n━━ {title}")


def tell(line: str) -> None:
    print(f"   {line}")


@asynccontextmanager
async def gateway() -> AsyncIterator[str]:
    # 套接字先开始监听，再交给 uvicorn：端口此刻已知，早到的连接在队列里等网关启动完，不必轮询它是否就绪。
    listener = socket.create_server(("127.0.0.1", 0))
    server = uvicorn.Server(uvicorn.Config(app, log_level="warning"))
    async with anyio.create_task_group() as tasks:
        tasks.start_soon(partial(server.serve, sockets=[listener]))
        try:
            yield f"http://127.0.0.1:{listener.getsockname()[1]}"
        finally:
            server.should_exit = True


def finished(report: dict[str, Any], address: int | str, status: str) -> dict[str, Any]:
    assert (report["reason"], report["address"], report["status"]) == ("finished", address, status), report
    return report


async def act_1_start(client: Client) -> None:
    act("第一幕 启动：格子只负责启动和登记")
    report = await client.cell(
        PIPELINE
        + """
pipeline = Pipeline(items=8)
watches.start("pipeline", pipeline.run())
watches.start("ready", pipeline.ready.wait())
watches.start("halfway", pipeline.reached(4))
"""
    )
    finished(report, report["cell"], "ok")
    assert report["waited"] < 1, report
    assert set(report["pending"]) == {"pipeline", "ready", "halfway"}, report
    tell(f"格子 In[{report['cell']}] 在 {report['waited']:.2f} s 后返回，留下三个在运行的监视：{report['pending']}")


async def act_2_wait_ready(client: Client) -> None:
    act("第二幕 等就绪：一个被卡住的请求，等一个保持置位的事件")
    report = finished(await client.wait("ready", wait=30, silence=10), "ready", "ok")
    tell(f"POST /wait on=['ready'] 被卡住 {report['waited']:.2f} s 后醒来：监视 ready 结束（{report['status']}）")


async def act_3_kernel_stays_free(client: Client) -> None:
    act("第三幕 等待时内核是空的：一边等'值变了'，一边照常执行格子")
    held: dict[str, Any] = {}
    peek: dict[str, Any] = {}
    peeked_at = 0.0

    async def hold() -> None:
        held.update(await client.wait("halfway", wait=30, silence=10))
        held["at"] = time.perf_counter()

    async with anyio.create_task_group() as tasks:
        tasks.start_soon(hold)
        await anyio.sleep(0.1)
        peek = await client.cell("pipeline.processed")
        peeked_at = time.perf_counter()
    assert peek["status"] == "ok" and peeked_at < held["at"], (peek, held)
    finished(held, "halfway", "ok")
    assert "4 items processed" in held["output"], held
    tell(f"等待 halfway 期间，格子 In[{peek['cell']}] 在 {peek['waited']:.2f} s 内读回 processed = {peek['output'].strip()}")
    tell(f"{held['waited']:.2f} s 后谓词成立，监视说：{held['output'].strip()}")


async def act_4_silence(client: Client) -> None:
    act("第四幕 卡住了：静默时限比总时长先到")
    report = await client.wait("pipeline", wait=30, silence=1.5)
    assert report["reason"] == "silent", report
    last_lines = report["running"][0]["last_lines"]
    assert last_lines[-1] == "waiting for approval to publish", report
    tell(f"等 pipeline：{report['waited']:.2f} s 后返回，原因 silent（已沉默 {report['silent_seconds']:.1f} s）")
    tell(f"最后几行：{last_lines[-2:]}")
    await client.cell("pipeline.approval.set()")
    report = finished(await client.wait("pipeline", wait=30, silence=1.5), "pipeline", "ok")
    assert "published" in report["output"] and "{'processed': 8}" in report["output"], report
    tell(f"发一个格子批准以后再等：{report['waited']:.2f} s 后结束，返回值 {report['output'].splitlines()[-1]}")


async def act_5_let_go(client: Client) -> None:
    act("第五幕 放手：断开连接不留痕迹，回来再等也不会漏")
    await client.cell('second = Pipeline(items=10, needs_approval=False)\nwatches.start("second", second.run())')
    with anyio.move_on_after(0.5) as patience:
        await client.wait("second", wait=60, silence=60)
    assert patience.cancelled_caught
    await anyio.sleep(0.2)
    status = await client.status()
    second = next(record for record in status["records"] if record["address"] == "second")
    assert status["waiters"] == 0 and second["status"] == "running", status
    tell(f"等了 0.5 s 就断开：网关里的等待者 {status['waiters']} 个，监视 second 仍是 {second['status']}")
    await anyio.sleep(3.2)
    began = time.perf_counter()
    report = finished(await client.wait("second", wait=60, silence=60), "second", "ok")
    assert time.perf_counter() - began < 0.3 and "processed 10/10" in report["output"], report
    tell(f"它结束以后才回来等：{report['waited']:.3f} s 就拿到完整输出（{len(report['output'].splitlines())} 行）")


async def act_6_whichever_first(client: Client) -> None:
    act("第六幕 谁先到：同时等两个地址")
    await client.cell(
        "third = Pipeline(items=6, needs_approval=False, break_at=3)\n"
        'watches.start("third", third.run())\n'
        'watches.start("shipped", third.shipped.wait())\n'
        'watches.start("broke", third.broke.wait())'
    )
    report = finished(await client.wait("shipped", "broke", wait=30, silence=10), "broke", "ok")
    assert "shipped" in report["pending"], report
    tell(f"on=['shipped', 'broke']：{report['waited']:.2f} s 后 {report['address']} 先结束；shipped 仍在等")


async def act_7_spectator(client: Client) -> None:
    act("第七幕 旁观：同一份流水，断线后凭游标续上")
    seen: list[int] = []
    async with client.stream() as events:
        async for event in events:
            seen.append(int(event.id))
            if len(seen) == 5:
                break
    cursor = (await client.status())["cursor"]
    async with client.stream(after=seen[-1]) as events:
        reader = aiter(events)
        while seen[-1] < cursor:
            seen.append(int((await anext(reader)).id))
        await client.cell('print("hello, spectator")')
        live = await anext(reader)
        while "hello, spectator" not in live.json()["text"]:
            seen.append(int(live.id))
            live = await anext(reader)
        seen.append(int(live.id))
    assert seen == list(range(1, len(seen) + 1)), seen
    tell(f"第一条连接读了 5 条后断开；第二条带 Last-Event-ID: 5 续读到第 {cursor} 条，编号连续、没有重复")
    tell(f"连接开着时内核打印的一行实时到达：#{live.id} {live.event} {live.json()}")


async def act_8_surprises(client: Client) -> None:
    act("第八幕 意外：监视出错、被取消，前台被中断、被占住，内核重启")

    report = finished(await client.wait("third", wait=10, silence=10), "third", "error")
    assert report["error"] == "RuntimeError: item 3 is malformed" and "Traceback" in report["output"], report
    tell(f"监视自己抛异常：status={report['status']}，error={report['error']!r}，输出里带回溯")

    await client.cell('watches["shipped"].cancel()')
    report = finished(await client.wait("shipped", wait=10, silence=10), "shipped", "cancelled")
    tell(f"在格子里取消监视：等它的人醒来，status={report['status']}")

    await client.cell(
        "async def survivor():\n    await anyio.sleep(1.5)\n    return 'still here after the interrupt'\n"
        'watches.start("survivor", survivor())'
    )
    sleeper = await client.cell("await anyio.sleep(30)", wait=0.4, silence=10)
    assert sleeper["reason"] == "timeout" and sleeper["busy"] == sleeper["cell"], sleeper
    await client.interrupt()
    report = finished(await client.wait(sleeper["cell"], wait=10, silence=10), sleeper["cell"], "error")
    assert report["error"] is not None and "CancelledError" in report["error"], report
    survivor = finished(await client.wait("survivor", wait=10, silence=10), "survivor", "ok")
    assert "still here" in survivor["output"], survivor
    tell(f"中断前台格子 In[{sleeper['cell']}]：它以 {report['error']!r} 结束；监视 survivor 不受影响，照常返回")

    blocked = await client.cell("import time; time.sleep(30)", wait=0.4, silence=10)
    await client.interrupt()
    report = finished(await client.wait(blocked["cell"], wait=10, silence=10), blocked["cell"], "error")
    assert report["error"] is not None and "KeyboardInterrupt" in report["error"], report
    tell(f"中断一个同步阻塞的格子 In[{blocked['cell']}]：它以 {report['error']!r} 结束，用了 {report['elapsed']:.2f} s")

    for label, source in (
        ("time.sleep(2)", "import time; time.sleep(2)"),
        ("%%bash sleep 2", "%%bash\nsleep 2"),
        ("!sleep 2", "!sleep 2"),
    ):
        await client.cell('watches.start("due", anyio.sleep(0.5))')
        blocker = await client.cell(source, wait=0.3, silence=10)
        glance = await client.wait("due", wait=1.0, silence=10)
        due = finished(await client.wait("due", wait=10, silence=10), "due", "ok")
        await client.wait(blocker["cell"], wait=10, silence=10)
        held = due["elapsed"] > 1.5
        if label == "time.sleep(2)":
            assert glance["reason"] == "timeout" and glance["busy"] == blocker["cell"] and held, (glance, due)
        tell(
            f"前台格子 {label!r} 期间，0.5 s 后到期的监视在 {due['elapsed']:.2f} s 结束"
            f"（{'被占住' if held else '没有被占住'}；等到 1 s 时回执里 busy={glance['busy']}）"
        )

    await client.cell('watches.start("forever", anyio.sleep_forever())')
    twice = await client.cell('watches.start("forever", anyio.sleep(1))')
    assert twice["status"] == "error" and "还在运行" in (twice["error"] or ""), twice
    tell(f"同名监视还在运行时再登记：格子报错 {twice['error']!r}")
    await client.restart()
    began = time.perf_counter()
    report = finished(await client.wait("forever", wait=10, silence=10), "forever", "lost")
    assert time.perf_counter() - began < 0.3, report
    again = await client.cell('import anyio\nwatches.start("again", anyio.sleep(0.1))\nprint(type(watches).__name__, "is back")')
    finished(again, again["cell"], "ok")
    finished(await client.wait("again", wait=10, silence=10), "again", "ok")
    tell(f"重启内核：监视 forever 记为 {report['status']}，等它的人立刻醒来；新内核里登记处已经回来，照常登记")


async def epilogue(client: Client) -> None:
    act("尾声 不指名地等，以及没有东西可等")
    await client.cell('watches.start("quick", anyio.sleep(0.3))\nwatches.start("slow", anyio.sleep(30))')
    report = finished(await client.wait(wait=10, silence=10), "quick", "ok")
    tell(f"on=[]（此刻还没结束的任何一个）：{report['waited']:.2f} s 后 {report['address']} 先结束，还剩 {report['pending']}")
    await client.cell('watches["slow"].cancel()')
    await client.wait("slow", wait=10, silence=10)
    report = await client.wait(wait=10, silence=10)
    assert report["reason"] == "nothing_pending" and report["waited"] < 0.1, report
    tell(f"全部结束以后再不指名地等：立即返回，原因 {report['reason']}")
    try:
        await client.wait("no-such-watch")
    except httpx.HTTPStatusError as refused:
        assert refused.response.status_code == 404, refused
        tell(f"等一个不存在的地址：HTTP {refused.response.status_code}，{refused.response.json()['detail']}")
    else:
        raise AssertionError("不存在的地址应当被拒绝")


async def main() -> None:
    began = time.perf_counter()
    async with gateway() as base_url, Client(base_url) as client:
        print(f"网关在 {base_url}，背后是一个真实的 ipykernel")
        await act_1_start(client)
        await act_2_wait_ready(client)
        await act_3_kernel_stays_free(client)
        await act_4_silence(client)
        await act_5_let_go(client)
        await act_6_whichever_first(client)
        await act_7_spectator(client)
        await act_8_surprises(client)
        await epilogue(client)
        status = await client.status()
        print(f"\n落幕：{len(status['records'])} 个地址，流水 {status['cursor']} 条，等待者 {status['waiters']} 个")
    print(f"八幕走完，用时 {time.perf_counter() - began:.1f} s")


if __name__ == "__main__":
    anyio.run(main)
