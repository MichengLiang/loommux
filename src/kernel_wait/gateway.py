"""驱动一个内核，并把它发出的每条消息归到一个可以被等待的地址。

地址有两种：格子的提交序号（整数），监视的名字（字符串）。读者任务按父消息号把 iopub 与
shell 上的消息归到地址的记录里，同时记入一条全局有序的流水；``Kernel.wait`` 只观察这些记录，
不向内核发送任何东西，所以放弃一次等待不在内核里留下任何痕迹。
"""

from __future__ import annotations

import os
import re
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import Any, Literal

import anyio
from anyio.abc import TaskGroup
from ipykernel.kernelspec import make_ipkernel_cmd
from jupyter_client.asynchronous.client import AsyncKernelClient
from jupyter_client.kernelspec import KernelSpec, KernelSpecManager
from jupyter_client.manager import AsyncKernelManager

from kernel_wait.kernelside import PROTOCOL_MIME

type Address = int | str

_ANSI = re.compile(r"\x1b\[[0-9;]*m")


@dataclass(eq=False)
class Entry:
    """流水里的一条：某个地址在某一刻说了什么，或者状态变成了什么。"""

    seq: int
    address: Address
    kind: str  # stdout | stderr | result | display | error | state
    text: str


@dataclass(eq=False)
class Record:
    """一个地址的记录。``ended`` 有值即已结束，此后 ``status`` 不再变化。"""

    address: Address
    kind: Literal["cell", "watch"]
    msg_id: str
    submitted: float
    status: str = "queued"  # queued | running，结束后为 ok | error | aborted | cancelled | lost
    error: str | None = None
    ended: float | None = None
    last_output: float | None = None
    entries: list[Entry] = field(default_factory=list)
    # 格子要等齐两条消息才算结束：shell 上的回执给出成败，iopub 上的 idle 说明输出已经到齐。
    reply_status: str | None = None
    idle: bool = False

    def output(self) -> str:
        return "".join(entry.text for entry in self.entries if entry.kind != "state")

    def last_lines(self, count: int = 5, width: int = 200) -> list[str]:
        return [line[:width] for line in self.output().splitlines()[-count:]]


class _OwnInterpreter(KernelSpecManager):
    """总是给出本进程解释器的内核规格。

    按名字查 ``python3`` 会先命中用户目录里登记的同名内核，它可能指向别的环境；
    这里的内核必须与网关同一个环境，才有 ``kernel_wait.kernelside`` 可加载。
    """

    def get_kernel_spec(self, kernel_name: str) -> KernelSpec:
        argv = make_ipkernel_cmd(extra_arguments=["--ext", "kernel_wait.kernelside"])
        return KernelSpec(argv=argv, display_name="kernel-wait", language="python")


