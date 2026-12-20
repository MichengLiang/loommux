"""loommux 的旅程：用 Workbench 托管真实的守护者，把故事走一遍，每一幕带断言；尾声把同一个守护者托在进程里再走一小段，再看它被 SIGKILL 时每一生自己收掉。

运行：``just story``。这里的调用就是 IPython 里会敲的那一组（docs/how-to/host.rst），只是每一格换成了一个函数。
任何一条断言不成立，脚本以非零状态退出。

见 :ref:`判据只取决于被测的树`、:ref:`格子头：提交与等待写在一起`、:ref:`托管`。
"""

from __future__ import annotations

import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Mapping
from functools import partial
from pathlib import Path
from typing import Any, cast

import anyio
import httpx
from anyio.streams.buffered import BufferedByteReceiveStream
from hypermorph import CommandUnavailableError, ObjectHandle, PythonClient, Workbench

import loommux

ENVIRONMENT = Path(__file__).with_name("environment.ipy")
# 体征：workbench 里每个 kernel 的环境（.aktant/vitals，由开机文件装载），越线时经 notice 说话，每 every 个格子报一次平安。
VITALS = Path("/home/t103o/workbench/.loommux/startup/00-vitals.ipy")


def config_dir(root: Path, *startup: Path) -> Path:
    """守护进程用的配置目录：端口由系统挑、日志不落盘，``startup/`` 里是给的开机文件（:ref:`配置：往上找最近的 .loommux/`）。

    ``serve`` 的值只从配置目录来；在项目里往上找，找到的是 loommux 自己那一份（开发用，听 8812），开发时常开着它。
    测试里有同样的一件（tests/support/configs.py）。
    """

    home = root / ".loommux"
    (home / "startup").mkdir(parents=True)
    (home / "config.py").write_text("port = 0\nlog_dir = None\n", encoding="utf-8")
    for index, file in enumerate(startup):
        (home / "startup" / f"{index:02d}-{file.name}").write_bytes(file.read_bytes())
    return home


# 闸门：一格要比闹钟或观察活得久时，在 kernel 里等旅程打开的一扇门（一个文件），而不是睡一个比闹钟长的时长——机器慢时，
# 睡 2 秒的格子可能在 0.5 秒的闹钟之前就开始等，也可能在旅程看到它之前就睡完了。
# 测试里有同样的一件（tests/support/gates.py）；旅程是一个独立的程序，不导入测试的辅助。
def held_until(door: Path) -> str:
    """占着线程等门开，像 ``time.sleep``：前台这一格一直占着它的线程。"""
    return f"import os as _os, time as _time\nwhile not _os.path.exists({str(door)!r}):\n    _time.sleep(0.01)\n"


def awaited_until(door: Path) -> str:
    """在事件循环上等门开，像 ``await anyio.sleep``：让出循环，监视照跑。"""
    return f"import os as _os, anyio as _anyio\nwhile not _os.path.exists({str(door)!r}):\n    await _anyio.sleep(0.01)\n"


# 故事里被等待的东西：一条分阶段的后台管线。它留下可以被等待的原语：保持置位的 Event（先发生、后来等也不会漏），
# 以及"状态加谓词"的 Condition。
PIPELINE = """
import anyio

class Pipeline:
    def __init__(self, items, *, needs_approval=True, break_at=None):
        self.items, self.needs_approval, self.break_at = items, needs_approval, break_at
        self.processed = 0
        self.progress = anyio.Condition()
        self.ready, self.approval = anyio.Event(), anyio.Event()

    async def run(self):
        print("warming up")
        await anyio.sleep(0.6)
        self.ready.set()
        for index in range(self.items):
            await anyio.sleep(0.25)
            if index == self.break_at:
                raise RuntimeError(f"item {index} is malformed")
            async with self.progress:
                self.processed += 1
                self.progress.notify_all()
            print(f"processed {self.processed}/{self.items}")
        if self.needs_approval:
            print("waiting for approval to publish")
            await self.approval.wait()
        print("published")
        return {"processed": self.processed}

    async def reached(self, count):
        async with self.progress:
            await self.progress.wait_for(lambda: self.processed >= count)
        return f"{self.processed} items processed"

pipeline = Pipeline(items=8)
watches.start("pipeline", pipeline.run())
watches.start("ready", pipeline.ready.wait())
watches.start("halfway", pipeline.reached(4))
"""


def act(title: str) -> None:
    print(f"\n━━ {title}")


def tell(line: str) -> None:
    print(f"   {line}")


async def snapshot(handle: ObjectHandle[Any]) -> dict[str, Any]:
    return (await handle.snapshot()).to_dict()


async def directory(client: PythonClient) -> list[str]:
    async with client.directory() as listing:
        return [str(item.object_id) for item in await anext(listing)]


async def browse(handle: ObjectHandle[Any], *args: object, **kwargs: object) -> list[dict[str, Any]]:
    """翻这一生的历史（kernel 对象的 history 命令）；句柄上命令的返回值没有类型，这里说出它的形状。"""
    return cast("list[dict[str, Any]]", await handle.history(*args, **kwargs))


async def written(handle: ObjectHandle[Any], ticket: str) -> dict[str, Any]:
    """这一格在这一生的历史里的那一条，等到它的输出写下。

    kernel 里的记录线程与守护者的读者各收一份收尾消息，两边没有先后：cell() 醒来时，这一格可能还没写进历史。
    """

    with anyio.fail_after(10):
        while True:
            entries = await browse(handle, ticket=ticket)
            if entries and entries[0]["output"] is not None:
                return entries[0]
            # 等的是 kernel 里另一个线程写下的文件，没有可以观察的版本。
            await anyio.sleep(0.05)


async def act_1_opening(bench: Workbench, door: str) -> ObjectHandle[Any]:
    act("第一幕 开张：守护者托管在 Workbench 里，门开着")
    daemon = await bench.client.get("daemon")
    state = await snapshot(daemon)
    assert sorted(await directory(bench.client)) == ["board", "daemon", "presence"], "开张时目录里只有守护者、看板与在场簿"
    assert state["startup"] == [str(VITALS), str(ENVIRONMENT.resolve())]
    # 门先开，它的地址交给守护者：拉起每一生时写进那一生的环境，kernel 里的 Kernels 连它（第十三幕）。
    assert state["url"] == door, state["url"]
    files = "、".join(Path(path).name for path in state["startup"])
    # 门交入的是 loommux.create_app：检查器挪到了 /inspector（根地址是页面，构建过才有）。
    async with httpx.AsyncClient(base_url=door, trust_env=False) as http:
        assert (await http.get("/inspector/")).status_code == 200
    tell(
        f"目录里只有 daemon、board 与 presence；kernel 用 {Path(state['python']).name} 启动，开机文件 {files}；"
        f"门在 {door}，检查器在 /inspector/，守护者记着这个地址"
    )
    return daemon


