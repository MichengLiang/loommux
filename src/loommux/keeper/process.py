"""一个 kernel 进程：启动、执行、看一眼、重启、停下并收掉这一生、等它退出。

它在自己的 scope 里用守护者的解释器启动，经 ipc 通信。每一生有自己的历史库，这一生结束时删掉。

见 :ref:`一生一个 cgroup`。
"""

from __future__ import annotations

import contextlib
import logging
import os
import threading
from collections.abc import Sequence
from pathlib import Path

import anyio
from ipykernel.kernelspec import make_ipkernel_cmd
from jupyter_client.asynchronous.client import AsyncKernelClient
from jupyter_client.kernelspec import KernelSpec, KernelSpecManager
from jupyter_client.manager import AsyncKernelManager

from loommux.contract import logs
from loommux.contract.names import LOG_FD_VARIABLE, LOG_LEVEL_VARIABLE, NAME_VARIABLE, URL_VARIABLE

_log = logging.getLogger(__name__)

# 开机文件在这段时间里执行；过了还没就绪，就当作没能启动。
READY_SECONDS = 30

# 拉起到一半就要收时，等 systemd-run 把 kernel 搬进它的 scope 的上界。握手只要毫秒；上界只防 systemd 卡住时停不下来。
SETTLE_SECONDS = 5

# kernel 的每一生放进 systemd 用户实例的一个新 scope：派生的进程换得掉进程组与会话，换不掉 cgroup，这一生结束时对它写
# cgroup.kill 就一个不剩。--scope 让 systemd-run 把自己放进 scope 再 exec 成 kernel，
# 进程号不变；--collect 让 scope 空了就被收走，不论里面的进程怎样退出。
SCOPE = ("systemd-run", "--user", "--scope", "--quiet", "--collect")


class _OwnInterpreter(KernelSpecManager):
    """总是交出"在新 scope 里运行的守护者的解释器 + 监视登记处 + 这个 kernel 的历史库 + 守夜人 + 开机文件"这一份内核规格。

    按名字查 ``python3`` 会先命中用户目录里登记的同名内核，它可能指向别的环境；kernel 必须与守护者在同一个环境，
    才有 ``loommux.in_kernel.watches`` 可加载。

    见 :ref:`守护者不在了，这一生自己收掉`、:ref:`格子头：提交与等待写在一起`、:ref:`环境的话：信封、上界与来源`、:ref:`kernel 里的 Kernels：每一生知道自己是谁、守护者在哪`、:ref:`这一生的历史`。
    """

    def __init__(self, name: str, startup: Sequence[str], history: Path) -> None:
        super().__init__()
        self._name = name
        self._startup = list(startup)
        self._history = history

    def get_kernel_spec(self, kernel_name: str) -> KernelSpec:
        arguments = [
            # 第一个加载：后面几个扩展说的话与崩溃都经它的管道汇进守护者的日志。
            *("--ext", "loommux.in_kernel.logs"),
            # 紧跟着改回 ipykernel 为 notebook 前端写的颜色：要早于守夜人派生进程、早于开机文件（那里有意设的照旧作数）。
            *("--ext", "loommux.in_kernel.environment"),
            *(
                "--ext",
                "loommux.in_kernel.watches",
                "--ext",
                "loommux.in_kernel.wakeup",
                "--ext",
                "loommux.in_kernel.underscore",
                "--ext",
                "loommux.in_kernel.quiet",
                "--ext",
                "loommux.in_kernel.figures",
            ),
            # 中断落在开头的钩子里也结束这一格。包在 figures 已经包好的 events.trigger 外面：别的事件与线程经它交给 figures。
            *("--ext", "loommux.in_kernel.interrupt"),
            # 每个执行请求都有回执：处理函数冲出中断或异常、回执还没发时补一份，读者才认得这一格结束了。
            *("--ext", "loommux.in_kernel.reply"),
            # obj? 的说明打印出来，不写成 page payload：读的一方只读 IOPub。
            *("--ext", "loommux.in_kernel.pager"),
            *("--ext", "loommux.in_kernel.history"),
            # 守护者来不及收尾就消失时，这一生自己收掉。
            *("--ext", "loommux.in_kernel.lifeline"),
            # 格子头在输入转换时化掉，正文就是这一格本身。
            *("--ext", "loommux.in_kernel.header"),
            # 交来的是源码，不是粘贴的会话记录：IPython 的提示符剥离会改写 cell magic 的正文与字符串里的 doctest。
            *("--ext", "loommux.in_kernel.verbatim"),
            # 环境的话发出之前补上说话的地方：越过上界时凭它指出是谁。
            *("--ext", "loommux.in_kernel.sideband"),
            # 连回守护者、管别的 kernel；名字与地址在环境里。
            *("--ext", "loommux.in_kernel.kernels"),
            # 不指定时 IPython 写 IPYTHONDIR 下所有 IPython 共用的历史库，每一格的输入永远留在那里；历史属于这一生。
            f"--HistoryManager.hist_file={self._history}",
            *(f"--IPKernelApp.exec_files={path}" for path in self._startup),
        ]
        # 描述让 systemctl --user 列出的 scope 认得出是哪个 kernel；scope 的名字由 systemd 起，每一生一个，不会撞上。
        argv = [*SCOPE, f"--description=loommux {self._name}", *make_ipkernel_cmd(extra_arguments=arguments)]
        return KernelSpec(argv=argv, display_name="loommux", language="python")


