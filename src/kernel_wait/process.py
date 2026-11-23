"""一个 kernel 进程：用守护者的解释器启动，经 ipc 通信；启动、执行、中断、重启、停下、等它退出。"""

from __future__ import annotations

import os
from collections.abc import Sequence
from pathlib import Path

import anyio
from ipykernel.kernelspec import make_ipkernel_cmd
from jupyter_client.asynchronous.client import AsyncKernelClient
from jupyter_client.kernelspec import KernelSpec, KernelSpecManager
from jupyter_client.manager import AsyncKernelManager

# 开机文件在这段时间里执行；过了还没就绪，就当作没能启动。
READY_SECONDS = 30


class _OwnInterpreter(KernelSpecManager):
    """总是交出"守护者的解释器 + 监视登记处 + 开机文件"这一份内核规格。

    按名字查 ``python3`` 会先命中用户目录里登记的同名内核，它可能指向别的环境；kernel 必须与守护者在同一个环境，
    才有 ``kernel_wait.watches`` 可加载。
    """

    def __init__(self, startup: Sequence[str]) -> None:
        super().__init__()
        self._startup = list(startup)

    def get_kernel_spec(self, kernel_name: str) -> KernelSpec:
        arguments = ["--ext", "kernel_wait.watches", *(f"--IPKernelApp.exec_files={path}" for path in self._startup)]
        return KernelSpec(argv=make_ipkernel_cmd(extra_arguments=arguments), display_name="kernel-wait", language="python")


class KernelProcess:
    """一个 kernel 进程与连着它的客户端。"""

    def __init__(self, *, cwd: str, startup: Sequence[str], sockets: Path) -> None:
        self._cwd = cwd
        self._sockets = sockets
        # ipc 的套接字以 ip 为前缀建在文件系统上（kernel-1 … kernel-5）。放进守护者的临时目录：不落进谁的当前目录，
        # 路径也短——Unix 套接字的路径不能超过 108 字节。
        self._manager = AsyncKernelManager(
            kernel_spec_manager=_OwnInterpreter(startup),
            transport="ipc",
            ip=str(sockets / "kernel"),
            connection_file=str(sockets / "kernel.json"),
        )
        self._client: AsyncKernelClient | None = None

    @property
    def started(self) -> bool:
        """有一个进程在管着（活着，或已经自己退出、还没清理）。"""
        return self._manager.has_kernel

    @property
    def client(self) -> AsyncKernelClient:
        assert self._client is not None, "进程还没有启动"
        return self._client

    @property
    def pid(self) -> int:
        provisioner = self._manager.provisioner
        assert provisioner is not None, "进程还没有启动"
        return provisioner.pid  # pyright: ignore[reportAttributeAccessIssue] -- LocalProvisioner 的属性

    async def start(self) -> None:
        # 输出按块缓冲时，观察者的静默闹钟会把正常打印的进程看成沉默。
        await self._manager.start_kernel(cwd=self._cwd, env={**os.environ, "PYTHONUNBUFFERED": "1"})
        self._client = self._manager.client()
        self._client.start_channels()
        await self._client.wait_for_ready(timeout=READY_SECONDS)

    def execute(self, source: str) -> str:
        """交一格，交回它的父消息号。"""
        # stop_on_error=False：一格出错以后，kernel 不在随后的一小段时间里丢弃接着交来的格子。
        return self.client.execute(source, stop_on_error=False)

    async def interrupt(self) -> None:
        """对 kernel 的进程组发 SIGINT。"""
        await self._manager.interrupt_kernel()

    async def restart(self) -> None:
        """杀掉旧进程，用同一份连接信息起一个新的；客户端的通道重新连上，开机文件再执行一遍。"""
        await self._manager.restart_kernel(now=True)
        await self.client.wait_for_ready(timeout=READY_SECONDS)

    async def stop(self) -> None:
        """停下进程，删掉它的连接文件与套接字。重复调用无事。"""
        if self._client is not None:
            self._client.stop_channels()
            self._client = None
        if self._manager.has_kernel:
            await self._manager.shutdown_kernel(now=True)

    async def exited(self) -> int | None:
        """等这个进程退出，交回退出码。"""
        descriptor = os.pidfd_open(self.pid)
        try:
            await anyio.wait_readable(descriptor)
        finally:
            os.close(descriptor)
        provisioner = self._manager.provisioner
        return None if provisioner is None else await provisioner.poll()