async def act_2_kernels(bench: Workbench, daemon: ObjectHandle[Any], work: str) -> tuple[ObjectHandle[Any], ObjectHandle[Any]]:
    act("第二幕 领 kernel：守护者按申请的先后发号，名字是描述")
    numbers = (await daemon.create("build", cwd=work), await daemon.create("train", cwd=work))
    assert numbers == ("1", "2"), numbers
    build, train = await bench.client.get("1"), await bench.client.get("2")
    async with anyio.create_task_group() as tasks:
        for handle in (build, train):
            tasks.start_soon(partial(loommux.wait, handle, loommux.is_idle, done_within=60, longest_quiet=60))
    assert sorted(await directory(bench.client)) == ["1", "2", "board", "daemon", "presence"]
    assert [(await snapshot(handle))["description"] for handle in (build, train)] == ["build", "train"]
    pids = [(await snapshot(handle))["pid"] for handle in (build, train)]
    tell(f"build 是 1 号、train 是 2 号，都空闲了，进程号 {pids}；目录里就是它们，名字成了描述")
    try:
        await daemon.create("迷路的孩子", parent="9")
    except loommux.NoParentError as refused:
        tell(f"放进一个不在的组：{refused}；被拒的申请不占号")
    else:
        raise AssertionError("组不在，应当被拒绝")
    try:
        await daemon.create("迷路的", cwd=str(Path(work) / "nowhere"))
    except loommux.NoDirectoryError as refused:
        tell(f"工作目录写错了：{refused}；同样不占号")
    else:
        raise AssertionError("目录不在，应当被拒绝")
    locked = Path(work) / "locked"
    locked.mkdir(mode=0o000)
    astray = await bench.client.get(await daemon.create("astray", cwd=str(locked)))
    assert astray.descriptor.object_id == "3", astray.descriptor.object_id
    woke = await loommux.wait(astray, lambda state: state["status"] == "failed", done_within=30, longest_quiet=30)
    assert woke.reason == "reached" and "locked" in woke.state["error"], woke
    tell(f"工作目录进不去的 kernel：{woke.state['status']}，{woke.state['error'][:60]}…")
    await astray.recycle()
    locked.rmdir()
    return build, train


async def act_3_cells_only_start(build: ObjectHandle[Any]) -> None:
    act("第三幕 格子只启动：登记三个监视，格子随即结束；这一次调用等它登记的，格子头只写闹钟")
    woke = await loommux.cell(build, PIPELINE, done_within=20, longest_quiet=20)
    assert woke.reason == "reached" and woke.state["cell"]["status"] == "ok", woke
    assert woke.state["status"] == "idle"
    # 三个都是这一格登记的，任何一个结束就醒（wait -n）：ready 0.6 秒就结束；pipeline 等批准，一直在跑。halfway 的进度
    # 看机器快慢，不断言。
    assert woke.watches == ("pipeline", "ready", "halfway"), woke.watches
    assert woke.state["watches"]["ready"]["status"] == "ok" and woke.state["watches"]["pipeline"]["status"] == "running", woke
    tell(f"{woke.state['cell']['ticket']} 已结束，kernel 空闲；这一次调用等到它登记的 ready 先结束才回来，pipeline 还在跑")
    # 格子头只写闹钟：这一格登记完监视就结束，这一次调用等到它登记的监视结束才回来。
    began = time.perf_counter()
    woke = await loommux.cell(
        build,
        "%%loommux --done-within 20 --longest-quiet 20\nasync def nap():\n    await anyio.sleep(1.2)\n    print('rested')\nwatches.start('nap', nap())",
    )
    took = time.perf_counter() - began
    nap = woke.state["watches"]["nap"]
    assert woke.reason == "reached" and woke.state["cell"]["status"] == "ok" and nap["status"] == "ok", woke
    assert nap["ticket"] == woke.ticket and took >= 1.2, (nap, took)
    page = repr(woke).splitlines()
    assert any(line.startswith("watch nap · ") for line in page) and "rested" in page, repr(woke)
    tell(f"%%loommux --done-within 20：{woke.ticket} 登记完就结束，这一次调用 {took:.2f} s 等到 nap 结束；那一页画着 watch nap 与它的输出")


