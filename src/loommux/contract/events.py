"""读者交给 kernel 对象的事件：kernel 对象只处理这些事件，不接触 Jupyter 协议。

翻译在 :mod:`loommux.contract.translator`。

开始、结束这类事件的时刻取 kernel 在那条消息头里打下的，耗时从它算，再减去电脑睡着的（:ref:`醒来那一页：一行元信息，下面原样`）。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from loommux.contract.segments import Segment

# at 是 kernel 在那条消息头里打下的时刻（``date``）；不经过消息的事件（例如测试里直接构造的）没有时刻，为 None。


@dataclass(frozen=True)
class CellRunning:
    """kernel 开始执行这一格；``number`` 是 ``execute_input`` 带的格子号（``In[n]`` 的 n），由 IPython 在这一生里数；``at`` 是那条消息头里的时刻。"""

    ticket: str
    number: int
    at: datetime | None = None


@dataclass(frozen=True)
class CellOutput:
    """这一格的一段输出（:ref:`存：一串分段`）：字是标准输出与标准错误、不带位图的结果与展示的 ``text/plain``、出错时的回溯；图是带着位图的展示的整个 bundle。"""

    ticket: str
    piece: Segment


@dataclass(frozen=True)
class CellFinished:
    """这一格结束了；``status`` 取自 kernel 的回执，``at`` 是两条收尾消息头里较晚的那个时刻。"""

    ticket: str
    status: Literal["ok", "error", "aborted"]
    error: str | None
    at: datetime | None = None


@dataclass(frozen=True)
class CellMoved:
    """这一格等着的事动了；不带是什么事、动了什么（:ref:`动静往外说一层`）。"""

    ticket: str
    at: datetime | None = None


@dataclass(frozen=True)
class WatchStarted:
    """一个监视登记了；``ticket`` 是登记它的那一格（开机文件、一眼里登记的或认不出时为 None），``full_output`` 是登记时说的，``at`` 是登记那条旁路消息头里的时刻。

    ``remind`` 是登记时约的秒数（带约定的监视），``service`` 说它是服务；两样都没有的是普通监视（:ref:`约定与安灯：活过了等待的监视`）。
    ``elapsed`` 是登记以前这件事已经跑了几秒：它从 ``at`` 往前这么久开始。
    """

    name: str
    ticket: str | None
    full_output: bool
    at: datetime | None = None
    remind: float | None = None
    service: bool = False
    elapsed: float = 0.0


@dataclass(frozen=True)
class WatchOutput:
    """一个监视的一段输出，分法同 :class:`CellOutput`。"""

    name: str
    piece: Segment


@dataclass(frozen=True)
class WatchMoved:
    """一个监视等着的事动了，同 :class:`CellMoved`。"""

    name: str
    at: datetime | None = None


@dataclass(frozen=True)
class WatchFinished:
    name: str
    status: Literal["ok", "error", "cancelled"]
    error: str | None
    at: datetime | None = None


@dataclass(frozen=True)
class WatchReminded:
    """一个监视改约：``seconds`` 秒以后再看，从 ``at`` 算起；``ticket`` 是改约它的那一格（一眼里改的、认不出的为 None）。"""

    name: str
    seconds: float
    at: datetime | None = None
    ticket: str | None = None


@dataclass(frozen=True)
class WatchCancelling:
    """有人请求取消一个监视：请求一发出就算处理过，不等取消落地（:ref:`约定与安灯：活过了等待的监视`）。"""

    name: str
    at: datetime | None = None


@dataclass(frozen=True)
class Notice:
    """环境的一句话，连同约定的 metadata：谁说的、它的上界、登记的地方与说话的地方（traceback 样式的行，最里面的在最后），叫不叫醒正等着的人。

    这几样说话的一方都可以不给：没登记的没有名字与上界，不经 ``loommux.in_kernel.sideband`` 的没有说话的地方，没说叫不叫的就是叫
    （:ref:`有话到了：第三个先回来的条件`）。
    """

    text: str
    speaker: str | None = None
    budget: int | None = None
    registered: tuple[str, ...] = ()
    spoke: tuple[str, ...] = ()
    wakes: bool = True


@dataclass(frozen=True)
class WorkingDirectory:
    """进程此刻的工作目录。

    不出自消息：读者在一格、一眼或一个监视结束时向平台问它（Linux 上读 ``/proc/<进程号>/cwd``），在那个结束事件前面交来。
    """

    path: str


type Event = (
    CellRunning
    | CellOutput
    | CellFinished
    | CellMoved
    | WatchStarted
    | WatchOutput
    | WatchMoved
    | WatchFinished
    | WatchReminded
    | WatchCancelling
    | Notice
    | WorkingDirectory
)
