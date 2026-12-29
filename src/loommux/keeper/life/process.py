"""一个 kernel 进程：启动、执行、看一眼、重启、停下并收掉这一生、等它退出。

它在这一生的边界里用守护者的解释器、从守护者留下的那一份代码启动；边界按部署的人选的名字、通信方式、等退出与工作目录向本机的平台要（``platforms.keeper``）。每一生
有自己的历史库，这一生结束时删掉。

见 :ref:`一生一个 cgroup`、:ref:`收掉以前先道别`、:ref:`这一生的边界`。
"""

from __future__ import annotations

import contextlib
import logging
import os
import shutil
import sys
import tempfile
import threading
import time
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from queue import Empty

import anyio
from jupyter_client.asynchronous.client import AsyncKernelClient
from jupyter_client.kernelspec import KernelSpec, KernelSpecManager
from jupyter_client.manager import AsyncKernelManager

from loommux.contract import logs
from loommux.contract.names import BOUNDARY_VARIABLE, KERNEL_VARIABLE, LOG_FD_VARIABLE, LOG_LEVEL_VARIABLE, URL_VARIABLE
from loommux.contract.refusals import BrokenCodeError
from loommux.contract.sideband import EXPECTATION_KEY, Expectation
from loommux.keeper.life.code import Code
from loommux.platforms import WARDEN_FILE
from loommux.platforms.keeper import Boundary, Enclosure, enclosures, native

_log = logging.getLogger(__name__)

# 开机文件在这段时间里执行；过了还没就绪，就当作没能启动。
READY_SECONDS = 30

# 拉起到一半就要收时，等这一生的边界立起来的上界。立起来只要毫秒；上界只防卡住时停不下来。
SETTLE_SECONDS = 5

# 请 kernel 退出以后等它多久。里面最久的收场是 kiteline 的：几根被同步代码占住的线共用约 2 秒（:ref:`收掉以前先道别`）。
LEAVE_SECONDS = 3

# kernel 走了以后，等余下的多久：没有主人替它们收的那几个。
FOLLOW_SECONDS = 1

# 等 kernel 走的时候隔多久再点一次名（:ref:`这一生的边界`）。
MUSTER_SECONDS = 0.1

# 试开一台新代码的上界：这期间 daemon 对象的锁占着，别人申请不了 kernel。不执行开机文件，平时半秒。
TRIAL_SECONDS = 10


@dataclass(frozen=True)
class Provisions:
    """守护者交给每一生的几样，对它的每台 kernel 都一样。"""

    startup: Sequence[str]
    """开机文件，依次执行。"""
    url: str | None
    """连回守护者的地址；没有时 kernel 里用不了 ``Kernels``。"""
    boundary: str
    """哪一种边界：名字由守护者核对过（daemon 托管时按平台的 enclosure 解析），这里只取。"""
    code: Code
    """从哪一份代码起；每次拉起时看它此刻指着哪一份。"""


class _OwnInterpreter(KernelSpecManager):
    """总是交出“在这一生的边界里运行的守护者的解释器 + 那一份代码的入口 + 这个 kernel 的历史库 + 开机文件”这一份内核规格。

    按名字查 ``python3`` 会先命中用户目录里登记的同名内核，它可能指向别的环境；kernel 必须与守护者在同一个环境。开机加载哪些扩展由入口自己说
    （``in_kernel/launch.py``），这里只说这一生的事。

    见 :ref:`kernel 用哪一份代码：与守护者同一份，换新的要说一声`、:ref:`这一生的历史`。
    """

    def __init__(self, identity: str, provisions: Provisions, history: Path, *, strict: bool) -> None:
        super().__init__()
        self._identity = identity
        self._provisions = provisions
        self._history = history
        self._strict = strict

    def get_kernel_spec(self, kernel_name: str) -> KernelSpec:
        command = [
            sys.executable,
            str(self._provisions.code.launcher),
            *("-f", "{connection_file}"),
            # 不指定时 IPython 写 IPYTHONDIR 下所有 IPython 共用的历史库，每一格的输入永远留在那里；历史属于这一生。
            f"--HistoryManager.hist_file={self._history}",
            *(f"--IPKernelApp.exec_files={path}" for path in self._provisions.startup),
            # 平时一个扩展加载出错，IPython 报出来、接着加载下一个；试开时有一样不成就算不成。
            *(("--IPKernelApp.reraise_ipython_extension_failures=True",) if self._strict else ()),
        ]
        # 号只在一个守护者里唯一：每天的、开发用的、测试起的守护者同时在跑时都有 1 号，标签带上守护者的进程号才认得出是哪一台。
        argv = enclosures[self._provisions.boundary].enclose(command, f"{self._identity} · 守护者 {os.getpid()}")
        return KernelSpec(argv=argv, display_name="loommux", language="python")


