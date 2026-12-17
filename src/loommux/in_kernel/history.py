"""kernel 里：把每一格的完整输出写进这一生的历史库，``Out`` 读它。

作为 IPython 扩展加载（``--ext loommux.in_kernel.history``）。

历史库是 IPython 自己的那一个（守护者用 ``--HistoryManager.hist_file`` 把它指到这个 kernel 的目录里）：输入由 IPython
写进 ``history`` 表，这里把输出写进 ``output_history`` 表。``db_log_output`` 保持 False，IPython 不碰这张表，它只有这里
一个写的人。一格的输出是一串分段，写成 JSON（:ref:`回看：Out`）。为什么是这个样子，见 :ref:`这一生的历史`。

命名空间里的 ``Out``（:class:`Outputs` 的实例）在 kernel 里读这一生每一格的输出（:ref:`在 kernel 里读这一生的输出`）。它读的是记录器手上
的东西：写下的在库里，正在跑与迟到还没拼上的在记录线程的手里，所以它与记录器住在一处，读也经记录线程的收件箱。
``Out`` 原是 IPython 给值缓存 ``_oh`` 起的别名，没有一处按这个名字找它；开机时换成这里的对象，值缓存照旧在 ``_oh`` 与 ``_n``。

输入由 IPython 的保存线程写，IPython 在每次 fork 之前停掉它、不写出缓存；这里在 fork 之前先写出（loommux#005，
https://github.com/ipython/ipython/issues/15495，:ref:`这一生的历史`）。
"""

from __future__ import annotations

import json
import logging
import queue
import sqlite3
import threading
from collections.abc import Callable, Iterator, Mapping
from contextlib import closing
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, cast

from loommux.contract import delivery, logs, segments
from loommux.contract.events import CellFinished, CellOutput
from loommux.contract.translator import Message, Translator
from loommux.in_kernel import sideband
from loommux.platforms.in_kernel import native

if TYPE_CHECKING:
    from ipykernel.zmqshell import ZMQInteractiveShell
    from IPython.core.history import HistoryManager
    from IPython.utils.capture import RichOutput

type Key = tuple[int, int]
"""历史库里一格的钥匙：（会话, 格子号）。"""

_log = logging.getLogger(__name__)

type Packer = Callable[[object], bytes]
type Unpacker = Callable[[bytes], object]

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
    answer: object = None
    error: BaseException | None = None


class Shown(str):
    r"""一格看得见的输出：作为一格最后的表达式时照原文显示，不带引号、不把换行写成 ``\n``。

    它是一份输出，不是一个值：带引号的显示是给值看的。放进列表、字典里时照 ``repr`` 写，几份排在一起才分得出边界。切片、搜索、
    比较、当 ``str`` 传参都照常，``repr()`` 仍是标准的字面量。
    """

    def _repr_pretty_(self, printer: Any, cycle: bool) -> None:  # noqa: ANN401 - IPython 的 printer 不导出类型，协议只要求它有 text() 与 stack
        # printer.stack 是正在画的对象一层一层的 id（IPython.lib.pretty 的 RepresentationPrinter.pretty 每进一层压一个）：只有自己时是最顶层。
        if len(printer.stack) > 1:
            printer.text(repr(self))
            return
        # displayhook 在 text/plain 后面自己补一个换行，一格的输出又多以换行结束：去掉末尾那一个，显示出来与那一格一字不差。
        printer.text(self.removesuffix("\n"))


