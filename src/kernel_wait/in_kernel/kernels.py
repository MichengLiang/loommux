"""kernel 里：``Kernels`` 连回守护者，管别的 kernel。

作为 IPython 扩展加载（``--ext kernel_wait.in_kernel.kernels``）。守护者拉起每一生时，把这个 kernel 的名字与自己的地址写进它的
环境；``Kernels`` 读这两样，第一次用时连回守护者。能力本来就在：kernel 用守护者的解释器启动，句柄与观察者的函数还是
那一套。为什么是这个样子，见 :ref:`kernel 里的 Kernels：每一生知道自己是谁、守护者在哪`。

模块顶层只导入标准库：每个 kernel 开机都加载这个扩展，而 Hypermorph 的客户端要导入 166 毫秒，不用它的 kernel 不该
付这笔账。
"""

from __future__ import annotations

import asyncio
import concurrent.futures
import os
import threading
from typing import TYPE_CHECKING, Any

from kernel_wait.contract.names import DAEMON_ID, NAME_VARIABLE, URL_VARIABLE

if TYPE_CHECKING:
    from hypermorph import ObjectHandle
    from hypermorph.workbench.host import WorkbenchConnection
    from IPython.core.interactiveshell import InteractiveShell


_NO_ADDRESS = (
    "守护者没有交出地址，Kernels 连不回去：IPython 里托管时先开门，再把门的地址交给它"
    "（partial(kernel_wait.daemon, url=door.address)）；守护进程 kernel-wait serve 总会交出自己的地址。"
)