class Kernel:
    """一个被驱动的内核，以及它的地址记录与流水。用 ``Kernel.running()`` 取得。"""

    def __init__(self, tasks: TaskGroup) -> None:
        self._tasks = tasks
        # ipc 传输不占 TCP 端口，也不触发"明文 TCP"警告。
        self._manager = AsyncKernelManager(kernel_spec_manager=_OwnInterpreter(), transport="ipc")
        self._client: AsyncKernelClient
        self._lifecycle = anyio.Lock()
        self._readers = anyio.CancelScope()
        self._readers_stopped = anyio.Event()
        self._by_msg: dict[str, Record] = {}
        self._by_address: dict[Address, Record] = {}
        self._journal: list[Entry] = []
        self._cells = 0
        self._executing: Record | None = None
        # 每次记录或流水有变化就换一个新事件并置位旧的；等待者先看状态、再取事件，中间没有 await，
        # 所以不会漏掉变化。
        self._bell = anyio.Event()
        self.waiters = 0

    @classmethod
    @asynccontextmanager
    async def running(cls) -> AsyncIterator[Kernel]:
        async with anyio.create_task_group() as tasks:
            kernel = cls(tasks)
            await kernel._launch()
            try:
                yield kernel
            finally:
                tasks.cancel_scope.cancel()
                with anyio.CancelScope(shield=True):
                    kernel._client.stop_channels()
                    await kernel._manager.shutdown_kernel(now=True)

    async def _launch(self) -> None:
        # 子进程看到管道会按块缓冲输出，静默计时器就会把一个正常打印的进程看成沉默。
        await self._manager.start_kernel(env={**os.environ, "PYTHONUNBUFFERED": "1"})
        self._client = self._manager.client()
        self._client.start_channels()
        await self._ready()

    async def _ready(self) -> None:
        # wait_for_ready 自己读 shell 与 iopub，所以读者必须在它之后才启动。
        await self._client.wait_for_ready(timeout=30)
        self._readers, self._readers_stopped = anyio.CancelScope(), anyio.Event()
        self._tasks.start_soon(self._read, self._readers, self._readers_stopped)

    async def _read(self, scope: anyio.CancelScope, stopped: anyio.Event) -> None:
        try:
            with scope:
                async with anyio.create_task_group() as readers:
                    readers.start_soon(self._read_channel, self._client.iopub_channel, self._on_iopub)
                    readers.start_soon(self._read_channel, self._client.shell_channel, self._on_shell)
        finally:
            stopped.set()

    @staticmethod
    async def _read_channel(channel: Any, handle: Callable[[dict[str, Any]], None]) -> None:
        while True:
            handle(await channel.get_msg(timeout=None))

    # ---- 读者：把消息归到地址 ----

    def _on_iopub(self, msg: dict[str, Any]) -> None:
        record = self._by_msg.get(msg["parent_header"].get("msg_id", ""))
        if record is None:
            return
        content = msg["content"]
        match msg["header"]["msg_type"]:
            case "execute_input":
                record.status, self._executing = "running", record
                self._log(record, "state", "running")
            case "stream":
                self._log(record, content["name"], content["text"])
            case "display_data" | "execute_result" as msg_type:
                data = content["data"]
                if PROTOCOL_MIME in data:
                    self._on_protocol(record, data[PROTOCOL_MIME])
                else:
                    kind = "result" if msg_type == "execute_result" else "display"
                    self._log(record, kind, data.get("text/plain", "") + "\n")
            case "error":
                record.error = f"{content['ename']}: {content['evalue']}"
                self._log(record, "error", _ANSI.sub("", "\n".join(content["traceback"])) + "\n")
            case "status" if content["execution_state"] == "idle" and record.kind == "cell":
                record.idle = True
                self._finish_cell_when_complete(record)
            case _:
                pass

    def _on_shell(self, msg: dict[str, Any]) -> None:
        record = self._by_msg.get(msg["parent_header"].get("msg_id", ""))
        if record is not None and msg["header"]["msg_type"] == "execute_reply":
            record.reply_status = msg["content"]["status"]
            self._finish_cell_when_complete(record)

    def _on_protocol(self, record: Record, payload: dict[str, Any]) -> None:
        match payload["event"]:
            case "registered":  # 到达时的 record 是登记它的格子
                watch = Record(payload["name"], "watch", payload["msg_id"], anyio.current_time(), status="running")
                self._adopt(watch)
                self._log(watch, "state", "running")
            case "done":  # 到达时的 record 是监视自己
                record.error = payload["error"]
                self._finish(record, payload["status"])
            case _:
                pass

    def _finish_cell_when_complete(self, record: Record) -> None:
        if record.idle and record.reply_status is not None:
            self._finish(record, record.reply_status)

    def _adopt(self, record: Record) -> None:
        self._by_msg[record.msg_id] = record
        self._by_address[record.address] = record

    def _finish(self, record: Record, status: str) -> None:
        if record.ended is not None:
            return
        record.status, record.ended = status, anyio.current_time()
        if self._executing is record:
            self._executing = None
        self._log(record, "state", status)

    def _log(self, record: Record, kind: str, text: str) -> None:
        entry = Entry(len(self._journal) + 1, record.address, kind, text)
        self._journal.append(entry)
        record.entries.append(entry)
        if kind != "state":
            record.last_output = anyio.current_time()
        bell, self._bell = self._bell, anyio.Event()
        bell.set()

    # ---- 对外：提交、等待、旁观、生命周期 ----

    def __contains__(self, address: object) -> bool:
        return address in self._by_address

    def submit(self, source: str) -> Record:
        """把一个格子交给内核，立即返回它的记录。"""
        # stop_on_error=False：一个格子出错或被中断时，已经排队的格子照常执行，不被内核整批丢弃。
        msg_id = self._client.execute(source, stop_on_error=False)
        self._cells += 1
        record = Record(self._cells, "cell", msg_id, anyio.current_time())
        self._adopt(record)
        self._log(record, "state", "queued")
        return record

    async def wait(self, on: Sequence[Address], total: float, silence: float) -> dict[str, Any]:
        """观察若干地址，直到其中一个结束、它们沉默了 ``silence`` 秒、或者过了 ``total`` 秒。

        ``on`` 为空表示"此刻还没结束的任何一个"。已经结束的地址立即返回，所以先发生、后来等不会漏。
        静默从本次调用开始与最后一次输出两者中较晚的一刻算起；两个时限同时到，报告静默。
        地址不存在时抛 ``KeyError``。
        """
        targets = [self._by_address[address] for address in on] if on else self._pending()
        began = anyio.current_time()
        if not targets:
            return self._report("nothing_pending", began)
        self.waiters += 1
        try:
            while True:
                ended = [record for record in targets if record.ended is not None]
                if ended:
                    first = min(ended, key=lambda record: record.ended or 0.0)
                    return self._report("finished", began) | self._describe_finished(first)
                outputs = [record.last_output for record in targets if record.last_output is not None]
                quiet_since = max([began, *outputs])
                now = anyio.current_time()
                if now >= quiet_since + silence:
                    running = [self._describe_running(record, now) for record in targets]
                    return self._report("silent", began) | {"silent_seconds": round(now - quiet_since, 3), "running": running}
                if now >= began + total:
                    return self._report("timeout", began) | {
                        "running": [self._describe_running(record, now) for record in targets]
                    }
                bell = self._bell
                with anyio.move_on_at(min(quiet_since + silence, began + total)):
                    await bell.wait()
        finally:
            self.waiters -= 1

    def _pending(self) -> list[Record]:
        return [record for record in self._by_address.values() if record.ended is None]

    def _report(self, reason: str, began: float) -> dict[str, Any]:
        return {
            "reason": reason,
            "waited": round(anyio.current_time() - began, 3),
            "pending": [record.address for record in self._pending()],
            "busy": self._executing.address if self._executing else None,
            "cursor": len(self._journal),
        }

    @staticmethod
    def _describe_finished(record: Record) -> dict[str, Any]:
        return {
            "address": record.address,
            "kind": record.kind,
            "status": record.status,
            "error": record.error,
            "elapsed": round((record.ended or 0.0) - record.submitted, 3),
            "output": record.output(),
        }

    @staticmethod
    def _describe_running(record: Record, now: float) -> dict[str, Any]:
        return {
            "address": record.address,
            "status": record.status,
            "elapsed": round(now - record.submitted, 3),
            "last_lines": record.last_lines(),
        }

    async def follow(self, after: int = 0) -> AsyncIterator[Entry]:
        """从流水的第 ``after`` 条之后开始，逐条给出，没有新的就等。"""
        while True:
            while after < len(self._journal):
                entry = self._journal[after]
                after += 1
                yield entry
            bell = self._bell
            await bell.wait()

    def status(self) -> dict[str, Any]:
        now = anyio.current_time()
        return {
            "busy": self._executing.address if self._executing else None,
            "waiters": self.waiters,
            "cursor": len(self._journal),
            "records": [
                {
                    "address": record.address,
                    "kind": record.kind,
                    "status": record.status,
                    "elapsed": round((record.ended or now) - record.submitted, 3),
                }
                for record in self._by_address.values()
            ],
        }

    async def interrupt(self) -> None:
        """中断前台格子。信号发给内核的整个进程组，格子启动的子进程也会收到。"""
        await self._manager.interrupt_kernel()

    async def restart(self) -> None:
        """重启内核。没结束的格子与监视随旧进程一起消失，记为 ``lost``，等它们的人随即醒来。"""
        async with self._lifecycle:
            self._readers.cancel()
            await self._readers_stopped.wait()
            for record in self._pending():
                self._finish(record, "lost")
            await self._manager.restart_kernel(now=True)
            await self._ready()


def unless_gone(wait: Callable[[], Awaitable[dict[str, Any]]], gone: Callable[[], Awaitable[None]]):
    """运行 ``wait``；``gone`` 先返回（调用方离开）时取消它。离开时返回 ``None``。"""

    async def held() -> dict[str, Any] | None:
        report: dict[str, Any] | None = None
        async with anyio.create_task_group() as tasks:

            async def leave() -> None:
                await gone()
                tasks.cancel_scope.cancel()

            tasks.start_soon(leave)
            report = await wait()
            tasks.cancel_scope.cancel()
        return report

    return held()
