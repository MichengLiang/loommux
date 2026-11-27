"""kernel 里：把每一格的完整输出写进这一生的历史库，``Outputs`` 读它；作为 IPython 扩展加载（``--ext kernel_wait.history``）。

历史库是 IPython 自己的那一个（守护者用 ``--HistoryManager.hist_file`` 把它指到这个 kernel 的目录里）：输入由 IPython
写进 ``history`` 表，这里把输出写进 ``output_history`` 表。``db_log_output`` 保持 False，IPython 不碰这张表，它只有这里
一个写的人。为什么是这个样子，见 ``docs/design.rst`` 的“这一生的历史”。

``Outputs`` 在 kernel 里读这一生每一格的输出（``docs/design.rst`` 的“在 kernel 里读这一生的输出”）。它读的是记录器手上
的东西：写下的在库里，正在跑与迟到还没拼上的在记录线程的手里，所以它与记录器住在一处，读也经记录线程的收件箱。
"""

from __future__ import annotations

import queue
import sqlite3
import threading
from dataclasses import dataclass, field
from typing import Any

from kernel_wait import delivery
from kernel_wait.events import CellFinished, CellOutput
from kernel_wait.reader import Message, Translator

type Key = tuple[int, int]
"""历史库里一格的钥匙：（会话, 格子号）。"""

# 记录线程处理一次读请求通常只要几毫秒；等这么久还没回音，是记录线程出了事，不是它慢。
READ_SECONDS = 5.0


@dataclass(frozen=True)
class _Line:
    """一格开始执行：它的父消息号对上这把钥匙。"""

    msg_id: str
    key: Key


@dataclass(eq=False)
class _Read:
    """一次读请求，也是收件箱里的路标：记录线程处理到它时，排在它前面的消息都已翻译，该写的都已写下。

    ``key`` 为 None 时要的是这一生有哪几格可读。记录线程填好 ``answer`` 或 ``error`` 再置位 ``done``。
    """

    key: Key | None
    done: threading.Event = field(default_factory=threading.Event)
    answer: Any = None
    error: BaseException | None = None


class Outputs:
    """这一生每一格的输出：``Outputs[3]`` 是 ``In[3]`` 那一格看得见的全部输出，``Outputs.raw(3)`` 是原样。

    看得见的字照醒来那一页的规则剥（:func:`kernel_wait.delivery.visible`）。这一格已经结束：它在历史库里的输出，加上
    结束以后迟到、还没拼上的；正在跑：记录器此刻攒下的。主壳与子壳（看一眼）里都能读。只读这一生：一眼与监视不进
    历史，不在这里，它们的原文在 kernel 对象上。
    """

    def __init__(self, inbox: queue.SimpleQueue[_Line | _Read | Message], history: Any) -> None:
        self._inbox = inbox
        self._history = history

    def __getitem__(self, number: int) -> str:
        return delivery.visible(self.raw(number))

    def raw(self, number: int) -> str:
        """``In[number]`` 那一格的原样输出，带着程序写的转义码。

        :raises KeyError: 这一生没有这一格进过历史（一眼、还没开始执行、属于上一生）。
        :raises TimeoutError: 记录线程 5 秒没有回音。
        """
        # bool 是 int 的子类；Outputs[True] 多半是写错了，不当成第 1 格。
        if isinstance(number, bool) or not isinstance(number, int):
            raise TypeError(f"格子号是一个 int，收到 {type(number).__name__}")
        return self._ask((self._history.session_number, number))

    def numbers(self) -> list[int]:
        """这一生进了历史、此刻读得到的格子号，从小到大。"""
        return self._ask(None)

    def _ask(self, key: Key | None) -> Any:
        # 不直接读库：上一格的收尾消息可能还排在记录线程的收件箱里，它还没写下。收件箱是先进先出的，读请求排在这一下
        # 之前发出的一切后面，记录线程处理到它时，它们都已处理完（docs/design.rst 的“在 kernel 里读这一生的输出”）。
        request = _Read(key)
        self._inbox.put(request)
        if not request.done.wait(READ_SECONDS):
            raise TimeoutError(f"记录线程 {READ_SECONDS:g} 秒没有回音")
        if request.error is not None:
            raise request.error
        return request.answer

    def __repr__(self) -> str:
        numbers = self.numbers()
        have = "还没有格子" if not numbers else f"有 {len(numbers)} 格：In[{numbers[0]}] 到 In[{numbers[-1]}]"
        return (
            f"Outputs：这一生每一格的输出，{have}。\n"
            "Outputs[n] 是 In[n] 看得见的全部输出，Outputs.raw(n) 是原样（带转义码）；切片、搜索用 Python。"
        )


