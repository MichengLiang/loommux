"""kernel 里：``Kernels`` 连回守护者，管别的 kernel。

作为 IPython 扩展加载（``--ext loommux.in_kernel.prelude.kernels``）。守护者拉起每一生时，把这个 kernel 的号与自己的地址写进它的
环境；``Kernels`` 读这两样，第一次用时连回守护者。能力本来就在：kernel 用守护者的解释器启动，句柄与观察者的函数还是
那一套。为什么是这个样子，见 :ref:`kernel 里的 Kernels：每一生知道自己是谁、守护者在哪`。

模块顶层只导入标准库：每个 kernel 开机都加载这个扩展，而 Hypermorph 的客户端要导入 166 毫秒，不用它的 kernel 不该
付这笔账。
"""

from __future__ import annotations

import asyncio
import concurrent.futures
import contextlib
import os
import threading
from collections.abc import Iterator
from typing import TYPE_CHECKING, Any, cast

from loommux.contract.names import DAEMON_ID, KERNEL_VARIABLE, URL_VARIABLE
from loommux.contract.refusals import KeeperLeavingError, LetterTooLongError, NoDirectoryError, NoParentError

if TYPE_CHECKING:
    from hypermorph import ObjectHandle
    from hypermorph.workbench.host import WorkbenchConnection
    from IPython.core.interactiveshell import InteractiveShell


_NO_ADDRESS = (
    "守护者没有交出地址，Kernels 连不回去：IPython 里托管时先开门，再把门的地址交给它"
    "（partial(loommux.daemon, url=door.address)）；守护进程 loommux serve 总会交出自己的地址。"
)