async def act_4_each_waits_alone(build: ObjectHandle[Any], train: ObjectHandle[Any], remote_build: ObjectHandle[Any], work: str) -> None:
    act("第四幕 各等各的：两个本地函数、一个隔着门的观察者，另一个 kernel 照常干活")
    woken: dict[str, loommux.Wakeup] = {}
    began = time.perf_counter()
    at: dict[str, float] = {}

    async def waiter(
        label: str,
        handle: ObjectHandle[Any],
        until: Callable[[Mapping[str, Any]], bool],
        *,
        on: Callable[[Mapping[str, Any]], object] | None = None,
        **alarms: float,
    ) -> None:
        woken[label] = await loommux.wait(handle, until, on=on, **alarms)
        at[label] = time.perf_counter() - began

    async def remote() -> None:
        # 隔着门的观察者先等到管线停在等批准，再用 1.5 秒的静默闹钟等它结束：管线这时一声不吭，静默必然先响。直接从头等，
        # 处理途中两次打印的间隔（0.25～0.6 秒）在慢机器上可能拉过 1.5 秒，闹钟就在它停下之前响了。
        stalled = await loommux.wait(
            remote_build,
            lambda state: "waiting for approval" in loommux.as_text(state["watches"]["pipeline"]["output"]),
            done_within=30,
            longest_quiet=30,
        )
        assert stalled.reason == "reached", stalled
        await waiter(
            "远程 pipeline",
            remote_build,
            loommux.watch_finished("pipeline"),
            done_within=30,
            longest_quiet=1.5,
            on=loommux.watch_part("pipeline"),
        )

    async with anyio.create_task_group() as tasks:
        tasks.start_soon(partial(waiter, "ready", build, loommux.watch_finished("ready"), done_within=30, longest_quiet=30))
        tasks.start_soon(partial(waiter, "halfway", build, loommux.watch_finished("halfway"), done_within=30, longest_quiet=30))
        tasks.start_soon(remote)
        woken["train"] = await loommux.cell(train, "sum(range(10**6))")
        at["train"] = time.perf_counter() - began

    assert woken["train"].reason == "reached" and woken["train"].output == "499999500000\n", woken["train"]
    assert woken["ready"].reason == "reached" and woken["halfway"].reason == "reached"
    assert "4 items processed" in loommux.as_text(woken["halfway"].state["watches"]["halfway"]["output"])
    remote = woken["远程 pipeline"]
    assert remote.reason == "quiet", remote
    assert loommux.as_text(remote.state["watches"]["pipeline"]["output"]).splitlines()[-1] == "waiting for approval to publish"
    for label in ("train", "ready", "halfway", "远程 pipeline"):
        tell(f"{label}：{at[label]:.2f} s 醒来，{woken[label].reason}")
    tell("隔着门的观察者看到管线停在：waiting for approval to publish")

    await loommux.cell(build, "pipeline.approval.set()")
    woke = await loommux.wait(build, loommux.watch_finished("pipeline"), done_within=10)
    assert woke.reason == "reached" and woke.state["watches"]["pipeline"]["status"] == "ok"
    assert "{'processed': 8}" in loommux.as_text(woke.state["watches"]["pipeline"]["output"])
    tell("批准以后 pipeline 结束，返回值 {'processed': 8}")

    # 静默是等的那件事的动静：一个监视每 0.25 秒说一句，前台一格一声不吭；等这一格的人照样在静默闹钟处醒来。监视与前台
    # 这一格都停在旅程打开的门上：静默响的时候它们一定都还在，用时只说给看的人，不断言。
    chatting, hushed = Path(work) / "gate-chatter", Path(work) / "gate-hushed"
    await loommux.cell(
        build,
        "import os\nasync def chatter():\n    line = 0\n"
        f"    while not os.path.exists({str(chatting)!r}):\n        print('chatter', line)\n        line += 1\n        await anyio.sleep(0.25)\n"
        "watches.start('chatter', chatter())",
        done_within=1,
    )
    talked = await loommux.wait(
        build, lambda state: loommux.as_text(state["watches"]["chatter"]["output"]).count("\n") >= 2, done_within=10
    )
    assert talked.reason == "reached", talked.state["watches"]
    began = time.perf_counter()
    woke = await loommux.cell(build, awaited_until(hushed), done_within=20, longest_quiet=1)
    quiet_after = time.perf_counter() - began
    assert woke.reason == "quiet", woke
    chatter = woke.state["watches"]["chatter"]
    assert chatter["status"] == "running" and loommux.as_text(chatter["output"]).count("\n") >= 2, chatter
    tell(f"监视 chatter 在说话，前台一格不出声：{quiet_after:.2f} s 报 quiet（静默只看这一格）")
    hushed.touch()
    chatting.touch()
    assert (await loommux.wait(build, loommux.is_idle, done_within=10)).reason == "reached"
    woke = await loommux.wait(build, loommux.watch_finished("chatter"), done_within=10, on=loommux.watch_part("chatter"))
    assert woke.reason == "reached", woke


# 格子里起一个吃 300 MB 的子进程，再同步睡着：kernel 正忙。try/finally 让中断以后子进程也随之收掉。
HOG = """import subprocess, sys, time
hog = subprocess.Popen([sys.executable, "-c", "b = bytearray(300 * 2**20); import time; time.sleep(60)"])
try:
    time.sleep(30)
finally:
    hog.kill()
"""


async def act_5_board(bench: Workbench, train: ObjectHandle[Any]) -> None:
    act("第五幕 看板：一张 top，守护者不交格子就知道每个 kernel 在干什么、占多少")
    board = await bench.client.get("board")
    woke = await loommux.wait(
        board,
        lambda state: all(state["kernels"].get(name, {}).get("memory_mib") is not None for name in ("1", "2")),
        done_within=10,
    )
    assert woke.reason == "reached", woke.state
    rows = woke.state["kernels"]
    available = woke.state["machine"]["available_mib"]
    tell(f"看板上 1 号（build）{rows['1']['memory_mib']} MiB、2 号（train）{rows['2']['memory_mib']} MiB；这台机器可用 {available} MiB")
    ticket = str(await train.submit(HOG))
    woke = await loommux.wait(board, lambda state: (state["kernels"].get("2", {}).get("memory_mib") or 0) > 300, done_within=15)
    assert woke.reason == "reached", woke.state
    now = await snapshot(train)
    assert (now["status"], now["cell"]["ticket"]) == ("busy", ticket), now
    row = woke.state["kernels"]["2"]
    # 看板的这一行也是 top：状态与最近一格取自 kernel 对象的投影。
    assert (row["status"], row["cell"], row["cell_status"], row["pid"]) == ("busy", ticket, "running", now["pid"]), row
    tell(
        f"train 正在执行 {ticket}（同步睡着），看板这一行写着执行中、{ticket}，"
        f"读到这一生的 cgroup（连同格子起的子进程）{row['memory_mib']} MiB；格子槽位仍是 {ticket}"
    )
    await train.interrupt()
    finished = await loommux.wait(train, loommux.cell_finished(ticket), done_within=10)
    assert finished.state["cell"]["status"] == "error", finished


async def act_6_busy_and_interrupt(train: ObjectHandle[Any]) -> None:
    act("第六幕 忙时拒收，中断只结束前台格子")
    ticket = str(await train.submit("import anyio\nawait anyio.sleep(30)"))
    try:
        await train.submit("1 + 1")
    except CommandUnavailableError as refused:
        # 刚交进去的那一格可能还没开始：开始以后写 Out[n]，之前写票号。
        assert "还没跑完，跑完才能交下一格" in str(refused), refused
        tell(f"再交一格：{str(refused).split(': ', 1)[1]}")
    else:
        raise AssertionError("忙时应当拒收")
    running = await loommux.wait(train, lambda state: state["cell"]["status"] == "running", done_within=10)
    assert running.reason == "reached", running
    await train.interrupt()
    woke = await loommux.wait(train, loommux.cell_finished(ticket), done_within=10)
    assert woke.reason == "reached" and woke.state["cell"]["status"] == "error", woke
    assert "CancelledError" in (woke.state["cell"]["error"] or ""), woke
    tell(f"{ticket} 开始执行以后中断：{woke.state['cell']['error']!r}，kernel 回到 {woke.state['status']}")
    # 输出是终端的原料：程序写的颜色原样留在状态里（检查器照它画），醒来的那一页剥成看得见的字。
    colored = await loommux.cell(train, r'print("\x1b[31mred\x1b[0m and plain")', done_within=10)
    assert "\x1b[31mred\x1b[0m and plain" in colored.output, colored.output
    assert "red and plain" in repr(colored).splitlines() and "\x1b" not in repr(colored), repr(colored)
    tell("交一格打印红字：状态里留着转义码，醒来的那一页是“red and plain”")


