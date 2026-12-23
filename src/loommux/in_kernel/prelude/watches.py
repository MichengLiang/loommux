"""kernel 里的监视登记处，作为 IPython 扩展加载（``--ext loommux.in_kernel.prelude.watches``）。

监视是一个有名字的 awaitable：格子登记它，它作为 kernel 事件循环上的任务运行，格子登记完就结束。加载后用户命名空间
里有登记处 ``watches``::

    watches.start("pipeline", pipeline.run())        # 活儿本身可以是监视
    watches.start("ready", pipeline.ready.wait())    # 一个条件也可以是监视
    watches.start("test", run_tests(), full_output=True)   # 醒来那一页整段交付它的输出
    watches.start("check", run_check(), background=True, done_within=97)   # 此刻不等，预计 97 秒后有结果（上次 88 秒，加一成）
    watches.start("web", dev_server(), service=True) # 不会自己结束的服务
    watches["ready"].cancel()

监视打印、展示与返回的内容以监视自己的父消息头发布；登记与结束各用一条旁路消息告知守护者（:mod:`loommux.in_kernel.sideband`）。

见 :ref:`交付：产出原样，交到读的人眼前那一次有上界`、:ref:`约定与安灯：活过了等待的监视`。
"""

from __future__ import annotations

import asyncio
import inspect
import logging
import math
import threading
import traceback
import uuid
from collections.abc import Awaitable, Iterator
from typing import TYPE_CHECKING, Any, Literal

import anyio
from IPython.display import display

from loommux.contract import delivery, logs, segments
from loommux.in_kernel import lifeline, sideband

if TYPE_CHECKING:
    from ipykernel.zmqshell import ZMQInteractiveShell
    from IPython.core.interactiveshell import ExecutionInfo, ExecutionResult

type WatchStatus = Literal["running", "ok", "error", "cancelled"]

_log = logging.getLogger(__name__)


class Watch:
    """一个已登记的监视。``status`` 与 ``result`` 在它结束时写入。"""

    def __init__(self, name: str, awaitable: Awaitable[Any], *, full_output: bool, service: bool, registry: Watches) -> None:
        self.name = name
        self.msg_id = f"watch-{uuid.uuid4().hex}"
        self.full_output = full_output
        self.service = service
        self.status: WatchStatus = "running"
        self.result: Any = None
        self._awaitable = awaitable
        self._registry = registry
        self._scope = anyio.CancelScope()
        # 有人请求过取消：协程在取消落地之前就返回了，也照被取消算（loommux#048）。
        self._cancel_requested = False
        # 监视跑在登记它的主壳格子所在的那个事件循环上；取消要送回这个循环。
        self._loop = asyncio.get_running_loop()

    def cancel(self) -> None:
        """取消这个监视；它以 ``cancelled`` 结束，等它的人随即醒来。格子与看一眼里都可以调用。

        取消要等事件循环转到它才落地；请求一发出，它就算处理过，不再亮 ⏰，也不以 ``📬`` 送它的结局。
        """
        if self.status == "running":
            self._cancel_requested = True
            # 取消要等事件循环转到它才落地，在一格里调用时那是这一格跑完以后；请求此刻就告诉守护者，
            # 那一页上它不再亮 ⏰（:ref:`约定与安灯：活过了等待的监视`）。
            sideband.send({"event": "cancelling", "name": self.name})
        try:
            here = asyncio.get_running_loop()
        except RuntimeError:
            here = None
        if here is self._loop:
            self._scope.cancel()
            return
        # 看一眼在子壳的线程里跑，那里有它自己的事件循环。从别的线程直接取消，回调排进了主循环的队列，主循环却阻塞在
        # selector 上没人叫醒，要等它因为别的事醒来（loommux#010）；call_soon_threadsafe 排进去并叫醒它。
        self._loop.call_soon_threadsafe(self._scope.cancel)

    def background(self, done_within: float) -> None:
        """此刻不等它，预计再过 ``done_within`` 秒有结果：在那之前它不亮 ⏰；过了还在跑，每一页都亮，直到再约、取消或它结束。

        ``done_within`` 是你对它还要多久的预估，照它上一次的耗时写（:ref:`预估写成对工作的断言`）。普通的监视约过以后不再拖住
        任何格子。``0`` 是“现在就该拍板”。格子与看一眼里都可以调用。

        :raises ValueError: 它是服务（服务不需要约）、已经结束，或 ``done_within`` 不是零或正的有限秒数。
        """
        seconds = _seconds(done_within)
        if self.service:
            raise ValueError(f"监视 {self.name!r} 是服务：服务不会成为待处理，不需要约")
        if self.status != "running":
            raise ValueError(f"监视 {self.name!r} 已经结束（{self.status}），不需要再约")
        # 发在调用者的父消息头下：读者凭它认出是哪一格改的约，那一格的那一页上不亮；从看一眼里发的对不上格子。
        # 旁路消息与守护者那里仍叫约定（remind）：那是安灯自己的词，对外的写法是 background（:ref:`约定与安灯：活过了等待的监视`）。
        sideband.send({"event": "remind", "name": self.name, "seconds": seconds})

    async def output(self) -> str:
        """这个监视看得见的全部输出（打印的、展示的与不为 None 的返回值），一个字符串；与 ``Out[n]`` 同一条规则：图处是它的占位符。

        醒来那一页说它的输出已省略时，就这样读；读出来的照样按交付的规矩交到眼前，要整段就在读它的那一眼第一行写
        ``%%loommux --full-output``::

            %%loommux --full-output
            print(await watches["test"].output())

        还在跑的也读得到，是它此刻攒下的。它连回守护者去取，所以要 ``await``；主壳、监视与看一眼里都能读。

        :raises LookupError: 它结束以后过了一格、已经退场；或者这个名字下已经是后来登记的监视，它的输出取代了这一个的。
        :raises RuntimeError: 守护者没有交出地址，连不回去。
        """
        return await self._registry._output_of(self)

    def __repr__(self) -> str:
        return f"<Watch {self.name!r} {self.status}>"