def load_ipython_extension(shell: Any) -> None:
    kernel = shell.kernel
    history = shell.history_manager
    inbox: queue.SimpleQueue[_Line | _Read | Message] = queue.SimpleQueue()
    original = kernel.session.send

    # 在 send 上接，不用 IPython 自己在内存里收的输出（history_manager.outputs）：它在 ipykernel 里收不到异步格子的
    # 标准输出、把 display 记到下一格、收不到迟到的输出，与子壳交错时还会泄漏。前端实际收到的就是经这里发出的那些
    # 消息：kernel、展示、displayhook、标准输出与标准错误共用这一个 session，主线程、IOPub 线程、子壳线程都经过它。
    # 这里在发送者的线程上，只放进队列，翻译与写库在记录线程里做。
    def send(stream: Any, msg_or_type: Any, *args: Any, **kwargs: Any) -> Message:
        message = original(stream, msg_or_type, *args, **kwargs)
        if message["msg_type"] == "execute_input":
            # execute_input 在执行这次请求的线程上发出，此刻的 get_parent() 就是这次请求；一眼带的格子号与下一格相同，
            # 凭它的 store_history=False 不记。
            request = kernel.get_parent().get("content", {})
            if request.get("store_history", True) and not request.get("silent", False):
                key = (history.session_number, message["content"]["execution_count"])
                inbox.put(_Line(message["parent_header"]["msg_id"], key))
        inbox.put(message)
        return message

    kernel.session.send = send
    threading.Thread(target=_record, args=(inbox, str(history.hist_file)), name="kernel-wait history", daemon=True).start()
    # %who 不列它：它属于 kernel，不是使用者的东西。
    shell.push({"Outputs": Outputs(inbox, history)}, interactive=False)


def _record(inbox: queue.SimpleQueue[_Line | _Read | Message], path: str) -> None:
    """记录线程：照读者的规则把消息归到格子，一格结束时写下它；结束以后迟到的，等队列空下来再拼上。

    正在跑的格子不写：它的输出在 kernel 对象的“最近一格”上；进程死在这一格时也还在那里，直到重启连同历史一起删掉。
    所以不定期写，也不 fsync（``synchronous=OFF``）：这个库只需要挺过 kernel 进程的死亡，写下去的数据在操作系统的
    页缓存里，进程死了它还在。
    """

    translator = Translator()
    keys: dict[str, Key] = {}
    seen: set[Key] = set()
    pending: dict[Key, list[str]] = {}
    finished: set[Key] = set()
    late: set[Key] = set()
    connection = sqlite3.connect(path, timeout=30)
    connection.execute("PRAGMA synchronous=OFF")
    while True:
        try:
            item = inbox.get_nowait() if late else inbox.get()
        except queue.Empty:
            _write(connection, pending, late)
            late.clear()
            continue
        if isinstance(item, _Line):
            ticket = f"{item.key[0]}/{item.key[1]}"
            keys[ticket] = item.key
            seen.add(item.key)
            translator.expect(item.msg_id, ticket)
            continue
        if isinstance(item, _Read):
            _answer(item, connection, seen, pending)
            continue
        for event in translator.iopub(item) + translator.shell(item):
            match event:
                case CellOutput(ticket, text):
                    key = keys[ticket]
                    pending.setdefault(key, []).append(text)
                    if key in finished:
                        late.add(key)
                case CellFinished(ticket):
                    key = keys[ticket]
                    finished.add(key)
                    _write(connection, pending, {key})
                case _:
                    pass


def _answer(request: _Read, connection: sqlite3.Connection, seen: set[Key], pending: dict[Key, list[str]]) -> None:
    """回一次读请求：库里写下的，接上手里还没写下的（正在跑的那一格全在手里，迟到的也在）。"""

    try:
        if request.key is None:
            # 一生一个库，会话只有一个：seen 里的都是这一生的。
            request.answer = sorted(line for _, line in seen)
        else:
            row = connection.execute("SELECT output FROM output_history WHERE session = ? AND line = ?", request.key).fetchone()
            if row is None and request.key not in seen:
                raise KeyError(f"这一生没有 In[{request.key[1]}] 进过历史：一眼不进历史，也可能还没开始执行")
            request.answer = ("" if row is None else row[0]) + "".join(pending.get(request.key, []))
    except Exception as error:  # 交回读的那一方；记录线程自己接着干活
        request.error = error
    finally:
        request.done.set()


def _write(connection: sqlite3.Connection, pending: dict[Key, list[str]], keys: set[Key]) -> None:
    """把这几格攒下的输出拼到它们那一行的末尾（没有那一行就新写一行），交出去的从 ``pending`` 里拿掉。

    一格结束时即使什么都没打印也写下一行空输出：库里没有这一行，说的是它还没写进历史（正在跑，或进程死在这一格）。
    """

    rows = [(*key, "".join(pending.pop(key, []))) for key in keys]
    with connection:
        connection.executemany(
            "INSERT INTO output_history VALUES (?, ?, ?) "
            "ON CONFLICT (session, line) DO UPDATE SET output = output || excluded.output",
            rows,
        )