async def act_7_slot_and_history(build: ObjectHandle[Any]) -> None:
    act("第七幕 覆盖与历史：槽位只放此刻，这一生的历史在 kernel 里，守护者在外面翻")
    failed = await loommux.cell(build, "print('before the error')\n1/0")
    assert failed.state["cell"]["status"] == "error", failed
    failed_ticket, failed_number = failed.state["cell"]["ticket"], failed.state["cell"]["number"]
    # 一格打印的都是它的产出：多长都整段在状态里；醒来的那一页交付有上界，超了换成提示语。
    rows, width = 12_000, len("row 00000 " + "." * 40 + "\n")
    woke = await loommux.cell(build, "for i in range(12_000):\n    print('row', str(i).zfill(5), '.' * 40)")
    assert woke.reason == "reached" and woke.state["cell"]["status"] == "ok", woke
    assert len(woke.output) == rows * width, len(woke.output)
    assert woke.output.startswith("row 00000 ") and woke.output.endswith("row 11999 " + "." * 40 + "\n"), woke.output[-80:]
    assert f"输出已省略：{rows:,} 行" in repr(woke) and "│" not in repr(woke), repr(woke)
    tell(f"一格打印 {rows * width:,} 字：整段在状态里，醒来的那一页超了 8,192 token，换成提示语")
    # 原文还在：紧接着在 kernel 里读它（读之前经记录器的收件箱放路标，上一格一定已经写下）。
    number = woke.state["cell"]["number"]
    assert f"Out[{number}]" in repr(woke), repr(woke)
    tail = await loommux.cell(build, f"print(*Out[{number}].splitlines()[-2:], sep='\\n')")
    assert tail.output == "".join(f"row {i:05d} {'.' * 40}\n" for i in (11998, 11999)), tail.output
    tell(f"提示语指向 Out[{number}]：紧接着交一格读它的末尾两行，原文都在")
    whole = await loommux.cell(build, "%%loommux --full-output\nfor i in range(12_000):\n    print('row', str(i).zfill(5), '.' * 40)")
    assert whole.state["cell"]["full_output"] and len(whole.output) == rows * width, whole.state["cell"]
    # 只数输出行：一格跑过一秒，旅程的秒表会在信封里说一句。
    page = repr(whole).splitlines()
    assert sum(line.startswith("row ") for line in page) == rows and "row 11999 " + "." * 40 in page, page[-3:]
    assert not any(line.startswith("输出已省略") for line in page), page[:4]
    tell(f"同一段输出写上 %%loommux --full-output：醒来的那一页整段交付，{rows:,} 行")

    # 报错的那一格已经被覆盖：槽位上是后来那一格，它打印的与回溯在这一生的历史里。
    entry = await written(build, failed_ticket)
    assert entry["number"] == failed_number and entry["source"] == "print('before the error')\n1/0", entry
    printed = loommux.as_text(entry["output"])
    assert printed.startswith("before the error\n") and "ZeroDivisionError" in printed, printed[-200:]
    tell(
        f"被覆盖的 {failed_ticket} 是 In[{failed_number}]：history(ticket=…) 翻回它打印的一行与回溯，"
        f"槽位上已是 {woke.state['cell']['ticket']}"
    )
    long = await written(build, woke.state["cell"]["ticket"])
    assert long["output"] == woke.parts
    entries = await browse(build)
    assert [entry["number"] for entry in entries] == list(range(1, len(entries) + 1)), entries
    assert "Pipeline" in entries[0]["source"] and entries[-1]["number"] == whole.state["cell"]["number"], entries[0]
    assert entries[-1]["source"].startswith("%%loommux --full-output\n"), entries[-1]["source"][:40]
    tell(
        f"history() 翻出这一生的 {len(entries)} 格，从 In[1]（登记管线的那一格）到 In[{entries[-1]['number']}]；"
        f"那 {rows * width:,} 字也整段在里面，格子头随原文进了历史"
    )


def training(done: Path) -> str:
    """前台一个同步的训练循环，每 0.6 秒更新一次 progress 并打印：它占着主线程，交一格会被拒。

    练完以后停在旅程打开的门上：
    看那几眼的时候它一定还在跑。"""

    return (
        "import time\nfor epoch in range(1, 6):\n    time.sleep(0.6)\n    progress = f'epoch {epoch}/5'\n    print(progress)\n"
        + held_until(done)
    )


async def act_8_a_look(train: ObjectHandle[Any], work: str) -> None:
    act("第八幕 看一眼：走子壳，前台忙着照样看，不进历史")
    trained, looked = Path(work) / "gate-trained", Path(work) / "gate-looked"
    await loommux.cell(train, "progress = 'epoch 0/5'\n'before the looks'")
    ticket = str(await train.submit(training(trained)))
    running = await loommux.wait(train, lambda state: "epoch 1/5" in loommux.as_text(state["output"]), done_within=10)
    assert running.reason == "reached", running
    began = time.perf_counter()
    seen = await loommux.look(train, "progress", done_within=5)
    took = time.perf_counter() - began
    assert seen.reason == "reached" and seen.state["glance"]["status"] == "ok", seen
    assert seen.output.startswith("'epoch ") and seen.state["status"] == "busy", seen
    tell(f"train 正在执行 {ticket}（同步训练），看一眼 progress：{seen.output.strip()}，{took:.2f} s 回来；kernel 仍是 busy")
    # 正在跑的那一格还没写进历史，记录器手上攒着它：看一眼读 Out，就是它此刻打到的地方。
    number = running.state["cell"]["number"]
    printed = await loommux.look(train, f"Out[{number}].splitlines()[-1]", done_within=5)
    assert printed.reason == "reached" and printed.output.startswith("'epoch "), printed
    tell(f"看一眼读正在跑的 In[{number}]：Out[{number}] 的最后一行是 {printed.output.strip()}")
    entries = await browse(train)
    assert (entries[-1]["ticket"], entries[-1]["output"]) == (ticket, None), entries[-1]
    assert entries[-2]["output"] == ["'before the looks'\n"], entries[-2]
    tell(f"kernel 忙着照样翻历史：正在跑的 {ticket} 是 In[{entries[-1]['number']}]，输出还没写进历史，在槽位上；前一格的输出在")
    names = await loommux.look(train, "%who str", done_within=5)
    assert "progress" in names.output, names
    tell(f"再看一眼命名空间（%who str）：{names.output.strip()}")
    # 一眼卡住时槽位停在“正在看”，再看被拒；中断只落在主线程，管不到它。等它自己看完：它停在旅程打开的门上。
    slow = str(await train.look(held_until(looked) + "'looked'"))
    try:
        await train.look("progress")
    except CommandUnavailableError as refused:
        tell(f"{slow} 还在看（它停在一扇门上），再看被拒：{refused}")
    else:
        raise AssertionError("上一眼没看完，下一眼却交进来了")
    looked.touch()
    woke = await loommux.wait(train, loommux.glance_finished(slow), done_within=10, on=loommux.glance_part)
    assert woke.reason == "reached" and woke.state["glance"]["status"] == "ok", woke
    trained.touch()
    assert (await loommux.wait(train, loommux.cell_finished(ticket), done_within=15)).reason == "reached"
    traces = await loommux.cell(train, "print(repr(_), [line for line in In if line in ('progress', '%who str')])")
    assert traces.output == "'before the looks' []\n", traces
    assert not any(entry["source"] in ("progress", "%who str") for entry in await browse(train)), "一眼进了历史"
    tell(f"训练结束以后看痕迹：_ 仍是 {traces.output.split(' [')[0]}，In 与这一生的历史里都没有那几眼")