def _appointment(background: object, done_within: float | None, service: bool, unknown: dict[str, object]) -> float | None:
    """登记时说的“此刻不等”与预估，换成约好的秒数；此刻就等的为 None（:ref:`预估写成对工作的断言`）。

    ``background`` 是决定，``done_within`` 是预估，两样分开写：一个秒数说不清是哪一样。"""

    if unknown:
        raise TypeError(f"start() 不认这些参数：{'、'.join(unknown)}")
    if not isinstance(background, bool):
        raise TypeError(
            f"background 是“此刻不等”这个决定，写 True；预计多久有结果写在 done_within 上，如 background=True, done_within={background!r}"
        )
    if background and service:
        raise ValueError("background 与 service 只给一个：服务不会自己结束，不约时间")
    if service and done_within is not None:
        raise ValueError("服务不写 done_within：它不会自己结束，没有做完的时候，不约时间")
    if not background:
        if done_within is not None:
            raise ValueError("只写了 done_within：此刻就等的监视由登记它的那一格等，预估写在那一格上；此刻不等写 background=True")
        return None
    if done_within is None:
        raise ValueError("background=True 要写 done_within：预计多少秒以后有结果，到那时还在跑才亮 ⏰；照上一次的耗时写")
    return _seconds(done_within)


def _seconds(value: object, what: str = "约的秒数") -> float:
    """一个秒数，约的或已经跑了的：零或正的有限实数。"""

    if isinstance(value, bool) or not isinstance(value, int | float):
        raise ValueError(f"{what}要一个零或正的有限实数，收到 {value!r}")
    if not (math.isfinite(value) and value >= 0):
        raise ValueError(f"{what}要一个零或正的有限实数，收到 {value!r}")
    return float(value)