class Kernels:
    """这个 kernel 连回守护者的入口：开子 kernel、取别的 kernel 的句柄。

    ::

        import kernel_wait
        build = await Kernels.create("build", parent=Kernels.name)   # 子 kernel，身份是 <这台的名字>/build
        await kernel_wait.wait(build)                                  # 等它启动好
        woke = await kernel_wait.cell(build, "import pytest; pytest.main(['-q'])")
        await build.recycle()                                          # 用完回收
        board = await Kernels.get("board")                             # 守护者目录里的对象：kernel、daemon、board
        Kernels.name                                                   # 这台自己的名字

    子 kernel 进了这台的组：这台被回收时它随之回收，重启时不受影响；别的 kernel 也开一个 ``build`` 不会撞名。访问它写完整的
    身份，``await Kernels.get(f"{Kernels.name}/build")``，在格子头里写 ``--kernel <这台的名字>/build``。不给 ``parent`` 就是
    顶层的：名字是全局的，不随这台回收，用完自己回收。

    在一格里等另一个 kernel，这台的主壳就在这一格里忙着。要它空着，把等待登记成监视，再在外面等这个监视::

        watches.start("build", kernel_wait.cell(build, source, timeout=900, silence=120));

    中断等待的那一格只是不等了，被等的 kernel 照常跑；要停下它，``await build.interrupt()``。第一次 ``get`` 或 ``create`` 时
    连上，连接跨格子活着；主壳、监视与看一眼里都能用。
    """

    def __init__(self, name: str, url: str | None) -> None:
        self.name = name
        """这个 kernel 的名字，也是它在守护者里的对象身份。"""
        self.url = url
        """守护者的地址；守护者没有交出地址时为 None，这时 ``get`` 与 ``create`` 用不了。"""
        self._lock = threading.Lock()
        # 连接只建一次，主壳、监视与看一眼（子壳的线程，另一个事件循环）都可能是第一个用的：所以等它的是一个线程间的
        # Future，谁都能在自己的循环里等。
        self._connection: concurrent.futures.Future[WorkbenchConnection] | None = None
        self._connecting: asyncio.Task[WorkbenchConnection] | None = None

    async def get(self, name: str) -> ObjectHandle[Any]:
        """取守护者目录里名字为 ``name`` 的对象的句柄：一个 kernel，或 ``daemon``、``board``。

        :raises ObjectNotFoundError: 没有这个对象。
        :raises RuntimeError: 守护者没有交出地址。
        """

        connection = await self._connected()
        return await connection.client.get(name)

    async def create(self, name: str, cwd: str | os.PathLike[str] | None = None, parent: str | None = None) -> ObjectHandle[Any]:
        """申请一个 kernel，交回它的句柄。

        立即返回，kernel 这时在启动中：``await kernel_wait.wait(handle)`` 等它启动好，再交格子。

        :param name: kernel 的名字；不给 parent 时它就是对象身份。名字里不能有 ``/``。
        :param cwd: 它的工作目录；省略时取这个 kernel 此刻的工作目录，相对路径也按它解析。在 kernel 里写下的路径说的是
            这个 kernel 所在的地方，守护者的工作目录对它没有意义。
        :param parent: 放进哪个 kernel 的组，身份是 ``parent/name``；放进自己的组写 ``parent=Kernels.name``。那个 kernel
            被回收时它随之回收。不给就是顶层的，不随这个 kernel 回收。
        :raises NameTakenError: 身份已经被占用。
        :raises SlashInNameError: 名字里有 ``/``。
        :raises NoParentError: 没有叫 parent 的 kernel，或它正在回收。
        :raises RuntimeError: 守护者没有交出地址。
        """

        import anyio

        directory = str(await anyio.Path(os.getcwd() if cwd is None else cwd).resolve())
        daemon = await self.get(DAEMON_ID)
        from hypermorph.clients.errors import RemoteCommandError, restore_error

        try:
            await daemon.create(name, cwd=directory, parent=parent)
        except RemoteCommandError as refused:
            # 通用的句柄把守护者的公开异常交成 RemoteCommandError；照共享的类型还原它，撞名就是 NameTakenError。在这里才
            # 导入守护者一侧的模块：只有被拒的这一刻要它。
            from kernel_wait.contract.refusals import NameTakenError, NoParentError, SlashInNameError

            restored = restore_error(refused, (NameTakenError, SlashInNameError, NoParentError))
            if restored is refused:
                raise
            raise restored from refused
        return await self.get(name if parent is None else f"{parent}/{name}")

    async def _connected(self) -> WorkbenchConnection:
        if self.url is None:
            raise RuntimeError(_NO_ADDRESS)
        with self._lock:
            pending = self._connection
            if pending is None:
                pending = self._connection = concurrent.futures.Future()
                # 连接是一个单独的任务，不在第一个调用者的这次等待里：它被中断或取消，只是它走开，等着的别人照样拿到连接。
                self._connecting = asyncio.ensure_future(_connect(self.url, self.name))
                self._connecting.add_done_callback(lambda task: self._settle(pending, task))
        # wrap_future 会把这次等待的取消传回 pending，连接就跟着没了：隔一层 shield，走开的只是这一位。
        return await asyncio.shield(asyncio.wrap_future(pending))

    def _settle(self, pending: concurrent.futures.Future[WorkbenchConnection], task: asyncio.Task[WorkbenchConnection]) -> None:
        """连接的任务了结：交给等着的人；没连上时腾空，下一次用时再连。"""

        error = None if task.cancelled() else task.exception()
        if not task.cancelled() and error is None:
            pending.set_result(task.result())
            return
        with self._lock:
            self._connection = None
            self._connecting = None
        if error is None:
            pending.cancel()
        else:
            pending.set_exception(error)

    def __repr__(self) -> str:
        if self.url is None:
            where = "守护者没有交出地址，get 与 create 用不了"
        else:
            connection = self._connection
            connected = connection is not None and connection.done() and not connection.cancelled() and connection.exception() is None
            where = f"守护者在 {self.url}（{'已连上' if connected else '第一次用时连'}）"
        return (
            f"Kernels：这个 kernel 是 {self.name}，{where}。\n"
            "await Kernels.get(名字) 取句柄（kernel、daemon、board），await Kernels.create(名字) 申请一个 kernel；"
            "等它用 kernel_wait.cell、look、wait。"
        )


async def _connect(url: str, caller: str) -> WorkbenchConnection:
    """连回守护者：Hypermorph 的客户端在这里才导入。"""

    import httpx
    from hypermorph import Workbench

    # 回环地址不该绕进环境里的代理（Hypermorph 管家的命令行也这样连）。
    return await Workbench.connect(url, caller=caller, http=lambda: httpx.AsyncClient(trust_env=False))


def load_ipython_extension(shell: InteractiveShell) -> None:
    # 守护者拉起每一生时总写名字，地址可能没有。%who 不列它：它属于 kernel，不是使用者的东西。
    shell.push({"Kernels": Kernels(os.environ[NAME_VARIABLE], os.environ.get(URL_VARIABLE))}, interactive=False)