class Kernels:
    """这个 kernel 连回守护者的入口：开子 kernel、取别的 kernel 的句柄、给别的 kernel 前面的人写信。

    ::

        import loommux
        build = await Kernels.create("跑测试", parent=Kernels.id)     # 子 kernel：守护者在这台名下发号，例如 7/1
        await loommux.wait(build)                                      # 等它启动好
        woke = await loommux.cell(build, "import pytest; pytest.main(['-q'])")
        await build.recycle()                                          # 用完回收
        board = await Kernels.get("board")                             # 守护者目录里的对象：kernel（写号）、daemon、board
        Kernels.id                                                     # 这台自己的号
        await Kernels.set_description("改跑全量测试")                   # 任务变了，改一句这台的描述
        await Kernels.post(8, "store.py 改完了，重启一下再用")          # 给 8 号写一封信，落在它的下一页末尾

    子 kernel 进了这台的组：这台被回收时它随之回收，重启时不受影响。它的号在句柄上（``build.descriptor.object_id``），
    访问它写完整的号，``await Kernels.get("7/1")``，在格子头里写 ``--kernel 7/1``。不给 ``parent`` 就是顶层的：不随这台
    回收，用完自己回收。

    在一格里等另一个 kernel，这台的主壳就在这一格里忙着。要它空着，把等待登记成监视，再在外面等这个监视::

        watches.start("build", loommux.cell(build, source, done_within=840, longest_quiet=45));   # 上次 812 秒、最长安静 38 秒

    中断等待的那一格只是不等了，被等的 kernel 照常跑；要停下它，``await build.interrupt()``。第一次用时连上，连接跨格子活着；
    主壳、监视与看一眼里都能用。
    """

    def __init__(self, identity: str, url: str | None) -> None:
        self.id = identity
        """这个 kernel 的号，也是它在守护者里的对象身份；组里的是完整的号，例如 ``7/1``。"""
        self.url = url
        """守护者的地址；守护者没有交出地址时为 None，这时除了 ``id`` 都用不了。"""
        self._lock = threading.Lock()
        # 连接只建一次，主壳、监视与看一眼（子壳的线程，另一个事件循环）都可能是第一个用的：所以等它的是一个线程间的
        # Future，谁都能在自己的循环里等。
        self._connection: concurrent.futures.Future[WorkbenchConnection] | None = None
        self._connecting: asyncio.Task[WorkbenchConnection] | None = None

    async def get(self, identity: str) -> ObjectHandle[Any]:
        """取守护者目录里 ``identity`` 这个对象的句柄：一个 kernel（写它的号），或 ``daemon``、``board``。

        :raises ObjectNotFoundError: 没有这个对象。
        :raises RuntimeError: 守护者没有交出地址。
        """

        connection = await self._connected()
        return await connection.client.get(identity)

    async def create(self, description: str, cwd: str | os.PathLike[str] | None = None, parent: str | None = None) -> ObjectHandle[Any]:
        """申请一个 kernel，交回它的句柄；守护者发给它的号在句柄上（``handle.descriptor.object_id``）。

        立即返回，kernel 这时在启动中：``await loommux.wait(handle)`` 等它启动好，再交格子。

        :param description: 这台 kernel 在做什么，一行；之后可以改。它不参与寻址，可以与别的 kernel 相同。
        :param cwd: 它的工作目录，开头的 ``~`` 是家目录；省略时取这个 kernel 此刻的工作目录，相对路径也按它解析。在 kernel 里写下的路径说的是
            这个 kernel 所在的地方，守护者的工作目录对它没有意义。
        :param parent: 放进哪个 kernel 的组，写它的号；放进自己的组写 ``parent=Kernels.id``。孩子的号在它名下另起，那个
            kernel 被回收时它随之回收。不给就是顶层的，不随这个 kernel 回收。
        :raises NoParentError: 没有这个号的 kernel，或它正在回收。
        :raises NoDirectoryError: ``cwd`` 不存在，或不是目录。
        :raises KeeperLeavingError: 守护者正在退出。
        :raises RuntimeError: 守护者没有交出地址。
        """

        import anyio

        directory = str(await (await anyio.Path(os.getcwd() if cwd is None else cwd).expanduser()).resolve())
        daemon = await self.get(DAEMON_ID)
        with _restoring(NoParentError, NoDirectoryError, KeeperLeavingError):
            identity = cast("str", await daemon.create(description, cwd=directory, parent=parent))
        return await self.get(identity)

    async def set_description(self, description: str) -> None:
        """改这台 kernel 的描述：它此后在做什么，一行。任务变了就改一句。

        看板、页面与 MCP ``use`` 的开场白读到的都是这一句；号不变。改别的 kernel，用它的句柄：
        ``await (await Kernels.get("7/1")).set_description("…")``。

        :raises ValueError: 描述不合：空着、全是空白，或不止一行。
        :raises RuntimeError: 守护者没有交出地址。
        """

        await (await self.get(self.id)).set_description(description)

    async def post(self, kernel: int | str, text: str) -> None:
        """给 ``kernel`` 号写一封信，落在用它的人的下一页末尾。署名不用写：对方看到的是这台的号与描述。

        他正等着那一台（``cell``、``wait``），信一到就先回来看到；闲着时，在他的下一页上看到；说完话停下的，信叫不醒他。

        :param kernel: 收信的 kernel 的号，组里的写完整的号，例如 ``"7/1"``。
        :raises ObjectNotFoundError: 没有这个号。
        :raises CommandUnavailableError: 它正在回收，不会再有下一页。
        :raises LetterTooLongError: 一页装不下（8,192 token）：长的写成文件，信里写路径。
        :raises RuntimeError: 守护者没有交出地址。
        """

        receiver = await self.get(str(kernel))
        with _restoring(LetterTooLongError):
            await receiver.post(text)

    async def _connected(self) -> WorkbenchConnection:
        if self.url is None:
            raise RuntimeError(_NO_ADDRESS)
        with self._lock:
            pending = self._connection
            if pending is None:
                pending = self._connection = concurrent.futures.Future()
                # 连接是一个单独的任务，不在第一个调用者的这次等待里：它被中断或取消，只是它走开，等着的别人照样拿到连接。
                self._connecting = asyncio.ensure_future(_connect(self.url, self.id))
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
            where = "守护者没有交出地址，连不回去"
        else:
            connection = self._connection
            connected = connection is not None and connection.done() and not connection.cancelled() and connection.exception() is None
            where = f"守护者在 {self.url}（{'已连上' if connected else '第一次用时连'}）"
        return (
            f"Kernels：这个 kernel 是 {self.id} 号，{where}。\n"
            "await Kernels.get(号) 取句柄（kernel、daemon、board），await Kernels.create(描述) 申请一个 kernel，"
            "await Kernels.post(号, 信) 给那一台前面的人写信，await Kernels.set_description(描述) 改这台的描述；"
            "等它用 loommux.cell、look、wait。"
        )


@contextlib.contextmanager
def _restoring(*errors: type[Exception]) -> Iterator[None]:
    """通用的句柄把守护者的公开异常交成 ``RemoteCommandError``：照共享的类型还原它，组不在就是 ``NoParentError``；不在 ``errors`` 里的原样抛。"""

    from hypermorph.clients.errors import RemoteCommandError, restore_error

    try:
        yield
    except RemoteCommandError as refused:
        restored = restore_error(refused, errors)
        if restored is refused:
            raise
        raise restored from refused


async def _connect(url: str, caller: str) -> WorkbenchConnection:
    """连回守护者：Hypermorph 的客户端在这里才导入。"""

    import httpx
    from hypermorph import Workbench

    # 回环地址不该绕进环境里的代理（Hypermorph 管家的命令行也这样连）。
    return await Workbench.connect(url, caller=caller, http=lambda: httpx.AsyncClient(trust_env=False))


def load_ipython_extension(shell: InteractiveShell) -> None:
    # 守护者拉起每一生时总写号，地址可能没有。%who 不列它：它属于 kernel，不是使用者的东西。
    shell.push({"Kernels": Kernels(os.environ[KERNEL_VARIABLE], os.environ.get(URL_VARIABLE))}, interactive=False)