class KernelProcess:
    """一个 kernel 进程、连着它的客户端，以及它这一生的 cgroup、子壳与历史库。"""

    def __init__(self, *, name: str, cwd: str, startup: Sequence[str], url: str | None, sockets: Path) -> None:
        self._name = name
        self._cwd = cwd
        self._url = url
        self._sockets = sockets
        self._history = sockets / "history.sqlite"
        # ipc 的套接字以 ip 为前缀建在文件系统上（kernel-1 … kernel-5）。放进守护者的临时目录：不落进谁的当前目录，
        # 路径也短——Unix 套接字的路径不能超过 108 字节。
        self._manager = AsyncKernelManager(
            kernel_spec_manager=_OwnInterpreter(name, startup, self._history),
            transport="ipc",
            ip=str(sockets / "kernel"),
            connection_file=str(sockets / "kernel.json"),
        )
        self._client: AsyncKernelClient | None = None
        self._life: Path | None = None
        self._subshell: str | None = None
        self._versions: tuple[str, str] | None = None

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

    @property
    def life(self) -> Path | None:
        """这一生的 cgroup 目录；还没拉起，或这一生已经收掉时为 None。kernel 进程自己退出以后它还在，直到重启或停下。"""
        return self._life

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
        """进程此刻的工作目录，读 ``/proc``：不要 kernel 配合，前台正忙、kernel 卡住也读得到。进程已经不在时为 None。"""
        try:
            return os.readlink(f"/proc/{self.pid}/cwd")
        except OSError:
            return None

    async def start(self) -> None:
        await self._spawn()
        self._client = self._manager.client()
        # 不起心跳通道：客户端由 manager 建，jupyter_client 问死活问的是 manager 的进程，loommux 没有一处读心跳。心跳线程
        # 在 stop() 落在它第一次建 socket 途中时会把 _running 改回 True、空转重建 socket，撞满 1023 个以线程异常退出
        # （loommux#007，https://github.com/jupyter/jupyter_client/issues/1167）；拉起到一半就收正是这个时刻。
        self._client.start_channels(hb=False)
        await self._ready()

    async def _spawn(self) -> None:
        # 输出按块缓冲时，观察者的静默闹钟会把正常打印的进程看成沉默。
        environment = {**os.environ, "PYTHONUNBUFFERED": "1", NAME_VARIABLE: self._name}
        # 守护者可能就开在另一个守护者的 kernel 里：没有地址时也去掉继承来的那一个，这一生不连到祖辈那里去。
        environment.pop(URL_VARIABLE, None)
        if self._url is not None:
            environment[URL_VARIABLE] = self._url
        # 每一生一根日志管道（:doc:`/explanation/logs`）：写端经 pass_fds 交给 kernel（systemd-run --scope exec 成 kernel，fd 原样
        # 带过去），守护者只留读端。重启是新的一生、新的一根：旧的那根在旧进程收掉时读到结尾。
        reading, writing = os.pipe()
        environment[LOG_FD_VARIABLE] = str(writing)
        environment[LOG_LEVEL_VARIABLE] = logging.getLevelName(logging.getLogger().getEffectiveLevel())
        try:
            await self._manager.start_kernel(cwd=self._cwd, env=environment, pass_fds=(writing,))
        except BaseException:
            os.close(reading)
            raise
        finally:
            os.close(writing)
        # 线程，不是事件循环上的任务：事件循环卡住时照样读；读不动的管道满了，kernel 那一侧只会丢记录，不会卡住。
        threading.Thread(target=_relay, args=(reading, self._name), name=f"loommux log {self._name}", daemon=True).start()

    def execute(self, source: str) -> str:
        """交一格，交回它的父消息号。"""
        # stop_on_error=False：一格出错以后，kernel 不在随后的一小段时间里丢弃接着交来的格子。
        return self.client.execute(source, stop_on_error=False)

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

    async def restart(self) -> None:
        """杀掉旧进程，收掉旧的一生，用同一份连接信息起一个新的；客户端的通道重新连上，开机文件再执行一遍。

        不用 ``restart_kernel``：它在一次调用里杀旧起新，中间没有空档，启动参数又不变，新一生会打开旧一生的历史库
        接着写。这里是它的两半（``shutdown_kernel(restart=True)`` 留着连接信息，再 ``start_kernel``），中间收掉旧的一生。
        """
        await self._manager.shutdown_kernel(now=True, restart=True)
        self._end_life()
        await self._spawn()
        await self._ready()

    async def _ready(self) -> None:
        """等 kernel 就绪，记下这一生与它的子壳。没等到，而原因是 systemd-run 开不了 scope 时，换成它自己的话。

        systemd-run 的错误写在守护者的标准错误里，kernel 对象上只看得到"kernel 没回答就退出了"；用同样的参数再开一次
        scope 就能接住那句话。只在没等到时才这样做，正常拉起不多花什么。
        """
        try:
            await self.client.wait_for_ready(timeout=READY_SECONDS)
        except RuntimeError as error:
            result = await anyio.run_process([*SCOPE, "true"], check=False)
            if result.returncode != 0:
                raise RuntimeError(f"systemd-run 开不了 scope：{result.stderr.decode().strip()}") from error
            raise
        self._life = _own_scope(self.pid)
        self._subshell = await self._open_subshell()
        self._versions = await self._kernel_info()

    async def _open_subshell(self) -> str:
        """在 control 通道上申请一个子壳，交回它的编号。子壳属于这一生：进程重启或退出，它随之不在。

        control 通道上只有守护者自己就绪时问的这几个请求，一次一个（中断是信号，看板读 cgroup），读者也不读它，所以下一条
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

    async def stop(self) -> None:
        """停下进程，收掉这一生派生的全部进程，删掉它的连接文件、套接字与历史库。重复调用无事。"""
        if self._client is not None:
            self._client.stop_channels()
            self._client = None
        # 拉起到一半就收（开机文件超时、拉起被取消）时还没记下这一生：进程还在的话，等它进了自己的 scope，从它找出来一起收。
        if self._life is None and self._manager.has_kernel:
            self._life = await _settled_scope(self.pid)
        if self._manager.has_kernel:
            await self._manager.shutdown_kernel(now=True)
        self._end_life()

    def _end_life(self) -> None:
        """这一生结束：里面的进程全部收掉，它的历史库删掉。进程自己退出时不调它：那一生留到重启或回收。"""
        _reap(self._life)
        self._life = None
        self._subshell = None
        # 连同 SQLite 留在旁边的日志文件（-journal，或换成 WAL 时的 -wal 与 -shm）。
        for path in self._sockets.glob(f"{self._history.name}*"):
            path.unlink(missing_ok=True)

    async def exited(self) -> int | None:
        """等这个进程退出，交回退出码。"""
        descriptor = os.pidfd_open(self.pid)
        try:
            await anyio.wait_readable(descriptor)
        finally:
            os.close(descriptor)
        provisioner = self._manager.provisioner
        return None if provisioner is None else await provisioner.poll()


def _relay(reading: int, name: str) -> None:
    """读一生的日志管道直到结尾（这一生的进程都退出了）：每一行还原成记录，补上 kernel 名，交给守护者的日志。"""

    with open(reading, "rb") as pipe:
        for raw in pipe:
            record = logs.record_from_json(raw.decode(errors="replace").rstrip("\n"), f"kernel {name}")
            # kernel 名排在最前，与守护者这一侧的记录一样（logs.event 把 kernel、launch、door 排在前面）。
            if isinstance(fields := getattr(record, "fields", None), dict) and "kernel" not in fields:
                record.fields = {"kernel": name, **fields}
            if dropped := getattr(record, "dropped", 0):
                logs.event(_log, "log.dropped", kernel=name, count=dropped)
            # 照记录上的 logger 名交出去：级别在 kernel 那一侧已经筛过，这里只经过滤器与处理器。
            logging.getLogger(record.name).handle(record)


def _cgroup_of(pid: int) -> Path:
    """进程所在的 cgroup 目录（cgroup v2 只有一行 ``0::<路径>``）。"""

    return Path("/sys/fs/cgroup" + Path(f"/proc/{pid}/cgroup").read_text().split("::", 1)[1].strip())


def _own_scope(pid: int) -> Path:
    """kernel 这一生的 scope。在 kernel 就绪以后读：那时 systemd-run 已经把自己搬进 scope、exec 成了 kernel。

    刚 exec 起 systemd-run 的那一刻它还在守护者的 cgroup 里；那时读到的路径若被当成这一生，回收时的 cgroup.kill 收掉的
    就是守护者和它周围的一切。所以读到的必须是一个 scope，且不是守护者自己的 cgroup。

    :raises RuntimeError: kernel 不在它自己的 scope 里。
    """

    life = _cgroup_of(pid)
    if not life.name.endswith(".scope") or life == _cgroup_of(os.getpid()):
        raise RuntimeError(f"kernel 没有进它自己的 scope：它在 {life}")
    return life


async def _settled_scope(pid: int) -> Path | None:
    """拉起到一半的 kernel 的 scope：等 systemd-run 把它搬进去；它先退出了，或等到上界，就是 None。

    不能在 systemd-run 与 systemd 握手时杀它：被杀、还没被回收的 systemd-run 是僵尸，systemd 照样把它的进程号搬进新 scope，
    这个 cgroup 从没有过进程，“变空”永远不来，``--collect`` 落空，scope 一直挂着（:ref:`一生一个 cgroup`，loommux#004）。
    等它进了 scope 再写 ``cgroup.kill``，cgroup 是从有进程变空的，systemd 照常收走。
    """

    with anyio.move_on_after(SETTLE_SECONDS):
        # 等的是 /proc 上的外部状态（进程换了 cgroup），没有可以等的事件，只能隔一会儿看一眼。
        while True:
            # 看它退没退出而不收它（WNOWAIT）：这里收了，jupyter_client 之后就收不到这个进程。
            try:
                exited = os.waitid(os.P_PID, pid, os.WEXITED | os.WNOHANG | os.WNOWAIT)  # noqa: ASYNC222 - WNOHANG 不阻塞
            except ChildProcessError:
                return None
            if exited is not None:
                return None
            with contextlib.suppress(RuntimeError):
                return _own_scope(pid)
            await anyio.sleep(0.002)
    # 等到上界还没进 scope：这一生的 cgroup 找不到，停下时不写 cgroup.kill，它派生的进程可能漏收（kernel 名与拉起号在上下文里）。
    logs.event(_log, "kernel.scope_missing")
    return None


def _reap(life: Path | None) -> None:
    """收掉一生：里面的进程全部收到 SIGKILL。scope 空了已经被 systemd 收走（目录不在）时什么都不做。"""

    if life is not None:
        with contextlib.suppress(FileNotFoundError):
            (life / "cgroup.kill").write_text("1")
