"""kernel 里：让 SIGINT 叫醒事件循环，作为 IPython 扩展加载（``--ext kernel_wait.in_kernel.wakeup``）。

异步格子执行时，ipykernel 用一个 Python 层的处理函数把 SIGINT 变成一次取消。Python 的信号处理函数只在主线程执行
字节码时运行，而这时主线程睡在事件循环的等待里；kernel 没有登记唤醒描述符，信号叫不醒它，中断要等别的事情把循环
叫醒才生效（``docs/explanation/design.rst`` 的“中断只打前台”；上游 https://github.com/ipython/ipykernel/issues/881 修好以后，
这个扩展连同它的 ``--ext`` 就删掉）。这里做 asyncio 的 ``add_signal_handler`` 做的那件事：一对 socket，写端登记为
唤醒描述符，读端挂在事件循环上，读到的字节丢掉。

它不改任何信号的处理方式。kernel 空闲时 SIGINT 是忽略，唤醒描述符收不到东西。
"""

from __future__ import annotations

import asyncio
import signal
import socket
import threading
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from IPython.core.interactiveshell import InteractiveShell


# 一个 kernel 进程只有一个 shell、一个主线程的事件循环：唤醒的两端放在这里，不挂到 shell 上它没有的属性里。
_ENDS: list[socket.socket] = []


def load_ipython_extension(shell: InteractiveShell) -> None:
    # 扩展在 kernel 开机时加载，那时事件循环还没转起来：取它要经 asyncio.get_event_loop()，会发 DeprecationWarning
    # （Python 3.14 起报错，tornado 的 IOLoop.current() 也一样，实测）。第一格执行之前循环已经在转，在那时登记；开机文件
    # 不经过 run_cell，不触发它。
    def register(*_: object) -> None:
        # 子壳里的执行（看一眼）也触发 pre_run_cell，可它跑在别的线程上：set_wakeup_fd 只能在主线程调用，要挂的也是
        # 主线程的事件循环。留给主线程上的第一格，钩子不摘（docs/explanation/design.rst 的“中断只打前台”）。
        if threading.current_thread() is not threading.main_thread():
            return
        shell.events.unregister("pre_run_cell", register)
        receive, send = socket.socketpair()
        receive.setblocking(False)
        send.setblocking(False)
        asyncio.get_running_loop().add_reader(receive.fileno(), receive.recv, 4096)
        signal.set_wakeup_fd(send.fileno(), warn_on_full_buffer=False)
        # 两端随这个进程活着：socket 对象被回收就会关掉描述符，唤醒随之失效。
        _ENDS.extend((receive, send))

    shell.events.register("pre_run_cell", register)
