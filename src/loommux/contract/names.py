"""守护者、kernel 与命令行共用的几个名字：五个环境变量、三个固定的对象身份，kernel 的号与一格的坐标的写法。

守护者拉起每一生时把这一生的号与自己的地址写进它的环境（:ref:`kernel 里的 Kernels：每一生知道自己是谁、守护者在哪`），
环境变量随这一生派生的进程继承下去，kernel 里起的命令行读的是同一份；守护者打开三个固定的对象，命令行按它们挑对象。
日志管道的 fd 号与级别也经环境交给每一生（:ref:`日志：发生过什么，写给看守的人与复盘的人`），kernel 开机读完就从环境里拿掉：那根管道只属于 kernel 进程。
这一生用哪一种边界也写进环境，kernel 里的守夜人扩展照它起守夜人（:ref:`用哪一种边界：部署的人说，serve 核对`）。
kernel 的号写成十进制的数用 ``/`` 连起来（:ref:`号与描述：号不变，描述可改`）：格子头、MCP 的工具、命令行与门的路由都照
:func:`kernel_id_problem` 核对，三个固定的对象永远撞不上它。
它们单住一个只有常量的模块：命令行是一次调用一个进程的信使，导入闭包就是每次调用的启动成本，``in_kernel/prelude/kernels.py`` 带着
``asyncio``，``keeper/application.py`` 带着 Hypermorph 与 jupyter_client。
"""

import re

KERNEL_VARIABLE = "LOOMMUX_KERNEL"
URL_VARIABLE = "LOOMMUX_URL"
LOG_FD_VARIABLE = "LOOMMUX_LOG_FD"
LOG_LEVEL_VARIABLE = "LOOMMUX_LOG_LEVEL"
BOUNDARY_VARIABLE = "LOOMMUX_BOUNDARY"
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


# 号的结构只有一条：组里的号是父号接上“/”与它在父号名下的序数。发号、找父亲、认一家、取子树都照它，写在这一处。
def child_of(parent: str | None, number: int) -> str:
    """``parent`` 名下第 ``number`` 个孩子的号；顶层的 ``parent`` 为 None。"""

    return str(number) if parent is None else f"{parent}/{number}"


def output_label(number: int) -> str:
    """一格出来的东西写 ``Out[3]``：醒来那一页上一格那一段的标题，回头读它写的就是这个。"""

    return f"Out[{number}]"


def input_label(number: int) -> str:
    """交进去的那一格写 ``In [3]``：句子里说它时用（“主壳还被 In [3] 占着”）。

    IPython 本来就这样分：``In`` 是交进去的，``Out`` 是出来的，号是同一个（:ref:`醒来那一页：一行元信息，下面原样`）。
    """

    return f"In [{number}]"


def output_coordinate(ticket: str, number: int | None) -> str:
    """同 :func:`output_label`；kernel 还没给它号时只有票号可写。"""

    return ticket if number is None else output_label(number)


def input_coordinate(ticket: str, number: int | None) -> str:
    """同 :func:`input_label`；kernel 还没给它号时只有票号可写。"""

    return ticket if number is None else input_label(number)


def parent_of(kernel: str) -> str | None:
    """号去掉最后一节；顶层的为 None。"""

    return kernel.rpartition("/")[0] or None


def root_of(kernel: str) -> str:
    """号的第一节：顶层的那一台。它与它的子孙是一家。"""

    return kernel.partition("/")[0]


def within(kernel: str, root: str) -> bool:
    """``kernel`` 是 ``root`` 自己或它的子孙。"""

    return kernel == root or kernel.startswith(f"{root}/")