class _Launch:
    """一次拉起的经过。两种 control 等待都可能只抛一个没有正文的 Empty，只有等的人知道在等谁。

    见 :ref:`没能启动时只报一次`。
    """

    def __init__(self) -> None:
        self.stage: str
        self.stage_seconds: dict[str, float] = {}
        self._started = time.monotonic()
        self.seconds = 0.0

    @contextlib.contextmanager
    def measure(self, stage: str) -> Iterator[None]:
        if stage != "recheck":
            self.stage = stage
        started = time.monotonic()
        try:
            yield
        finally:
            now = time.monotonic()
            self.stage_seconds[stage] = round(now - started, 3)
            self.seconds = round(now - self._started, 3)

    def describe(self, error: BaseException) -> str:
        step = logs.LAUNCH_STAGES[self.stage]
        spent = f"（本步 {self.stage_seconds[self.stage]:.3f} 秒）"
        if self.stage in ("open_subshell", "kernel_info") and isinstance(error, Empty):
            return f"{step}时没有收到回答{spent}；Empty"
        return f"{step}失败{spent}：{type(error).__name__}: {error}"


class KernelProcess:
    """一个 kernel 进程、连着它的客户端，以及它这一生的边界、子壳与历史库。"""

    def __init__(self, *, identity: str, cwd: str, provisions: Provisions, sockets: Path, errors: Path | None = None) -> None:
        """``errors`` 给了，就是试开（:func:`try_out`）：标准错误写进这个文件，扩展有一样加载不成就起不来。"""

        self._errors = errors
        self._identity = identity
        self._cwd = cwd
        self._provisions = provisions
        self._sockets = sockets
        self._history = sockets / "history.sqlite"
        # 哪一种边界；_boundary 是这一生那一个边界本身。
        self._enclosure = enclosures[provisions.boundary]
        self._manager: AsyncKernelManager | None = None
        self._client: AsyncKernelClient | None = None
        self._boundary: Boundary | None = None
        # 这一生的边界收过了：收到一半被取消以后再收一次时，不再道别、也不再记一条。
        self._reaped = False
        # 这一生的守夜人的进程号，道别时放过它；守夜人没起来时是空的。
        self._warden: frozenset[int] = frozenset()
        self._subshell: str | None = None
        self._versions: tuple[str, str] | None = None

    @property
    def started(self) -> bool:
        """有一个进程在管着（活着，或已经自己退出、还没清理）。"""
        return self._manager is not None and self._manager.has_kernel

    @property
    def client(self) -> AsyncKernelClient:
        assert self._client is not None, "进程还没有启动"
        return self._client

    @property
    def pid(self) -> int:
        assert self._manager is not None, "进程还没有启动"
        provisioner = self._manager.provisioner
        assert provisioner is not None, "进程还没有启动"
        return provisioner.pid  # pyright: ignore[reportAttributeAccessIssue] -- LocalProvisioner 的属性

    @property
    def boundary(self) -> Boundary | None:
        """这一生的边界；还没拉起，或这一生已经收掉时为 None。kernel 进程自己退出以后它还在，直到重启或停下。"""
        return self._boundary

    @property
    def history(self) -> Path:
        """这一生的历史库。每一生用同一个路径：上一生的在这一生开机之前已经删掉。"""
        return self._history

    @property
    def versions(self) -> tuple[str, str]:
        """这一生的 Python 与 IPython 版本，就绪时问来的。"""
        assert self._versions is not None, "进程还没有就绪"
        return self._versions

    def cwd(self) -> str | None:
        """进程此刻的工作目录，向平台要：不要 kernel 配合，前台正忙、kernel 卡住也读得到。进程已经不在时为 None。"""
        return native.cwd(self.pid)

    async def start(self) -> None:
        """拉起一生：起进程，建一个连着它的客户端，等它就绪。"""
        self.launch = _Launch()
        with self.launch.measure("spawn"):
            if self._manager is None:
                # 通信的东西放进守护者的临时目录：不落进谁的当前目录，路径也短（套接字的路径有上限，见平台的 transport）。
                self._manager = AsyncKernelManager(connection_file=str(self._sockets / "kernel.json"), **native.transport(self._sockets))
            await self._spawn(self._manager)
        with self.launch.measure("channels"):
            self._client = self._manager.client()
            # 不起心跳通道：客户端由 manager 建，jupyter_client 问死活问的是 manager 的进程，loommux 没有一处读心跳。心跳线程
            # 在 stop() 落在它第一次建 socket 途中时会把 _running 改回 True、空转重建 socket，撞满 1023 个以线程异常退出
            # （loommux#007，https://github.com/jupyter/jupyter_client/issues/1167）；拉起到一半就收正是这个时刻。
            self._client.start_channels(hb=False)
        await self._ready()

    def state_before_cleanup(self, error: BaseException) -> str:
        """启动失败时只看，不经 manager.poll 收尸（:ref:`这一生的边界`）。"""
        try:
            if not self.started:
                return "not_started"
            return "exited" if native.gone(self.pid) else "alive"
        except Exception as probe:  # noqa: BLE001 - 诊断不能盖过原错，随原错的回溯写进日志
            error.add_note(f"查询进程状态失败：{probe!r}")
            return "unknown"

    async def _spawn(self, manager: AsyncKernelManager) -> None:
        # 在这里建、不在构造时：建不出来（盘满）就是这一台没能启动，原因写在它身上；构造在监督的舱壁之外，会带倒守护者（loommux#065）。
        self._sockets.mkdir(exist_ok=True)
        # 输出按块缓冲时，观察者的静默闹钟会把正常打印的进程看成沉默。
        environment = {**os.environ, "PYTHONUNBUFFERED": "1", KERNEL_VARIABLE: self._identity, BOUNDARY_VARIABLE: self._provisions.boundary}
        # 守护者可能就开在另一个守护者的 kernel 里：没有地址时也去掉继承来的那一个，这一生不连到祖辈那里去。
        environment.pop(URL_VARIABLE, None)
        if self._provisions.url is not None:
            environment[URL_VARIABLE] = self._provisions.url
        # 每一生一根日志管道（:ref:`日志：发生过什么，写给看守的人与复盘的人`）：写端交给 kernel（怎样交由平台定），守护者只留读端。重启是新的一生、
        # 新的一根：旧的那根在旧进程收掉时读到结尾。
        reading, writing = os.pipe()
        environment[LOG_FD_VARIABLE], handing = native.hand_over(writing)
        environment[LOG_LEVEL_VARIABLE] = logging.getLevelName(logging.getLogger().getEffectiveLevel())
        # manager 把第一次取到的规格缓存着，换一个 spec manager 它才重新取：重启也要从 Code 此刻指着的那一份起。
        manager.kernel_spec_manager = _OwnInterpreter(self._identity, self._provisions, self._history, strict=self._errors is not None)
        try:
            with contextlib.nullcontext() if self._errors is None else self._errors.open("wb") as errors:
                if errors is not None:
                    handing["stderr"] = errors
                await manager.start_kernel(cwd=self._cwd, env=environment, **handing)
        except BaseException:
            os.close(reading)
            raise
        finally:
            os.close(writing)
        # 线程，不是事件循环上的任务：事件循环卡住时照样读；读不动的管道满了，kernel 那一侧只会丢记录，不会卡住。
        threading.Thread(target=_relay, args=(reading, self._identity), name=f"loommux log {self._identity}", daemon=True).start()

    def execute(self, source: str, expectation: Expectation | None = None) -> str:
        """交一格，交回它的父消息号。

        交它的人说了预估时写进 execute_request 的 metadata（workbench 的第三条约定，:ref:`期限往里说一层`）：秒数从这条消息头的
        ``date`` 算起。从守护者收下到这里发出只隔一次事务，毫秒级；读的一方各留了余量。``jupyter_client`` 的 ``execute`` 不收
        metadata，所以同 :meth:`look` 自己拼消息，内容与它拼的一样。
        """
        # stop_on_error=False：一格出错以后，kernel 不在随后的一小段时间里丢弃接着交来的格子。
        # allow_stdin=False：没有一扇门送得进键盘输入。不说的话 input() 一直等，那一格永远在跑；说了它当场报错。
        content = {
            "code": source,
            "silent": False,
            "store_history": True,
            "user_expressions": {},
            "allow_stdin": False,
            "stop_on_error": False,
        }
        metadata = {} if expectation is None else {EXPECTATION_KEY: dict(expectation)}
        message = self.client.session.msg("execute_request", content, metadata=metadata)
        self.client.shell_channel.send(message)
        return message["header"]["msg_id"]

    def look(self, source: str) -> str:
        """看一眼：在这一生的子壳里执行，不进历史；交回它的父消息号。

        子壳是 kernel 里的另一个线程（ipykernel 7 的子壳，JEP 91），前台这一格占着主线程时照样执行。jupyter_client 的
        ``execute`` 不收子壳，所以这里自己拼 ``execute_request``，把子壳写进消息头。
        """

        assert self._subshell is not None, "这一生还没有子壳"
        content = {
            "code": source,
            "silent": False,
            "store_history": False,
            "user_expressions": {},
            "allow_stdin": False,
            "stop_on_error": False,
        }
        message = self.client.session.msg("execute_request", content)
        message["header"]["subshell_id"] = self._subshell
        self.client.shell_channel.send(message)
        return message["header"]["msg_id"]

    async def _ready(self) -> None:
        """等 kernel 就绪，记下这一生的边界与子壳。没等到，而原因是边界开不起来时，换成开边界的那个工具自己的话。

        那个工具的错误写在守护者的标准错误里，kernel 对象上只看得到"kernel 没回答就退出了"；平台再试一次接住那句话。只在没等到
        时才这样做，正常拉起不多花什么。
        """
        try:
            with self.launch.measure("ready"):
                await self.client.wait_for_ready(timeout=READY_SECONDS)
        except RuntimeError as error:
            # 线程里问：平台的这一次再试要起一个进程、等它说完。
            try:
                with self.launch.measure("recheck"):
                    reason = await anyio.to_thread.run_sync(self._enclosure.unstarted_reason)
            except Exception as probe:  # noqa: BLE001 - 复查没有结论，随原错的回溯写进日志
                error.add_note(f"复查进程边界失败：{probe!r}")
                reason = None
            if reason is not None:
                raise RuntimeError(reason) from error
            raise
        with self.launch.measure("boundary"):
            self._boundary = self._enclosure.boundary_of(self.pid)
            self._warden = _warden_in(self._sockets)
        with self.launch.measure("open_subshell"):
            self._subshell = await self._open_subshell()
        with self.launch.measure("kernel_info"):
            self._versions = await self._kernel_info()

    async def _open_subshell(self) -> str:
        """在 control 通道上申请一个子壳，交回它的编号。子壳属于这一生：进程重启或退出，它随之不在。

        control 通道上只有守护者自己就绪时问的这几个请求，一次一个（中断是信号，看板读边界），读者也不读它，所以下一条
        回答就是它的；仍按父消息号核对，认错了宁可失败。
        """

        request = self.client.session.msg("create_subshell_request", {})
        self.client.control_channel.send(request)
        reply = await self.client.get_control_msg(timeout=READY_SECONDS)
        if reply["parent_header"].get("msg_id") != request["header"]["msg_id"] or reply["content"].get("status") != "ok":
            raise RuntimeError(f"kernel 没开出子壳：{reply['content']}")
        return reply["content"]["subshell_id"]

    async def _kernel_info(self) -> tuple[str, str]:
        """这一生的 Python 与 IPython 版本：Jupyter 前端连上 kernel 时问的 ``kernel_info``，同样走 control 通道。

        ``wait_for_ready`` 在 shell 上问过一次、把回答丢了；读者读 shell，就绪以后再在那里问，回答会落到读者手里。
        """

        request = self.client.session.msg("kernel_info_request", {})
        self.client.control_channel.send(request)
        reply = await self.client.get_control_msg(timeout=READY_SECONDS)
        if reply["parent_header"].get("msg_id") != request["header"]["msg_id"]:
            raise RuntimeError(f"kernel 没答 kernel_info：{reply['content']}")
        return reply["content"]["language_info"]["version"], reply["content"]["implementation_version"]

    async def stop(self, *, farewell: bool = True, restart: bool = False) -> None:
        """先道别，再收掉这一生派生的全部进程，停下进程，删掉它的连接文件、套接字与历史库。重复调用无事。

        先收边界，再请 jupyter_client 收它拉起的那一个进程：它先杀 kernel 的话，kernel 的后代在这之间换了父进程，有的平台就
        认不出它们（:ref:`这一生的边界`）。

        重启是 ``stop(restart=True)`` 再 :meth:`start`：连接信息留着，下一生接着用。不用 jupyter_client 的 ``restart_kernel``：它在一次调用里
        杀旧起新，中间没有空档，启动参数又不变，新一生会打开旧一生的历史库接着写。

        ``farewell`` 为假时不道别，直接收。道别途中被取消，是有人催它快走：边界在取消交出去以前收掉，之后再调一次，做完余下的。
        """
        # 拉起到一半就收（开机文件超时、拉起被取消）时还没记下这一生：进程还在的话，等它的边界立起来，一起收。
        if self._boundary is None and self.started:
            self._boundary = await _settled(self.pid, self._enclosure)
        await self._take_down(farewell=farewell, restart=restart)
        if self._manager is not None:
            if self._manager.has_kernel:
                await self._manager.shutdown_kernel(now=True, restart=restart)
            else:
                # 创建进程之前也可能已经写了连接文件。
                await self._manager.cleanup_resources(restart=restart)
            if not restart:
                # 启动失败也走这里。完整收尾销毁了 manager 的 ZMQ Context，之后重启必须连 manager 一起换。
                self._manager = None
        self._end_life()

    async def _take_down(self, *, farewell: bool, restart: bool) -> None:
        """收掉这一生：就绪过的先道别，然后边界里还在的全部收到 SIGKILL。还没记下边界、已经收过时什么都不做。

        道别是礼数，一个不剩是承诺：道别里出了错、中途被取消，边界都照收。
        """
        boundary = self._boundary
        if boundary is None or self._reaped:
            return
        started = time.monotonic()
        # 子壳是就绪的最后几步里开的：没有它，就是拉起到一半，里面还没有谁有东西要收。
        farewell = farewell and self._subshell is not None
        asked = farewell and not native.gone(self.pid)
        try:
            if asked:
                await self._ask_kernel(boundary, restart=restart)
            if farewell:
                await self._ask_the_rest(boundary)
        except Exception as error:  # noqa: BLE001 - 收边界不能因为道别出错而不做；回溯写进日志
            logs.event(_log, "crash", where="跟这一生道别", error=error)
        finally:
            left = native.gone(self.pid) if asked else None
            # 屏蔽：取消说的是“别客气了”，不是“别收了”。
            with anyio.CancelScope(shield=True):
                killed = await anyio.to_thread.run_sync(_reap, boundary, self._warden)
                self._reaped = True
                # 试开的那一生不是谁的 kernel，不记。
                if self._errors is None:
                    logs.event(_log, "kernel.ended", left=left, killed=killed, seconds=round(time.monotonic() - started, 3))

    async def _ask_kernel(self, boundary: Boundary, *, restart: bool) -> None:
        """请 kernel 自己退出，等它走，至多 ``LEAVE_SECONDS``。

        先对它说，再对余下的说，也不能一起说：里面的东西按谁起了谁一环一环地收，这个次序只有 kernel 知道；它收到 SIGTERM 会当场就死，``atexit`` 与
        没落盘的字都没了（:ref:`收掉以前先道别`）。
        """
        await anyio.to_thread.run_sync(boundary.muster)
        # 前台那一格占着主线程时，请它退出的那一句要等它跑完；空闲的 kernel 不理会中断，所以不问忙不忙。
        native.interrupt(self.pid)
        self.client.control_channel.send(self.client.session.msg("shutdown_request", {"restart": restart}))
        with anyio.move_on_after(LEAVE_SECONDS):
            async with anyio.create_task_group() as tasks:
                tasks.start_soon(_keep_mustering, boundary)
                await self.exited()
                tasks.cancel_scope.cancel()

    async def _ask_the_rest(self, boundary: Boundary) -> None:
        """请余下的停下，等它们走，至多 ``FOLLOW_SECONDS``。

        不对 kernel 说，却等它：等满了期限还没走的，多半正等着某个后代，后代一走，它还来得及跑 ``atexit``。守夜人既不请、也不等：它守到边界收掉
        的那一刻，这中间守护者若被杀，收这一生的只有它。
        """
        await anyio.to_thread.run_sync(boundary.ask, {self.pid, *self._warden})
        with anyio.move_on_after(FOLLOW_SECONDS):
            # 等的是操作系统里的外部状态，没有一处能等“整个边界空了”的事件，只能隔一会儿问一次平台。kernel 另问一句：退出的进程先离开 cgroup，
            # 过一小会儿才看得到它退出了，只看名单会在这中间把走了的记成没走。
            while await anyio.to_thread.run_sync(boundary.remaining, self._warden) or not native.gone(self.pid):  # noqa: ASYNC110
                await anyio.sleep(0.02)

    def _end_life(self) -> None:
        """这一生结束：关掉连着它的客户端，忘掉它的边界与子壳，删掉它的历史库。进程自己退出时不调它：那一生留到重启或回收。

        客户端不留给下一生：它的通道里可能还有上一生没人读走的回答，就绪探测只看种类，会当成新一生的
        （:ref:`kernel 进程 <kernel 的一生：拉起、边界与收尾::推出的形状::kernel 进程>`）。
        """
        self._boundary = None
        self._reaped = False
        self._subshell = None
        # 下一生的守夜人没起来时，不能认成这一生的那个号。
        self._warden = frozenset()
        (self._sockets / WARDEN_FILE).unlink(missing_ok=True)
        # 连同 SQLite 留在旁边的日志文件（-journal，或换成 WAL 时的 -wal 与 -shm）。
        for path in self._sockets.glob(f"{self._history.name}*"):
            path.unlink(missing_ok=True)
        # 排在最后：它要是出错，上面几样已经忘掉，下一生不会带着这一生的“边界收过了”，回收时漏收。
        self._disconnect()

    def _disconnect(self) -> None:
        """关掉连着它的客户端；还没连上、已经关过了时什么都不做。

        先放下再关：关的时候出错，再来一遍不会撞上同一个错。关到一半出错，也把它的 Context 连同剩下的 socket 关掉：留着，它们以同一个身份连着同一组
        套接字，下一生的回答可能送到它们那里，新的一生就一直等不到就绪（实测四次里一次）。
        """

        client, self._client = self._client, None
        if client is not None:
            try:
                client.stop_channels()
            finally:
                client.context.destroy(linger=0)

    async def let_go(self) -> None:
        """这一生收不掉，不再管它了：关掉守护者这一侧连着它的一切，不碰进程，也不收尸。

        平时这些由 :meth:`stop` 在收完边界以后关；收边界一直出错，走不到那里。不关，守护者的事件循环还拿着几个 socket，连接就一直漏着；循环先关了，它们
        整团成为垃圾，``Context.__del__`` 又会把回收垃圾的那个线程堵死：它靠弱引用找自己的 socket，那时弱引用已经清空，一个没关就去等它们都关掉
        （loommux#072）。一份关得出错，另一份照样关。
        """
        try:
            self._disconnect()
        finally:
            if self._manager is not None:
                await self._manager.cleanup_resources()

    async def exited(self) -> int | None:
        """等这个进程退出，交回退出码。

        不收尸（不经 jupyter_client 的 ``poll``）：僵尸占着这个进程号，直到这一生由重启或回收结束、jupyter_client 停进程时才收。收早了，进程号可能
        被别的进程用上，以进程组号与 kernel 为根认成员的边界（进程树）就会把别人的进程组当成这一生收掉（:ref:`这一生的边界`）。
        """
        descriptor = native.exit_descriptor(self.pid)
        try:
            await anyio.wait_readable(descriptor)
        finally:
            os.close(descriptor)
        return native.exit_code(self.pid)


