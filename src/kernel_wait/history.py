"""kernel 里：把每一格的完整输出写进这一生的历史库，作为 IPython 扩展加载（``--ext kernel_wait.history``）。

历史库是 IPython 自己的那一个（守护者用 ``--HistoryManager.hist_file`` 把它指到这个 kernel 的目录里）：输入由 IPython
写进 ``history`` 表，这里把输出写进 ``output_history`` 表。``db_log_output`` 保持 False，IPython 不碰这张表，它只有这里
一个写的人。为什么是这个样子，见 ``docs/design.rst`` 的“这一生的历史”。
"""

from __future__ import annotations

import queue
import sqlite3
import threading
from dataclasses import dataclass
from typing import Any

from kernel_wait.events import CellFinished, CellOutput
from kernel_wait.reader import Message, Translator

type Key = tuple[int, int]
"""历史库里一格的钥匙：（会话, 格子号）。"""


@dataclass(frozen=True)
class _Line:
    """一格开始执行：它的父消息号对上这把钥匙。"""

    msg_id: str
    key: Key


def load_ipython_extension(shell: Any) -> None:
    kernel = shell.kernel
    history = shell.history_manager
    inbox: queue.SimpleQueue[_Line | Message] = queue.SimpleQueue()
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


def _record(inbox: queue.SimpleQueue[_Line | Message], path: str) -> None:
    """记录线程：照读者的规则把消息归到格子，一格结束时写下它；结束以后迟到的，等队列空下来再拼上。

    正在跑的格子不写：它的输出在 kernel 对象的“最近一格”上；进程死在这一格时也还在那里，直到重启连同历史一起删掉。
    所以不定期写，也不 fsync（``synchronous=OFF``）：这个库只需要挺过 kernel 进程的死亡，写下去的数据在操作系统的
    页缓存里，进程死了它还在。
    """

    translator = Translator()
    keys: dict[str, Key] = {}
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
            translator.expect(item.msg_id, ticket)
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