async def act_9_environment_speaks(build: ObjectHandle[Any]) -> None:
    act("第九幕 环境的话：开机文件装进的环境（旅程的秒表、体征）经 notice 说话，不混进输出")
    woke = await loommux.cell(build, "import time\ntime.sleep(1.2)\nprint('slept')")
    assert woke.output == "slept\n", woke
    # 体征越线时随时会开口，所以按说话人认，不数条数。秒表说的是下界：这一格至少睡了 1.2 秒，机器慢只会更长。
    stopwatch = [notice for notice in woke.state["notices"] if notice.startswith("这一格跑了")]
    assert len(stopwatch) == 1, woke.state["notices"]
    said = re.fullmatch(r"这一格跑了 (\d+\.\d) 秒", stopwatch[0])
    assert said is not None and float(said[1]) >= 1.2, stopwatch
    tell(f"输出 {woke.output.strip()!r}；秒表说：{stopwatch[0]}")
    await loommux.cell(build, "vitals.every = 1")
    woke = await loommux.cell(build, "1 + 1")
    pulse = [notice for notice in woke.state["notices"] if notice.startswith("· 体征｜")]
    assert woke.output == "2\n" and pulse, woke.state
    # 醒来时看到的那一页上就有它，不必去翻 state。
    page = repr(woke).splitlines()
    assert pulse[0] in page[page.index("<notice>") :], repr(woke)
    tell(f"体征每格报一次平安：{pulse[0][:48]}…；输出只有 {woke.output.strip()!r}")
    # 环境的话有上界：一个说话者每格至多说多少 token。说超了是异常，换成一份指出说话与登记地方的报告。
    woke = await loommux.cell(build, "from loommux import speaker\nsay = speaker('长话', budget=50)\nsay('一句很长的话 ' * 60)")
    reports = [notice for notice in woke.state["notices"] if notice.startswith("⚠ 环境的话越过上界：「长话」")]
    assert len(reports) == 1 and "上界 50（登记时给的）" in reports[0], woke.state["notices"]
    assert "说话的地方：" in reports[0] and "登记的地方：" in reports[0] and "line 3" in reports[0], reports[0]
    page = repr(woke).splitlines()
    assert reports[0].splitlines()[0] in page[page.index("<notice>") :], repr(woke)
    tell(f"登记上界 50 的说话者说超了：那一页的信封里是报告——{reports[0].splitlines()[0][:44]}…，列出说话与登记的地方")


async def act_10_surprises(build: ObjectHandle[Any], train: ObjectHandle[Any]) -> None:
    act("第十幕 意外：监视出错、被取消，进程自己退出，重启")
    await loommux.cell(build, "broken = Pipeline(items=6, needs_approval=False, break_at=2)\nwatches.start('broken', broken.run())")
    woke = await loommux.wait(build, loommux.watch_finished("broken"), done_within=10)
    broken = woke.state["watches"]["broken"]
    assert (broken["status"], broken["error"]) == ("error", "RuntimeError: item 2 is malformed")
    assert "Traceback" in loommux.as_text(broken["output"])
    tell(f"监视自己抛异常：{broken['status']}，{broken['error']!r}，回溯在它的输出里")

    await loommux.cell(build, "watches.start('forever', anyio.sleep_forever())", done_within=1)
    await loommux.cell(build, "watches['forever'].cancel()")
    woke = await loommux.wait(build, loommux.watch_finished("forever"), done_within=10)
    assert woke.state["watches"]["forever"]["status"] == "cancelled"
    tell("在格子里取消监视：cancelled")

    old_pid = (await snapshot(train))["pid"]
    woke = await loommux.cell(train, "import os\nos._exit(3)")
    assert (woke.reason, woke.state["status"], woke.state["cell"]["status"]) == ("reached", "dead", "lost"), woke
    assert woke.state["error"] == "进程自己退出了，退出码 3"
    tell(f"进程自己退出：kernel {woke.state['status']}，这一格 {woke.state['cell']['status']}，{woke.state['error']}")
    remains = await browse(train)
    assert remains and remains[0]["number"] == 1, remains
    tell(f"进程不在了，这一生的历史还在：照样翻出 {len(remains)} 格，等重启或回收")
    try:
        await train.submit("1")
    except CommandUnavailableError as refused:
        tell(f"这时再交一格：{str(refused).split(': ', 1)[1]}")
    else:
        raise AssertionError("进程不在时应当拒收")
    await train.restart()
    woke = await loommux.wait(train, loommux.is_idle, done_within=30, longest_quiet=30)
    assert woke.reason == "reached" and woke.state["pid"] not in (None, old_pid)
    assert await browse(train) == [], "重启以后旧一生的历史应当删掉"
    again = await loommux.cell(train, "import time\ntime.sleep(1.1)")
    assert any(notice.startswith("这一格跑了") for notice in again.state["notices"]), again.state
    assert again.state["cell"]["number"] == 1, again.state["cell"]
    tell(f"重启以后空闲，新进程号 {woke.state['pid']}；旧一生的历史随它删掉，新一格是 In[1]；开机文件又执行了一遍，环境照常说话")

    await loommux.cell(build, "watches.start('slow', anyio.sleep_forever())", done_within=1)
    await build.restart()
    woke = await loommux.wait(build, loommux.is_idle, done_within=30, longest_quiet=30)
    assert woke.state["watches"]["slow"]["status"] == "lost", woke.state["watches"]
    again = await loommux.cell(build, "print(type(watches).__name__)")
    assert again.output == "Watches\n"
    tell("重启丢掉正在跑的监视：slow 记为 lost；新进程里登记处已经回来")