class Outputs(Mapping[int, Shown]):
    """这一生每一格的输出，命名空间里叫 ``Out``：``Out[3]`` 是第 3 格看得见的全部输出（打印的、展示的、表达式的结果、回溯），一个字符串；``Out.raw(3)`` 是原样的一串分段，图在里面。值在 ``_3``。

    ::

        Out[12].splitlines()[-40:]                                   # 最后 40 行
        [line for line in Out[12].splitlines() if "FAILED" in line]  # 找一个词
        Out.raw(12)[3]                                               # 作为最后一个表达式：那张图再显示一次

    它是一个映射，格子号到那一格的输出：``n in Out``、``len(Out)``、``for n in Out``、``Out.get(n)`` 照常，列的是这一生进过历史的格子。

    醒来那一页说输出太长、换成了提示语时，就这样读；读出来的照样按交付的规矩交到眼前，要整段就在读它的那一眼（或那一格）
    第一行写 ``%%loommux --full-output``。

    看得见的字与醒来那一页同一条规则：图处是它的 ``text/plain`` 占位符，转义与控制字符丢掉，回车之后再写的字盖掉这一行
    原来的（进度条只留最后一版）。正在跑的那一格也读得到，是它此刻攒下的；主壳与看一眼里都能读。只有这一生的格子：一眼
    与监视不进历史，它们的输出在等它们的那一页上。
    """

    def __init__(self, inbox: queue.SimpleQueue[_Line | _Read | Message], history: HistoryManager) -> None:
        self._inbox = inbox
        self._history = history

    def __getitem__(self, number: int) -> Shown:
        return Shown(delivery.visible(segments.terminal(self._parts(number))))

    def __iter__(self) -> Iterator[int]:
        return iter(self.numbers())

    def __len__(self) -> int:
        return len(self.numbers())

    def __contains__(self, number: object) -> bool:
        # 只看号在不在，不为此去读那一格的输出；True 不当成第 1 格，同 __getitem__。
        return isinstance(number, int) and not isinstance(number, bool) and number in self.numbers()

    def raw(self, number: int) -> list[str | RichOutput]:
        """``In[number]`` 那一格原样的一串分段，照先后：字是 ``str``，带着程序写的转义码；图是 IPython 的 ``RichOutput``，带着展示交来的 bundle（``.data``），会显示自己：一眼里把它作为最后一个表达式，那张图就再显示一次。

        整格照先后再放一遍::

            for p in Out.raw(12):
                print(p, end="") if isinstance(p, str) else p.display()

        :raises KeyError: 这一生没有这一格进过历史（一眼、还没开始执行、属于上一生）。
        :raises TimeoutError: 记录线程 5 秒没有回音。
        """
        from IPython.utils.capture import RichOutput

        return [piece if isinstance(piece, str) else RichOutput(piece["data"], {}) for piece in self._parts(number)]

    def _parts(self, number: int) -> list[segments.Segment]:
        # bool 是 int 的子类；Out[True] 多半是写错了，不当成第 1 格。
        if isinstance(number, bool) or not isinstance(number, int):
            raise TypeError(f"格子号是一个 int，收到 {type(number).__name__}")
        return cast("list[segments.Segment]", self._ask((self._history.session_number, number)))

    def numbers(self) -> list[int]:
        """这一生进了历史、此刻读得到的格子号，从小到大。"""
        return cast("list[int]", self._ask(None))

    def _ask(self, key: Key | None) -> object:
        # 不直接读库：上一格的收尾消息可能还排在记录线程的收件箱里，它还没写下。收件箱是先进先出的，读请求排在这一下
        # 之前发出的一切后面，记录线程处理到它时，它们都已处理完。
        request = _Read(key)
        self._inbox.put(request)
        if not request.done.wait(READ_SECONDS):
            raise TimeoutError(f"记录线程 {READ_SECONDS:g} 秒没有回音")
        if request.error is not None:
            raise request.error
        return request.answer

    def __repr__(self) -> str:
        numbers = self.numbers()
        have = "还没有格子" if not numbers else f"有 {len(numbers)} 格：Out[{numbers[0]}] 到 Out[{numbers[-1]}]"
        return (
            f"Out：这一生每一格的输出，{have}。\n"
            "Out[n] 是第 n 格看得见的全部输出（图处是占位符），Out.raw(n) 是原样的一串分段（字带转义码，图是 RichOutput）；"
            "值在 _n；切片、搜索用 Python。"
        )


