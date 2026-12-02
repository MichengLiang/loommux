"""kernel 里：kernel-wait 自己的记录写成 JSON 一行，经守护者给的专用管道汇进守护者那一条流。

作为第一个开机扩展加载（``--ext kernel_wait.in_kernel.logs``），后面几个扩展说的话与崩溃都接得住（:doc:`/explanation/logs`）。

不走 stderr：kernel 里的 ``sys.stderr`` 是 ipykernel 的 ``OutStream``，写进去的进了格子的输出；写 fd 2 又被 ipykernel 的
fd 捕获收进格子输出。所以守护者开一根管道、写端经 ``pass_fds`` 交过来，fd 号与级别在环境里。

出口只挂在 ``kernel_wait`` 这一支 logger 上，不往上传，根不碰：根是使用者的。根上有了处理器，使用者在格子里写的
``logging.basicConfig`` 就悄悄不生效，他自己的 ``logging.info`` 也会流进守护者的日志，而那是格子的内容。
"""

from __future__ import annotations

import logging
import os
import select
import threading
from collections.abc import Callable
from typing import TYPE_CHECKING

from kernel_wait.contract import logs
from kernel_wait.contract.names import LOG_FD_VARIABLE, LOG_LEVEL_VARIABLE, NAME_VARIABLE

if TYPE_CHECKING:
    from IPython.core.interactiveshell import InteractiveShell

_log = logging.getLogger(__name__)
# kernel-wait 在 kernel 里起的线程与任务都以它开头（记录线程、监视的根任务）：钩子凭它分出哪些崩溃是系统的。
OWN = "kernel-wait"


class _Pipe(logging.Handler):
    """一条记录一次写进管道。写端非阻塞：管道满了这一条丢掉、记一个数，下一条带上丢了几条；宁可丢记录，不让 kernel 卡在写日志上。"""

    def __init__(self, descriptor: int, process: str) -> None:
        super().__init__()
        self._descriptor = descriptor
        self._dropped = 0
        # 读的一方没了（守护者不在）以后，每一条都只会得到 EPIPE；这时守夜人正在收这一生。
        self._gone = False
        self.setFormatter(logs.JsonFormatter(process))

    def emit(self, record: logging.LogRecord) -> None:
        # Handler.handle 已经拿着这个处理器的锁调 emit：几条线程的记录不会交错写进同一行。
        if self._gone:
            return
        record.dropped = self._dropped
        try:
            payload = (self.format(record) + "\n").encode()
            written = os.write(self._descriptor, payload)
        except BlockingIOError:
            self._dropped += 1
            return
        except BrokenPipeError:
            self._gone = True
            return
        except Exception:  # noqa: BLE001 - logging 的规矩：处理器出错交给 handleError，不往写日志的地方抛
            self.handleError(record)
            return
        self._dropped = 0
        # 超过 PIPE_BUF 的一条可能只写进一部分：余下的照常写完，守护者的读线程一直在读，管道很快就有地方。
        # 写不完（读的一方停了）就留下半行，守护者把解不开的一行原样记下。
        if written < len(payload):
            self._finish(payload[written:])

    def _finish(self, rest: bytes) -> None:
        while rest:
            _, ready, _ = select.select([], [self._descriptor], [], 1)
            if not ready:
                return
            try:
                rest = rest[os.write(self._descriptor, rest) :]
            except BlockingIOError:
                continue
            except OSError:
                return


type _Hook = Callable[[threading.ExceptHookArgs], object]


def _hooked(previous: _Hook) -> _Hook:
    def crashed(args: threading.ExceptHookArgs) -> None:
        # 使用者的线程崩了，回溯照旧进格子的输出：那是格子的内容，不是系统的崩溃。
        if args.thread is None or not args.thread.name.startswith(OWN) or args.exc_type is SystemExit:
            previous(args)
            return
        logs.event(_log, "crash", where=f"线程 {args.thread.name}", error=args.exc_value)

    return crashed


def load_ipython_extension(_shell: InteractiveShell) -> None:
    # 读完就从环境里拿掉：使用者的子进程不继承这根管道（写端也设成不可继承），环境里也就不该留着它的号。
    descriptor = int(os.environ.pop(LOG_FD_VARIABLE))
    level = os.environ.pop(LOG_LEVEL_VARIABLE)
    os.set_inheritable(descriptor, False)
    os.set_blocking(descriptor, False)
    own = logging.getLogger("kernel_wait")
    own.addHandler(_Pipe(descriptor, f"kernel {os.environ[NAME_VARIABLE]}"))
    own.setLevel(level)
    own.propagate = False
    threading.excepthook = _hooked(threading.excepthook)