async def act_11_the_door(door: str, build: ObjectHandle[Any]) -> None:
    act("第十一幕 Agent 那扇门：隔着网络交一格，拿回的就是 Agent 读到的那一页")
    rows = 3_000
    async with httpx.AsyncClient(base_url=door, trust_env=False, timeout=60) as http:
        answer = await http.post("/kernels/1/cell", json={"source": f"for i in range({rows}):\n    print('line', i, '.' * 40)"})
        assert answer.status_code == 200 and answer.headers["content-type"].startswith("text/plain"), answer.text[:300]
        ticket = (await snapshot(build))["cell"]["ticket"]
        # 同一刻在 IPython 里等这一格，显示出来的就是门交回的那一页：那一页只由 Python 画一处。
        here = await loommux.wait(build, loommux.cell_finished(ticket))
        assert answer.text == repr(here), (answer.text[:300], repr(here)[:300])
        assert "输出已省略：" in answer.text and len(here.output.splitlines()) == rows, answer.text[:300]
        tell(f"POST /kernels/1/cell：交回 text/plain 的那一页，与 repr(Wakeup) 逐字相同；{rows:,} 行超了上界，换成提示语")
        raw = (await http.get("/objects/1/snapshot")).json()
        assert raw.get("state", raw)["output"] == here.parts
        tell(f"对象协议的快照照旧交回原文：{len(here.output):,} 字整段")
        refused = await http.post("/kernels/board/cell", json={"source": "1"})
        assert refused.status_code == 404, refused.text
        tell(f"board 不是 kernel：{refused.status_code} {refused.text}")


async def act_12_last_operation(bench: Workbench, daemon: ObjectHandle[Any], work: str) -> None:
    act("第十二幕 最后操作与回收：看板记着每个 kernel 最后一次被操作的时刻，回收带上看到的那一刻")
    board = await bench.client.get("board")
    stale = await bench.client.get(await daemon.create("stale", cwd=work))
    number = stale.descriptor.object_id
    assert (await loommux.wait(stale, loommux.is_idle, done_within=30, longest_quiet=30)).reason == "reached"
    opened = (await snapshot(stale))["touched"]

    async def row_until(check: Callable[[Mapping[str, Any]], bool]) -> dict[str, Any]:
        woke = await loommux.wait(board, lambda state: check(state["kernels"].get(number, {})), done_within=10)
        assert woke.reason == "reached", woke.state["kernels"].get(number)
        return woke.state["kernels"][number]

    # 观察与 kernel 自己的动静（拉起、就绪）不算操作：最后操作仍是申请的那一刻。
    await row_until(lambda row: row.get("touched") == opened and row.get("status") == "idle")
    tell(f"申请 stale 以后它一直空闲、只被观察：最后操作仍是申请的那一刻 {opened:%H:%M:%S}")
    # 这一格停在旅程打开的门上：看板一定看得到它在跑，跑完由旅程决定。
    ran = Path(work) / "gate-stale"
    ticket = str(await stale.submit(awaited_until(ran)))
    running = await row_until(lambda row: row.get("running") is True)
    assert running["touched"] > opened and running["cell"] == ticket, running
    ran.touch()
    finished = await loommux.wait(stale, loommux.cell_finished(ticket), done_within=10)
    seen = (await row_until(lambda row: row.get("running") is False))["touched"]
    assert seen == finished.state["touched"] == running["touched"], (seen, finished.state["touched"])
    tell(f"交一格：最后操作走到 {seen:%H:%M:%S}，跑着时看板那一行 running；格子跑完不改最后操作")

    # 页面勾选以后、按下回收之前，有人看了一眼：带着先前看到的那一刻去收，kernel 拒绝，什么都不改。
    await loommux.look(stale, "1 + 1", done_within=10)
    try:
        await stale.recycle(seen=seen)
    except loommux.OperatedSinceError as refused:
        tell(f"看到以后有人看了一眼，带着旧的那一刻回收：{refused}")
    else:
        raise AssertionError("最后操作已经变了，回收应当被拒")
    assert (await snapshot(stale))["status"] == "idle"
    current = (await snapshot(stale))["touched"]
    await row_until(lambda row: row.get("touched") == current)
    # 照页面的“选中合筛选的”：问看板的 select，拿它交回的那一刻去收；与自动回收是同一条规则。
    picks = await board.select("undeclared", {"idle_minutes": None, "away_minutes": None, "running": "exclude"})
    pick = next(pick for pick in picks if pick["kernel"] == number)
    assert pick["touched"] == current, (pick, current)
    await stale.recycle(seen=pick["touched"])
    gone = await loommux.wait(board, lambda state: number not in state["kernels"], done_within=10)
    assert gone.reason == "reached" and number not in await directory(bench.client), gone.state
    tell("照筛选挑出 stale（board.select），带着它交回的那一刻回收：收掉了，目录与看板上都没有 stale")

    policy = {"idle_minutes": 60, "away_minutes": None, "running": "include"}
    await daemon.set_recycle_when("undeclared", policy)
    assert (await snapshot(daemon))["recycle_when"] == {"undeclared": policy}
    try:
        await daemon.set_recycle_when("undeclared", {"idle_minutes": None, "away_minutes": None, "running": "exclude"})
    except loommux.TimelessPolicyError as refused:
        timeless = str(refused)
    else:
        raise AssertionError("没有时间的筛选存不成自动回收")
    await daemon.set_recycle_when("undeclared")
    assert (await snapshot(daemon))["recycle_when"] == {}
    # 最短的时限也是一分钟，旅程不等它真到期：拨快了时钟的回收器在 tests/keeper/test_recycling.py 里验。
    tell(f"自动回收存成筛选（60 分钟、在跑的也收），再关掉；没有时间的筛选被拒：{timeless}")


# train 里的一格：领一个 kernel 放进自己的组（train 是 2 号，helper 是 2/1），等它启动好，交一格。用的是 kernel 里的 Kernels 与原来那一套函数。
SIBLING = """%%loommux --done-within 60 --longest-quiet 60
import loommux
helper = await Kernels.create("helper", parent=Kernels.id)
await loommux.wait(helper, loommux.is_idle, done_within=30, longest_quiet=30)
print(Kernels.id, helper.descriptor.object_id, (await loommux.cell(helper, "21 * 2")).output, end="")
"""

# 等 helper 登记成监视：这一格马上结束，交它的调用在外面等它登记的 helper；helper 醒来那一页是监视的返回值。
SIBLING_WATCH = """%%loommux --done-within 60 --longest-quiet 60
watches.start("helper", loommux.cell(helper, "import time; time.sleep(1); print('hi from helper')"));
"""

# helper 的组里再开一个：组可以套组，号是 2/1/1。
NESTED = "probe = await Kernels.create('probe', parent=helper.descriptor.object_id)"