def load_ipython_extension(shell: ZMQInteractiveShell) -> None:
    kernel = shell.kernel
    history = shell.history_manager
    assert history is not None
    inbox: queue.SimpleQueue[_Line | _Read | Message] = queue.SimpleQueue()

    # 在 send 上接，不用 IPython 自己在内存里收的输出（history_manager.outputs）：它在 ipykernel 里收不到异步格子的
    # 标准输出、把 display 记到下一格、收不到迟到的输出，与子壳交错时还会泄漏。前端实际收到的就是经这里发出的那些
    # 消息：kernel、展示、displayhook、标准输出与标准错误共用这一个 session，主线程、IOPub 线程、子壳线程都经过它。
    # 这里在发送者的线程上，只放进队列，翻译与写库在记录线程里做。
    def keep(message: Message) -> None:
        if message["msg_type"] == "execute_input":
            # execute_input 在执行这次请求的线程上发出，此刻的 get_parent() 就是这次请求；一眼带的格子号与下一格相同，
            # 凭它的 store_history=False 不记。
            request = kernel.get_parent().get("content", {})
            if request.get("store_history", True) and not request.get("silent", False):
                key = (history.session_number, message["content"]["execution_count"])
                inbox.put(_Line(message["parent_header"]["msg_id"], key))
        inbox.put(message)

    kernel.session.send = _after(kernel.session.send, keep)
    # 打包器取自这个 session：它发出消息时用的就是这一对（:ref:`这一生的历史`）。
    threading.Thread(
        target=_record,
        args=(inbox, str(history.hist_file), kernel.session.pack, kernel.session.unpack),
        name="loommux history",
        daemon=True,
    ).start()
    # IPython 导入 IPython.core.history 时登记了 fork 之前停保存线程的钩子；before 钩子按登记的逆序调用，这一个登记得晚，
    # 先跑：输入写下以后，IPython 再停线程。上游修好（https://github.com/ipython/ipython/issues/15495）就删掉它。
    native.before_fork(_write_inputs(history))
    # %who 不列它：它属于 kernel，不是使用者的东西。IPython 的 Out 只是值缓存 _oh 的别名（init_user_ns），displayhook、
    # %reset -f out 与 %history -o 都经 _oh 与 output_hist，不按名字找它：换走这个别名，IPython 自己照常（:ref:`在 kernel 里读这一生的输出`）。
    shell.push({"Out": Outputs(inbox, history)}, interactive=False)


def _write_inputs(history: HistoryManager) -> Callable[[], None]:
    """fork 之前把 IPython 还没写下的输入写进库：IPython 接着停掉保存线程，线程醒来见到停止就返回，不写它手上的缓存。"""

    def write() -> None:
        # 平常的 fork（每一次起子进程）缓存是空的，不碰库。
        if not history.db_input_cache:
            return
        # 不用 history.db：那是主线程建的连接，SQLite 的连接只能在建它的线程里用，fork 却可能发生在子壳、监视或别的线程里。
        # 与保存线程的写同在 db_input_cache_lock 下，后到的一方见到的缓存已经空了，不会写两遍。写库失败时，Python 把
        # before 钩子的异常当作 unraisable 报到标准错误，fork 照常进行。
        with closing(sqlite3.connect(str(history.hist_file), **history.connection_options)) as connection:
            history.writeout_cache(connection)

    return write


def _after[**P](send: Callable[P, Message | None], keep: Callable[[Message], None]) -> Callable[P, Message | None]:
    """包住 ``send``：实参原样转交，发出去的那条消息再交给 ``keep``。"""

    def sending(*args: P.args, **kwargs: P.kwargs) -> Message | None:
        message = send(*args, **kwargs)
        if message is not None:
            keep(message)
        return message

    return sending


def _record(inbox: queue.SimpleQueue[_Line | _Read | Message], path: str, pack: Packer, unpack: Unpacker) -> None:
    """记录线程：照读者的规则把消息归到格子，一格结束时写下它；结束以后迟到的，等队列空下来再拼上。

    正在跑的格子不写：它的输出在 kernel 对象的“最近一格”上；进程死在这一格时也还在那里，直到重启连同历史一起删掉。
    所以不定期写，也不 fsync（``synchronous=OFF``）：这个库只需要挺过 kernel 进程的死亡，写下去的数据在操作系统的
    页缓存里，进程死了它还在。
    """

    # SQLite 的连接只能在建它的线程里用：记录器在记录线程里建。
    _Recorder(path, pack, unpack).run(inbox)


