"""kernel 里：每个执行请求都有回执，作为 IPython 扩展加载（``--ext loommux.in_kernel.reply``）。

ipykernel 的 ``dispatch_shell`` 对处理函数冲出的 ``KeyboardInterrupt`` 与异常只记一行日志、照发 idle，回执不发；读者等不到它，
这一格永远在跑（loommux#026）。冲得出来的有两段不在 IPython 手里：正文之前替 IPython 做的输入转换，正文之后组装、发出回执。
回执发没发，只有发它的一方知道，所以补在这里：包住执行请求的处理函数，回执还没发时补一份 ``status`` 为 ``error`` 的回执。
见 :ref:`回执一定发出`。

上游 https://github.com/ipython/ipykernel/issues/845 让冲出处理函数的中断也有回执以后，中断那一支可以删；异常那一支看上游怎样修。
"""

from __future__ import annotations

import logging
import signal
import threading
from typing import TYPE_CHECKING, Any

from loommux.contract import logs
from loommux.in_kernel.interrupt import MESSAGE as BEFORE

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from ipykernel.zmqshell import ZMQInteractiveShell

_log = logging.getLogger(__name__)

AFTER = "中断落在正文执行之后、回执发出之前：正文已经执行到头，成败看上面的输出"

type Message = dict[str, Any]


class _Sent:
    """经 ``session.send`` 发出过什么：哪些请求宣布了 ``execute_input``，哪些已经有了回执。

    主线程与子壳的线程都经这一个 session 发消息；集合只在发出与请求结束时增删，单个操作在 GIL 下是原子的。
    """

    def __init__(self) -> None:
        self.announced: set[str] = set()
        self.replied: set[str] = set()

    def keep(self, message: Message) -> None:
        match message.get("msg_type"):
            case "execute_input":
                self.announced.add(message["parent_header"]["msg_id"])
            case "execute_reply":
                self.replied.add(message["parent_header"]["msg_id"])

    def forget(self, msg_id: str) -> None:
        self.announced.discard(msg_id)
        self.replied.discard(msg_id)


def _watching[**P](send: Callable[P, Message | None], sent: _Sent) -> Callable[P, Message | None]:
    def sending(*args: P.args, **kwargs: P.kwargs) -> Message | None:
        message = send(*args, **kwargs)
        if message is not None:
            sent.keep(message)
        return message

    return sending


class _Closing:
    """处理函数没发回执就结束了：补齐这一格。"""

    def __init__(
        self,
        shell: ZMQInteractiveShell,
        send: Callable[..., Message | None],
        metadata: Callable[[Message], dict[str, Any]],
        sent: _Sent,
    ) -> None:
        self._shell = shell
        self._send = send
        self._metadata = metadata
        self._sent = sent

    def close(self, stream: object, ident: object, parent: Message, count: int, error: BaseException) -> None:
        if threading.current_thread() is threading.main_thread():
            # 补的这一段不再被打断：第二个中断会再次冲出处理函数，又没有回执。处理函数返回以后 ipykernel 照常换回。
            signal.signal(signal.SIGINT, signal.SIG_IGN)
        ran = self._shell.execution_count != count
        if not ran:
            self._take_number(parent, count)
        if isinstance(error, KeyboardInterrupt):
            error = KeyboardInterrupt(AFTER if ran else BEFORE).with_traceback(error.__traceback__)
        logs.event(_log, "cell.reply_supplied", number=count, landed="after" if ran else "before", error=error)
        traceback = [f"{type(error).__name__}: {error}"]
        try:
            # 回溯走 IPython 自己的路：iopub 上的 error，与正文里出错时一样，读者与记录器都认得。
            self._shell.showtraceback((type(error), error, error.__traceback__))
            traceback = self._shell._last_traceback or traceback  # pyright: ignore[reportPrivateUsage, reportAttributeAccessIssue] -- ZMQInteractiveShell 记下的那一份
        except Exception as failed:  # noqa: BLE001 - 回溯尽力而为，挡不住回执
            logs.event(_log, "crash", where="补回执时打回溯", error=failed)
        finally:
            reply = {
                "status": "error",
                "ename": type(error).__name__,
                "evalue": str(error),
                "traceback": traceback,
                "execution_count": self._shell.execution_count - 1,
                "user_expressions": {},
                "payload": [],
            }
            # metadata 不用 finish_metadata：它可能正是冲出来的那一处。
            self._send(stream, "execute_reply", reply, parent, metadata=self._metadata(parent), ident=ident)

    def _take_number(self, parent: Message, count: int) -> None:
        # 中断落在 IPython 推进格子号之前：读者已经照 execute_input 记下了 In[count]，IPython 却没占这个号，下一格会拿到
        # 同一个号，两格的输出在历史里混在一起。照 IPython 的样子占上：原文存进历史，计数推进。
        content = parent["content"]
        code = content.get("code", "")
        silent = content.get("silent", False)
        if silent or not content.get("store_history", not silent) or not code.strip():
            return
        if parent["header"]["msg_id"] not in self._sent.announced:
            return
        # 被打断的多半正是输入转换：不再转一遍（中断这时已经忽略，转换卡住就再也打不断），照 IPython 在预处理出错时的
        # 样子存原文。
        if (history := self._shell.history_manager) is not None:
            history.store_inputs(count, code, code)
        self._shell.execution_count += 1


def load_ipython_extension(shell: ZMQInteractiveShell) -> None:
    kernel = shell.kernel
    sent = _Sent()
    kernel.session.send = _watching(kernel.session.send, sent)
    closing = _Closing(shell, kernel.session.send, kernel.init_metadata, sent)
    handle: Callable[[object, object, Message], Awaitable[None]] = kernel.shell_handlers["execute_request"]

    async def execute_request(stream: object, ident: object, parent: Message) -> None:
        msg_id = parent["header"]["msg_id"]
        count = shell.execution_count
        try:
            await handle(stream, ident, parent)
        except (KeyboardInterrupt, Exception) as error:
            if msg_id in sent.replied:
                # 回执已经发出：一个请求只有一份回执，交还 dispatch_shell，照它的样子记一行。
                raise
            # 补了回执、记了日志，正常返回：dispatch_shell 照常发 idle。
            closing.close(stream, ident, parent, count, error)
        finally:
            sent.forget(msg_id)

    kernel.shell_handlers["execute_request"] = execute_request
