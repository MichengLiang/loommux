"""读者交给 kernel 对象的事件。kernel 对象只处理这些事件，不接触 Jupyter 协议（翻译在 :mod:`kernel_wait.reader`）。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True)
class CellRunning:
    """kernel 开始执行这一格；``number`` 是 ``execute_input`` 带的格子号（``In[n]`` 的 n），由 IPython 在这一生里数。"""

    ticket: str
    number: int


@dataclass(frozen=True)
class CellOutput:
    """这一格的一段输出：标准输出与标准错误、结果与展示内容的文本、出错时的回溯。"""

    ticket: str
    text: str


@dataclass(frozen=True)
class CellFinished:
    """这一格结束了；``status`` 取自 kernel 的回执。"""

    ticket: str
    status: Literal["ok", "error", "aborted"]
    error: str | None


@dataclass(frozen=True)
class WatchStarted:
    """一个监视登记了；``ticket`` 是登记它的那一格（开机文件、一眼里登记的或认不出时为 None），``full_output`` 是登记时说的。"""

    name: str
    ticket: str | None
    full_output: bool


@dataclass(frozen=True)
class WatchOutput:
    name: str
    text: str


@dataclass(frozen=True)
class WatchFinished:
    name: str
    status: Literal["ok", "error", "cancelled"]
    error: str | None


@dataclass(frozen=True)
class Notice:
    """环境的一句话，连同约定的 metadata：谁说的、它的上界、登记的地方与说话的地方（traceback 样式的行，最里面的在最后）。

    后四样说话的一方都可以不给：没登记的没有名字与上界，不经 ``kernel_wait.sideband`` 的没有说话的地方。
    """

    text: str
    speaker: str | None = None
    budget: int | None = None
    registered: tuple[str, ...] = ()
    spoke: tuple[str, ...] = ()


type Event = CellRunning | CellOutput | CellFinished | WatchStarted | WatchOutput | WatchFinished | Notice