async def act_13_kernels_inside(bench: Workbench, train: ObjectHandle[Any]) -> None:
    act("第十三幕 kernel 里管别的 kernel：守护者把号与地址交给每一生，Kernels 连回来")
    woke = await loommux.cell(train, SIBLING)
    assert woke.state["cell"]["status"] == "ok" and woke.output == "2 2/1 42\n", woke
    helper = await bench.client.get("2/1")
    assert (await snapshot(helper))["cwd"] == (await snapshot(train))["cwd"]
    tell("train 里 Kernels.create('helper', parent=Kernels.id)：领到一台放进自己的组，号是 2/1，工作目录随 train，交回 42")

    woke = await loommux.cell(train, SIBLING_WATCH)
    cell, watch = woke.state["cell"], woke.state["watches"]["helper"]
    assert cell["status"] == "ok" and watch["status"] == "ok", woke
    # 这一格在 helper 跑完之前就结束了，train 的主壳随即空着；helper 那一页进了监视的输出。
    assert cell["finished"] < watch["finished"], (cell, watch)
    assert re.match(r"Out\[\d+\] · \d+(\.\d)? m?s:\nhi from helper\n", loommux.as_text(watch["output"])), watch["output"]
    page = repr(woke).splitlines()
    assert any(line.startswith("watch helper · ") for line in page) and "hi from helper" in page, repr(woke)
    tell("等 helper 登记成监视：这一格马上结束，交它的调用在外面等它；醒来那一页里套着 helper 醒来的那一页")

    woke = await loommux.cell(train, NESTED)
    assert woke.state["cell"]["status"] == "ok", woke
    probe = await bench.client.get("2/1/1")
    await loommux.cell(train, "await helper.recycle()")
    # 回收 helper 带走它整组：probe 随之回收，不必一台台去收。
    assert (await loommux.wait(probe, lambda _state: False, done_within=30, longest_quiet=30)).reason == "ended"
    gone = await loommux.wait(
        await bench.client.get("board"), lambda state: not any(name.startswith("2/") for name in state["kernels"]), done_within=10
    )
    assert gone.reason == "reached" and sorted(await directory(bench.client)) == ["1", "2", "board", "daemon", "presence"], gone.state
    tell("helper 的组里再开 2/1/1；train 里 await helper.recycle()，probe 随之回收，目录与看板上整组都不在了")


async def act_14_closing(bench: Workbench, build: ObjectHandle[Any], remote_build: ObjectHandle[Any]) -> int:
    act("第十四幕 收摊：回收一个 kernel，再关掉守护者")
    # 开发服务器式的进程：新会话里的 shell 再派生一个。它逃出了 kernel 的进程组，从前回收以后还活着。
    server = await loommux.cell(
        build, "import subprocess\nprint(subprocess.Popen(['sh', '-c', 'sleep 600 & wait'], start_new_session=True).pid)"
    )
    server_pid = int(server.output)
    server_exited = os.pidfd_open(server_pid)
    watching_now = anyio.Event()

    def never_but_noted(state: Mapping[str, Any]) -> bool:
        # 第一帧到了，说明隔着门的观察已经建立；这时再回收，它看到的是对象结束，而不是对象不存在。
        watching_now.set()
        return False

    woken: list[loommux.Wakeup] = []
    async with anyio.create_task_group() as tasks:

        async def watching() -> None:
            woken.append(await loommux.wait(remote_build, never_but_noted, done_within=60, longest_quiet=60))

        tasks.start_soon(watching)
        await watching_now.wait()
        await build.recycle()
    assert woken[0].reason == "ended", woken
    assert sorted(await directory(bench.client)) == ["2", "board", "daemon", "presence"]
    gone = await loommux.wait(await bench.client.get("board"), lambda state: "1" not in state["kernels"], done_within=10)
    assert gone.reason == "reached", gone.state
    try:
        with anyio.fail_after(5):
            await anyio.wait_readable(server_exited)
    finally:
        os.close(server_exited)
    tell(
        f"回收 build（1 号）：隔着门观察它的人以 {woken[0].reason} 醒来；目录里剩 train（2 号）、board、daemon 与 presence，看板上 1 号那一行也没了"
    )
    tell(f"build 起的开发服务器式进程 {server_pid} 在新会话里，逃出了进程组，也随这一生的 cgroup 收掉了")
    return (await snapshot(await bench.client.get("2")))["pid"]


async def epilogue_daemon_process() -> None:
    act("尾声 守护进程：同一个守护者托在进程里，隔着门用同样的句柄")
    # 服务器的日志写进一个临时文件：不搅进旁白，守护进程异常退出时随断言一起交出来。
    with tempfile.TemporaryFile() as log, tempfile.TemporaryDirectory(prefix="loommux-story-") as root:
        command = [sys.executable, "-m", "loommux", "serve", "--config", str(config_dir(Path(root), ENVIRONMENT)), "--announce"]
        async with await anyio.open_process(command, stdout=subprocess.PIPE, stderr=log) as server:
            # 收掉守护进程放在 finally：任何一条断言失败都先收掉它再浮出来；否则 Process.aclose 一直等一个没人叫它退出的进程。
            try:
                assert server.stdout is not None
                # 端口由系统挑，地址由守护进程报出来；报出来时它已经在听，所以不去探端口。
                with anyio.fail_after(30):
                    address = (await BufferedByteReceiveStream(server.stdout).receive_until(b"\n", 200)).decode()
                tell(f"loommux serve --config（port = 0）--announce：报出地址 {address}")
                async with (
                    httpx.AsyncClient(trust_env=False) as http,
                    PythonClient.remote(address, client=http) as client,
                ):
                    lab = await client.get(await (await client.get("daemon")).create("lab"))
                    assert (await loommux.wait(lab, loommux.is_idle, done_within=30, longest_quiet=30)).reason == "reached"
                    woke = await loommux.cell(lab, "import os\nprint(os.getpid())")
                    assert woke.state["cell"]["status"] == "ok", woke
                    kernel_pid = int(woke.output)
                await only_bash(address)
            finally:
                server.send_signal(signal.SIGINT)
                with anyio.CancelScope(shield=True), anyio.fail_after(30):
                    code = await server.wait()
        log.seek(0)
        assert code == 0, f"守护进程以 {code} 退出：\n{log.read().decode(errors='replace')[-2000:]}"
    try:
        os.kill(kernel_pid, 0)
    except ProcessLookupError:
        tell(f"loommux serve：远程申请 lab、交一格；Ctrl+C 以后进程以 {code} 退出，lab 的进程 {kernel_pid} 随之不在")
    else:
        raise AssertionError(f"守护进程退出以后 lab 的进程 {kernel_pid} 还活着")


