"""守护者、kernel 与命令行共用的几个名字：四个环境变量、三个固定的对象身份，与 kernel 的号的写法。

守护者拉起每一生时把这一生的号与自己的地址写进它的环境（:ref:`kernel 里的 Kernels：每一生知道自己是谁、守护者在哪`），
环境变量随这一生派生的进程继承下去，kernel 里起的命令行读的是同一份；守护者打开三个固定的对象，命令行按它们挑对象。
日志管道的 fd 号与级别也经环境交给每一生（:doc:`/explanation/logs`），kernel 开机读完就从环境里拿掉：那根管道只属于 kernel 进程。
kernel 的号写成十进制的数用 ``/`` 连起来（:ref:`号与描述：地址不变，含义可改`）：格子头、MCP 的工具、命令行与门的路由都照
:func:`kernel_id_problem` 核对，三个固定的对象永远撞不上它。
它们单住一个只有常量的模块：命令行是一次调用一个进程的信使，导入闭包就是每次调用的启动成本，``in_kernel/kernels.py`` 带着
``asyncio``，``keeper/application.py`` 带着 Hypermorph 与 jupyter_client。
"""

import re

KERNEL_VARIABLE = "LOOMMUX_KERNEL"
URL_VARIABLE = "LOOMMUX_URL"
LOG_FD_VARIABLE = "LOOMMUX_LOG_FD"
LOG_LEVEL_VARIABLE = "LOOMMUX_LOG_LEVEL"
DAEMON_ID = "daemon"
BOARD_ID = "board"
PRESENCE_ID = "presence"

# 号从 1 发起：0 与前导零不是守护者发得出来的号，写成它们就是写错。
_KERNEL_ID = re.compile(r"[1-9][0-9]*(?:/[1-9][0-9]*)*")


def kernel_id_problem(text: str) -> str | None:
    """``text`` 不是 kernel 的号时说出号怎样写；是号时为 None。"""

    if _KERNEL_ID.fullmatch(text):
        return None
    return f"{text!r} 不是 kernel 的号：kernel 用号寻址，写 7，组里的写 7/2"