async def try_out(provisions: Provisions, sockets: Path, package: Path) -> None:
    """从 ``package`` 那一份 ``loommux`` 试开一台，起得来就收掉：不执行开机文件，扩展有一样加载不成就算不成。

    :raises BrokenCodeError: 没有起来；原因是它在标准错误里说的最后一句。
    """

    home = Path(tempfile.mkdtemp(dir=sockets))
    errors = home / "stderr"
    process = KernelProcess(
        identity="试开", cwd=str(home), provisions=replace(provisions, startup=(), code=Code(package, "")), sockets=home, errors=errors
    )
    try:
        with anyio.fail_after(TRIAL_SECONDS):
            await process.start()
    except (RuntimeError, TimeoutError) as error:
        said = errors.read_text(encoding="utf-8", errors="replace").strip().splitlines() if errors.exists() else []
        last = said[-1] if said else ""
        if isinstance(error, TimeoutError):
            # 这时它还活着，最后一行不一定是缘故：两样都说。
            why = f"{TRIAL_SECONDS} 秒里没有就绪{f'；它在标准错误里的最后一行：{last}' if last else ''}"
        else:
            why = last or str(error)
        raise BrokenCodeError(f"用盘上此刻的 in_kernel 试开一台，没有起来，没有换：{why}") from error
    finally:
        with anyio.CancelScope(shield=True):
            # 没有执行开机文件，也没有交过格子：里面没有谁有东西要收。
            await process.stop(farewell=False)
        shutil.rmtree(home, ignore_errors=True)