class Watches:
    """kernel 里的监视：登记在后台跑的活，格子登记完就结束，主壳空出来接着用。

    ::

        watches.start("train", train());            # 登记并启动，立即返回；末尾的分号让这一格不显示交回的 Watch
        watches.start("eval", evaluate(), full_output=True);   # 等它的人醒来时，那一页整段交付它的输出
        watches.start("sync", sync_loop(), background=True, done_within=97);   # 此刻不等：预计 97 秒后有结果（上次 88 秒，加一成）
        watches.start("feed", listen(), service=True);    # 服务：不会自己结束
        watches                                     # 各监视的名字与状态
        test = watches.start("test", run_tests());  # 留着交回的 Watch：结束过了一格，它从 watches 里退场，句柄照旧在
        test.status, test.result
        print(await watches["test"].output())       # 它看得见的全部输出；醒来那一页省略了它时这样读
        watches["train"].background(290)           # 再约：预计还要 290 秒
        watches["test"].cancel()                    # 取消；前台忙着时在看一眼里写

    等它：登记它的那一格就在等它，跑完就回来，闹钟先响就带着最后几行回来；之后 ``wait`` 点名 ``test`` 接着等，它结束就醒，
    已经结束的立即醒，中间照常交别的格子。它打印的、展示的与不为 None 的返回值进它自己的输出，与格子的分开，等它的那一页上
    它单独一段；返回值也在交回的 Watch 上（``test.result``）。

    活过了等待的监视有人提醒。普通的监视，登记它的那一格回来时它还在跑，从下一页起它是待处理：每一页末尾的信封里亮着
    ``⏰``，带着它的最后几行，直到你 ``wait`` 等它、``background`` 再约，或取消它。登记时写 ``background=True`` 是说此刻不等，
    和它一起写的 ``done_within`` 是预计多久有结果：登记它的那一格不等它，过了预计的时间还在跑才亮。``service=True`` 是不会自己
    结束的服务：不亮 ⏰，每 20 格提一句它还开着。
    没人等到的结局，在它结束以后的那一页上以 ``📬`` 送一次；被取消的不送。

    结束的监视归它结束时正在跑的那一格，没有格子在跑时结束的归下一格；那一格过去、再交进来一格时，它从 ``watches`` 退场，
    名字空出来。还没送到的结局守护者那里多留着，信送到下一页上。要结局，留着 ``start`` 交回的 Watch；要它结束时说一声，
    在它的代码里 ``loommux.notify``。

    监视是 kernel 事件循环上的任务，与前台的格子共用这个事件循环。长时间的同步工作（``time.sleep``、一个跑很久的同步函数），
    不论在前台的格子里还是在监视里，都会占住事件循环，所有监视随之停住，取消也要等它让出来。

    监视放的是 Python 里的活：一个协程、一个“等它就绪”的条件、另一台 kernel 的一格。外部命令（测试、构建、训练、开发服务器）
    交给 shellwork（教程在 ``projects/shellwork/IPYTHON.md``）：``shellwork.run("uv run pytest -q", background=True, done_within=97)`` 起一个作业（上次 88 秒，加一成），它自己登记成
    以作业号为名的监视（``%3``），约好的时刻、⏰ 与 📬 照样有。这个监视只跟着作业：取消它只是不跟了，作业照常跑；停作业是
    ``shellwork.jobs["%3"].cancel()``，整组一起收。

    协程里起的作业归这个协程收：``await job`` 只是在等它，监视被取消时作业不跟着停::

        async def 流水线():
            job = shellwork.run(["uv", "run", "pytest", "-q"], done_within=0)
            try:
                await job
            finally:
                if not job.done:
                    job.cancel()

    收场就写在 ``finally`` 里：取消它、重启、回收与守护者退出时都跑得到。里面还要 ``await`` 的放进 ``anyio.CancelScope(shield=True)``，
    重启与回收至多等 3 秒。
    """

    def __init__(self, shell: ZMQInteractiveShell) -> None:
        self._shell = shell
        self._by_name: dict[str, Watch] = {}
        self._send, self._receive = anyio.create_memory_object_stream[Watch](math.inf)
        self._root: asyncio.Task[None] | None = None
        # 退场照格子，与守护者同一条格子的规矩（:ref:`kernel 对象只放此刻`）：格子里结束的，下一格开始时退场；两格之间结束的，再下一格。
        # 守护者还多留结局没送到的，这里不知道送没送到，不跟。
        # “格子在跑”这里看主壳的 pre_run_cell 到 post_run_cell。守护者看的是这一格的回复与 idle 都到了才算结束，比这里晚一点：
        # 恰好落在两者之间结束的，这里多留一格，守护者那里已经退场，读它的输出时 _output_of 照实说。
        self._running = False
        self._leaving: list[Watch] = []
        self._staying: list[Watch] = []

    def start(
        self,
        name: str,
        awaitable: Awaitable[Any],
        *,
        full_output: bool = False,
        background: bool = False,
        done_within: float | None = None,
        service: bool = False,
        elapsed: float = 0,
        **unknown: object,
    ) -> Watch:
        """登记并启动一个监视，立即返回。在主壳的格子里调用。

        名字在监视运行期间唯一；结束以后同名可以再登记，新的取代旧的。

        ``full_output`` 是这个监视的约定：等它的人醒来时，那一页整段交付它的输出，不受 8,192 token 的上限。一个监视可能
        有几个人在等，怎样交付跟着产出它的这一方。

        ``background=True`` 说此刻不等，是一个决定；和它一起写的 ``done_within`` 是预计多少秒以后有结果，照上一次的耗时写：
        登记它的那一格不等它，过了那时还在跑就每一页亮 ⏰。``service`` 说它是不会自己结束的服务：登记它的那一格不等它，它不亮 ⏰。
        都不写，就是此刻等它：登记它的那一格等它，预估写在那一格上；那一格回来时它还在跑，从下一页起亮 ⏰。

        ``elapsed`` 只在跟着一件早就在跑的事时写：登记以前它已经跑了几秒，页上的耗时就从它开始的那一刻算。约好的时刻仍从登记这一刻算。

        :raises RuntimeError: 不在主壳的线程上调用，例如在看一眼里。
        :raises ValueError: 这个名字下的监视还在运行；``background`` 与 ``service`` 同时给了；``background=True`` 没写 ``done_within``，
            或只写了 ``done_within`` 没写 ``background``；``done_within`` 或 ``elapsed`` 不是零或正的有限秒数。
        :raises TypeError: ``background`` 写成了秒数，消息说出该怎样写；或写了不认的参数。
        """
        # 看一眼在子壳的线程里跑，那里有自己的事件循环。第一次登记若落在那里，根任务就挂到子壳的循环上，此后主壳登记的
        # 监视都没有地方跑（loommux#020）；所以在做任何事之前拒绝。
        if threading.current_thread() is not threading.main_thread():
            if inspect.iscoroutine(awaitable):
                awaitable.close()  # 不会再有人等它；不关掉，解释器会报"协程从未被等待"
            raise RuntimeError("监视只能在主壳的格子里登记：看一眼在子壳的线程里跑，在这里登记的监视没有地方跑")
        try:
            remind = _appointment(background, done_within, service, unknown)
            already = _seconds(elapsed, "已经跑了的秒数（elapsed）")
        except (ValueError, TypeError):
            if inspect.iscoroutine(awaitable):
                awaitable.close()
            raise
        current = self._by_name.get(name)
        if current is not None and current.status == "running":
            if inspect.iscoroutine(awaitable):
                awaitable.close()  # 不会再有人等它；不关掉，解释器会报"协程从未被等待"
            raise ValueError(f"监视 {name!r} 还在运行：先取消它，或者换一个名字")
        watch = Watch(name, awaitable, full_output=full_output, service=service, registry=self)
        self._by_name[name] = watch
        # 发在登记它的那一格的父消息头下：读者凭它认出是哪一格登记的（cell 只等这一格登记的，不认名字下旧的那一个）。
        sideband.send(
            {
                "event": "registered",
                "name": name,
                "msg_id": watch.msg_id,
                "full_output": full_output,
                "remind": remind,
                "service": service,
                "elapsed": already,
            }
        )
        if self._root is None:
            # anyio 的任务组只能在任务里进入，而 ipykernel 的事件循环早已在运行，
            # 所以根任务直接挂到这个循环上；它以内的一切都是 anyio。
            self._root = asyncio.get_running_loop().create_task(self._serve(), name="loommux watches")
            self._root.add_done_callback(_root_ended)
        self._send.send_nowait(watch)
        return watch

    async def wind_down(self) -> None:
        """这一生要结束了：取消还在跑的监视，等它们的 ``finally`` 跑完（:ref:`收掉以前先道别`）。没有登记过时当场返回。

        在别的线程的事件循环上等（ipykernel 的控制线程）；监视在主壳的循环上，取消与等它们都送到那里做。吞掉取消的等不完，期限由守护者管。
        """

        root = self._root
        if root is None or root.done():
            return

        async def ended() -> None:
            root.cancel()
            await asyncio.wait([root])

        await asyncio.wrap_future(asyncio.run_coroutine_threadsafe(ended(), root.get_loop()))

    async def _serve(self) -> None:
        async with anyio.create_task_group() as tasks, self._receive:
            async for watch in self._receive:
                tasks.start_soon(self._run, watch, name=f"watch {watch.name}")

    async def _run(self, watch: Watch) -> None:
        parent = self._shell.kernel.session.msg("loommux_watch", {})
        parent["header"]["msg_id"] = watch.msg_id
        # 只改本任务上下文里的父消息头：set_parent 还会改全局回落值，
        # 没有自己父消息头的线程的输出会被一起带到监视名下。
        tokens = self._shell.set_thread_parent(parent)
        error: str | None = None
        # 被取消时 await 不会回来，结局停在初值。
        outcome: Literal["ok", "error", "cancelled"] = "cancelled"
        try:
            with watch._scope:
                try:
                    result = await watch._awaitable
                    # constraint: 取消请求在协程返回之前发出，就以 cancelled 结束、不显示它交回的值：它等的事恰好已经完成时，取消推迟到下一次回调，协程先走完、不再经过 await（loommux#048）。 @d49ad4d0
                    if not watch._cancel_requested:
                        watch.result = result
                        outcome = "ok"
                        if result is not None:
                            display(result)
                # SystemExit 与 KeyboardInterrupt 也在这里接住（loommux#018）：任务里抛出的这两种，asyncio 会重新抛出事件循环，
                # ipykernel 的循环随之停下、整台 kernel 退出；格子里 IPython 也是接住它们、只说一行。取消照旧往外传。
                except (Exception, SystemExit, KeyboardInterrupt) as exception:  # noqa: BLE001 - 回溯进监视的输出、结局交给守护者：读监视的人看得见
                    outcome = "error"
                    error = f"{type(exception).__name__}: {exception}"
                    # 回溯从被登记的那段代码起：第一帧是这里的 await，它对读回溯的人不说任何事。
                    frames = exception.__traceback__
                    start = frames.tb_next if frames is not None and frames.tb_next is not None else frames
                    traceback.print_exception(type(exception), exception, start)
            watch.status = outcome
            (self._leaving if self._running else self._staying).append(watch)
            sideband.send({"event": "done", "name": watch.name, "status": outcome, "error": error})
        finally:
            self._shell.reset_thread_parent(tokens)

    def _cell_starts(self, info: ExecutionInfo) -> None:
        # 看一眼在子壳的线程里也触发 pre_run_cell，不进历史；开机文件的 exec_lines 也不进历史。守护者都不把它们算一格。
        if threading.current_thread() is not threading.main_thread() or not info.store_history:
            return
        for watch in self._leaving:
            if self._by_name.get(watch.name) is watch:
                del self._by_name[watch.name]
        self._leaving, self._staying = self._staying, []
        self._running = True

    def _cell_ends(self, result: ExecutionResult | None) -> None:
        if threading.current_thread() is not threading.main_thread():
            return
        # 中断落在 IPython 的 _run_cell 还没交回结果的时候（例如输入转换里），run_cell 的 finally 照样触发这个事件，交来的是 None
        # （loommux#028）：这一格到此为止。
        if result is None or (result.info is not None and result.info.store_history):
            self._running = False

    def __getitem__(self, name: str) -> Watch:
        try:
            return self._by_name[name]
        except KeyError:
            raise KeyError(f"没有叫 {name!r} 的监视：还没有登记，或结束以后过了一格已经退场；结局在 start 交回的 Watch 上") from None

    async def _output_of(self, watch: Watch) -> str:
        # 监视不进这一生的历史，输出在守护者那一侧这个 kernel 对象的槽里（:ref:`监视：格子只启动，活儿在事件循环上跑::推出的形状`）。
        # 那里每个名字一个槽，同名的新登记取代旧的；这里的登记处按同一个顺序取代（start 先换登记处里的，再同步发出登记的
        # 旁路消息），所以名字下还是它，槽里就是它的输出。
        if watch.name not in self._by_name:
            raise LookupError(f"监视 {watch.name!r} 结束以后过了一格，已经退场，守护者那里不再留着它的输出")
        if self._by_name.get(watch.name) is not watch:
            raise LookupError(f"监视 {watch.name!r} 的名字下已经是后来登记的那一个，守护者那里只留着它的输出")
        kernels = self._shell.user_ns["Kernels"]
        state = (await (await kernels.get(kernels.id)).snapshot()).to_dict()
        if (slot := state["watches"].get(watch.name)) is None:
            raise LookupError(f"监视 {watch.name!r} 结束以后过了一格，已经退场，守护者那里不再留着它的输出")
        return delivery.visible(segments.terminal(slot["output"]))

    def __iter__(self) -> Iterator[Watch]:
        return iter(self._by_name.values())

    def __repr__(self) -> str:
        return "Watches(" + ", ".join(f"{watch.name}={watch.status}" for watch in self) + ")"


def _root_ended(root: asyncio.Task[None]) -> None:
    # 根任务只在进程收尾时被取消；别的结束都意味着之后登记的监视没有人跑，没有调用方等它，写进日志。
    if not root.cancelled():
        logs.event(_log, "crash", where=f"任务 {root.get_name()}", error=root.exception())


def load_ipython_extension(shell: ZMQInteractiveShell) -> None:
    watches = Watches(shell)
    shell.events.register("pre_run_cell", watches._cell_starts)
    shell.events.register("post_run_cell", watches._cell_ends)
    # 登记的是这个对象自己的方法，不经命名空间：``watches`` 这个名字使用者可能另用了，登记过的监视照旧要收场。
    lifeline.before_leaving(watches.wind_down)
    shell.push({"watches": watches})