async def only_bash(address: str) -> None:
    """只有一个 Bash 的 Agent：每一步都是一条 loommux 命令、一个新进程，什么都不留，每次带上地址与号。"""

    async def run(*args: str, stdin: str | None = None) -> tuple[int, str]:
        done = await anyio.run_process(
            [sys.executable, "-m", "loommux", "--url", address, *args],
            input=None if stdin is None else stdin.encode(),
            check=False,
        )
        assert not done.stderr, (args, done.stderr.decode())
        return done.returncode, done.stdout.decode()

    code, created = await run("daemon", "create", "--description", "shell")
    # 这个守护进程里 lab 已经是 1 号：申请交回的号写在 stdout 上，后面每条命令带上它。
    assert code == 0 and json.loads(created) == {"value": "2"}, (code, created)
    shell = json.loads(created)["value"]
    code, page = await run("wait", shell, "--done-within", "30", "--longest-quiet", "30")
    assert code == 0 and page.startswith("kernel 空闲，这一生还没交过格子"), page
    # 闹钟先响：那一页说还在跑、超出了写下的哪个预计，命令照样以 0 回来；接着等不带票号。这一格停在旅程打开的门上，闹钟一定先响。
    with tempfile.TemporaryDirectory(prefix="loommux-story-gate-") as gates:
        door = Path(gates) / "done"
        code, page = await run("cell", shell, "--done-within", "0.5", stdin=held_until(door) + "print('done')\n")
        assert code == 0 and re.fullmatch(r"Out\[1\] · \d+ ms · 还在跑 · 过了预计的 0.5 s · 接着等用 wait", page.splitlines()[0]), page
        door.touch()
        # 预估照实际写：门一开它就跑完，差不出 10 秒，第一行不写对账那一项。
        code, page = await run("wait", shell, "--done-within", "5", "--longest-quiet", "5")
    # 这个守护进程装着旅程的开机文件，秒表可能在那一页末尾的信封里说这一格跑了多久：只比这一格与它的输出。用时看门什么时候开。
    assert code == 0 and re.fullmatch(r"Out\[1\] · (\d+ ms|\d+\.\d s):", page.splitlines()[0]) and page.splitlines()[1] == "done", page
    code, history = await run("kernel", shell, "history")
    assert code == 0 and json.loads(history)["value"][0]["output"] == ["done\n"], history
    tell(
        "只有 Bash：daemon create 交回号、wait 等它启动好、cell 0.5 秒交回“还在跑”、wait 等到 done、kernel 2 history 读出这一格；每一步一个新进程"
    )


async def epilogue_daemon_killed() -> None:
    act("尾声 守护进程被 SIGKILL：来不及收尾，每一生自己收掉")
    with tempfile.TemporaryFile() as log, tempfile.TemporaryDirectory(prefix="loommux-story-") as root:
        command = [sys.executable, "-m", "loommux", "serve", "--config", str(config_dir(Path(root))), "--announce"]
        async with await anyio.open_process(command, stdout=subprocess.PIPE, stderr=log) as server:
            assert server.stdout is not None
            with anyio.fail_after(30):
                address = (await BufferedByteReceiveStream(server.stdout).receive_until(b"\n", 200)).decode()
            async with (
                httpx.AsyncClient(trust_env=False) as http,
                PythonClient.remote(address, client=http) as client,
            ):
                orphan = await client.get(await (await client.get("daemon")).create("orphan"))
                assert (await loommux.wait(orphan, loommux.is_idle, done_within=30, longest_quiet=30)).reason == "reached"
                woke = await loommux.cell(
                    orphan,
                    "import os, subprocess\nprint(os.getpid(), subprocess.Popen(['sleep', '300'], start_new_session=True).pid)",
                )
                assert woke.state["cell"]["status"] == "ok", woke
                kernel_pid, sleeper_pid = (int(part) for part in woke.output.split())
            # 先拿到两个进程的 pidfd：它们退出时变得可读，不必去猜进程号有没有被复用。
            exits = [os.pidfd_open(kernel_pid), os.pidfd_open(sleeper_pid)]
            server.kill()
            await server.wait()
    try:
        with anyio.fail_after(10):
            for exit_ in exits:
                await anyio.wait_readable(exit_)
    finally:
        for exit_ in exits:
            os.close(exit_)
    tell(f"守护进程被 SIGKILL：orphan 的进程 {kernel_pid} 与它在新会话里起的 sleep {sleeper_pid} 都由这一生的守夜人收掉")


async def main() -> None:
    began = time.perf_counter()
    before = {path.name for path in Path.cwd().iterdir()}
    with tempfile.TemporaryDirectory(prefix="loommux-story-") as work:
        bench = await Workbench.start()
        try:
            # 先开门，再把门的地址交给守护者（docs/how-to/host.rst）：kernel 里的 Kernels 连它。
            door = (await bench.serve(port=0, app=loommux.create_app)).address
            await bench.enter(partial(loommux.daemon, startup=[VITALS, ENVIRONMENT], url=door))
            # 回环地址直连：不读环境里的代理设置。
            connection = await Workbench.connect(door, http=lambda: httpx.AsyncClient(trust_env=False))
            remote_build: ObjectHandle[Any] | None = None
            try:
                daemon = await act_1_opening(bench, door)
                build, train = await act_2_kernels(bench, daemon, work)
                remote_build = await connection.client.get("1")
                await act_3_cells_only_start(build)
                await act_4_each_waits_alone(build, train, remote_build, work)
                await act_5_board(bench, train)
                await act_6_busy_and_interrupt(train)
                await act_7_slot_and_history(build)
                await act_8_a_look(train, work)
                await act_9_environment_speaks(build)
                await act_10_surprises(build, train)
                await act_11_the_door(door, build)
                await act_12_last_operation(bench, daemon, work)
                await act_13_kernels_inside(bench, train)
                train_pid = await act_14_closing(bench, build, remote_build)
            finally:
                await connection.aclose()
        finally:
            await bench.aclose()
    try:
        os.kill(train_pid, 0)
    except ProcessLookupError:
        tell(f"关掉守护者：train 的进程 {train_pid} 已经不在")
    else:
        raise AssertionError(f"守护者关掉以后 train 的进程 {train_pid} 还活着")
    await epilogue_daemon_process()
    await epilogue_daemon_killed()
    leftovers = {path.name for path in Path.cwd().iterdir()} - before
    assert not leftovers, f"当前目录里多出了 {leftovers}"
    print(f"\n十四幕与尾声走完，用时 {time.perf_counter() - began:.1f} s；当前目录里没有留下套接字或连接文件")


if __name__ == "__main__":
    anyio.run(main)