def _relay(reading: int, identity: str) -> None:
    """读一生的日志管道直到结尾（这一生的进程都退出了）：每一行还原成记录，补上号，交给守护者的日志。"""

    with open(reading, "rb") as pipe:
        for raw in pipe:
            record = logs.record_from_json(raw.decode(errors="replace").rstrip("\n"), f"kernel {identity}")
            # 号排在最前，与守护者这一侧的记录一样（logs.event 把 kernel、launch、door 排在前面）。
            if isinstance(fields := getattr(record, "fields", None), dict) and "kernel" not in fields:
                record.fields = {"kernel": identity, **fields}
            if dropped := getattr(record, "dropped", 0):
                logs.event(_log, "log.dropped", kernel=identity, count=dropped)
            # 照记录上的 logger 名交出去：级别在 kernel 那一侧已经筛过，这里只经过滤器与处理器。
            logging.getLogger(record.name).handle(record)


def _warden_in(home: Path) -> frozenset[int]:
    """这一生的守夜人的进程号，它起来时写在这一生的目录里；没起来（``lifeline.absent``）时是空的。"""

    try:
        return frozenset({int((home / WARDEN_FILE).read_text())})
    except FileNotFoundError:
        return frozenset()


async def _keep_mustering(boundary: Boundary) -> None:
    """等 kernel 走的那几秒里它还在起新的（接到中断收拾现场时、``atexit`` 里），隔一会儿再点一次名。"""

    while True:
        await anyio.sleep(MUSTER_SECONDS)
        await anyio.to_thread.run_sync(boundary.muster)