class _Recorder:
    """记录线程手上的东西：翻译器、格子号、还没写下的输出、已经结束与有迟到输出的格子、已经说过没记全的格子。"""

    def __init__(self, path: str, pack: Packer, unpack: Unpacker) -> None:
        self._translator = Translator()
        self._pack = pack
        self._unpack = unpack
        self._keys: dict[str, Key] = {}
        self._parents: dict[str, Key] = {}
        self._seen: set[Key] = set()
        self._pending: dict[Key, list[segments.Segment]] = {}
        self._finished: set[Key] = set()
        self._late: set[Key] = set()
        self._reported: set[Key | None] = set()
        self._connection = sqlite3.connect(path, timeout=30)
        self._connection.execute("PRAGMA synchronous=OFF")

    def run(self, inbox: queue.SimpleQueue[_Line | _Read | Message]) -> None:
        while True:
            try:
                item = inbox.get_nowait() if self._late else inbox.get()
            except queue.Empty:
                late, self._late = self._late, set()
                self._guarded(next(iter(late), None), _write, self._connection, self._pending, late)
                continue
            if isinstance(item, _Line):
                self._expect(item)
            elif isinstance(item, _Read):
                _answer(item, self._connection, self._seen, self._pending)
            else:
                parent = item["parent_header"].get("msg_id", "")
                self._guarded(self._parents.get(parent), self._translate, item)

    def _guarded[*A](self, key: Key | None, step: Callable[[*A], None], *args: *A) -> None:
        # 记录线程是这一生历史唯一的写者：一条消息出错就停下，余下的格子都不进历史，也没有人知道（loommux#016）。
        # 所以出错的那一格说一次没记全，接着处理下一条。
        try:
            step(*args)
        except Exception as error:  # noqa: BLE001 - 任何一条消息都不能让记录线程停下
            if key in self._reported:
                return
            self._reported.add(key)
            # 两位读者各给一份：读那一页的 Agent 从环境的话知道这一格没记全，看守的人从日志拿到回溯。
            logs.event(_log, "history.unrecorded", number=None if key is None else key[1], error=error)
            which = "一格" if key is None else f"In[{key[1]}]"
            sideband.notify(f"这一生的历史没记全 {which} 的输出：{type(error).__name__}: {error}。之后的格子照常记。")

    def _expect(self, line: _Line) -> None:
        ticket = f"{line.key[0]}/{line.key[1]}"
        self._keys[ticket] = line.key
        self._parents[line.msg_id] = line.key
        self._seen.add(line.key)
        self._translator.expect(line.msg_id, ticket)

    def _translate(self, message: Message) -> None:
        # send 上接到的消息还没打包，图是 bytes；照线上的样子打包一遍，存的与前端、守护者收到的同一份（:ref:`这一生的历史`）。
        # header 不动：守护者那一侧反序列化时把其中的日期还原成 datetime，翻译器读的就是那样的。
        message = {**message, "content": self._unpack(self._pack(message["content"]))}
        for event in self._translator.iopub(message) + self._translator.shell(message):
            match event:
                case CellOutput(ticket, piece):
                    key = self._keys[ticket]
                    segments.append(self._pending.setdefault(key, []), piece)
                    if key in self._finished:
                        self._late.add(key)
                case CellFinished(ticket):
                    key = self._keys[ticket]
                    self._finished.add(key)
                    _write(self._connection, self._pending, {key})
                case _:
                    pass


def _answer(request: _Read, connection: sqlite3.Connection, seen: set[Key], pending: dict[Key, list[segments.Segment]]) -> None:
    """回一次读请求：库里写下的，接上手里还没写下的（正在跑的那一格全在手里，迟到的也在）。"""

    try:
        if request.key is None:
            # 一生一个库，会话只有一个：seen 里的都是这一生的。
            request.answer = sorted(line for _, line in seen)
        else:
            written = _written(connection, request.key)
            if written is None and request.key not in seen:
                raise KeyError(f"这一生没有 In[{request.key[1]}] 进过历史：一眼不进历史，也可能还没开始执行")
            # 接缝处的字接上，图的 bundle 拷一份：交出去的不与记录线程手上的共享。
            request.answer = segments.joined(written or [], pending.get(request.key, []))
    except Exception as error:  # noqa: BLE001 - 交回读的那一方；记录线程自己接着干活
        request.error = error
    finally:
        request.done.set()


def _written(connection: sqlite3.Connection, key: Key) -> list[segments.Segment] | None:
    """库里这一格写下的一串；还没有那一行时为 None。"""

    row = connection.execute("SELECT output FROM output_history WHERE session = ? AND line = ?", key).fetchone()
    return None if row is None else json.loads(row[0])


def _write(connection: sqlite3.Connection, pending: dict[Key, list[segments.Segment]], keys: set[Key]) -> None:
    """把这几格攒下的输出接到它们那一行的末尾（没有那一行就新写一行），交出去的从 ``pending`` 里拿掉。

    一格结束时即使什么都没打印也写下一行空输出：库里没有这一行，说的是它还没写进历史（正在跑，或进程死在这一格）。
    迟到的读回那一行、用同一个并进接上再整行写回：这张表只有记录线程一个写者，读与写之间没有别人。
    """

    rows = [(*key, json.dumps(segments.joined(_written(connection, key) or [], pending.pop(key, [])))) for key in keys]
    with connection:
        connection.executemany(
            "INSERT INTO output_history VALUES (?, ?, ?) ON CONFLICT (session, line) DO UPDATE SET output = excluded.output",
            rows,
        )