def _reap(boundary: Boundary, warden: frozenset[int]) -> int | None:
    """数一数还剩几个，再收掉；交回数到的，数不出时为 None。在线程里跑。"""

    try:
        return boundary.remaining(warden)
    except Exception as error:  # noqa: BLE001 - 收边界不能因为数不出而不做；回溯写进日志
        logs.event(_log, "crash", where="跟这一生道别", error=error)
        return None
    finally:
        boundary.reap()


async def _settled(pid: int, enclosure: Enclosure) -> Boundary | None:
    """拉起到一半的 kernel 的边界：等它立起来；进程先退出了，或等到上界，就是 None。

    为什么不能不等就收，写在那一种边界的 ``settled`` 上（scope：systemd-run 握手时被杀会留下一个永远不收的空 scope，loommux#004）。
    """

    with anyio.move_on_after(SETTLE_SECONDS):
        # 等的是操作系统里的外部状态（进程进了它的边界），没有可以等的事件，只能隔一会儿问一次平台。
        while not native.gone(pid):
            if (boundary := enclosure.settled(pid)) is not None:
                return boundary
            await anyio.sleep(0.002)
        return None
    # 等到上界还没立起来：这一生的边界找不到，停下时收不了它，它派生的进程可能漏收（号与第几次拉起在上下文里）。
    logs.event(_log, "kernel.boundary_missing")
    return None
