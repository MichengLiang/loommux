"""在场簿：使用者对守护者说“我还在，别收”的地方（:ref:`在场：有人一直踩，就别收`）。

它是给管理员的信号，不是正确性的合同：没有人声明时一切照旧，回收的核对仍只看 kernel 的最后操作。声明不问是谁、怎么踩：

* 点一下：公开命令 :meth:`Presence.heartbeat`，一次性的参与者（Bash 的循环、cron、curl、手敲）用它；
* 按住：门上的 ``attend`` 路由在连接开着时算一处，开始与结束各向这里投一条消息（:class:`Arrived`、:class:`Left`）。按住不是
  公开命令：按下的一方崩溃了，松开就永远不来；门与守护者同一个进程，连接断开它当场知道。

在场簿单独一个对象：声明是对守护者说的，不写进 kernel 对象，看着 kernel 的人不因为别人在踩收到新版本。看板把它投影到行上。
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Annotated, TypedDict

from annotated_types import Ge, MinLen
from hypermorph import Description, LiveObject, ObjectDescriptor, Title, UpdateMode, modifies, state_field

from loommux.contract.refusals import NotAKernelError
from loommux.keeper.kernel_object.state import wall_clock

type KernelId = Annotated[str, Title("kernel")]


class Seen(TypedDict):
    """一个声明过在场的 kernel：此刻按住的有几处，最近一次见到人的时刻。"""

    attendees: Annotated[int, Title("按住"), Description("此刻开着的按住连接数"), Ge(0)]
    hosts: Annotated[
        list[int],
        Title("宿主"),
        Description("此刻按住它的是本机上哪几个进程（MCP 会话的宿主，例如一个 Claude Code）；认不出的、attend 按住的不在里面"),
    ]
    last_seen: Annotated[datetime, Title("最后见到"), Description("最近一次点一下、按住开始或结束的时刻")]


@dataclass(frozen=True)
class Arrived:
    """门：一条按住的连接开始了。记号由门为这一条连接取，走的时候凭它摘掉；``host`` 是连着的那个进程，认不出时为 None。"""

    kernel: str
    token: str
    host: int | None = None


@dataclass(frozen=True)
class Left:
    """门：那一条按住的连接结束了。"""

    kernel: str
    token: str


class Presence(LiveObject):
    """在场簿：每个声明过在场的 kernel 一条。点一下是 heartbeat；按住走门上的 attend。"""

    public_errors = (NotAKernelError,)

    kernels: Annotated[
        dict[KernelId, Seen],
        Title("声明过在场的 kernel"),
        Description("没有那一条，就是没人声明过：没有信号，不是人走了"),
        UpdateMode("mapping"),
    ] = state_field(default_factory=dict)

    def __init__(self, *, is_kernel: Callable[[str], bool]) -> None:
        # 应用交来的：这个号此刻是不是开着、不在回收的 kernel。在命令里同步地问，刚申请的 kernel 马上就认得。号不再发给
        # 别人，所以声明只按号记，不必记是哪一生（:ref:`号与描述：号不变，描述可改`）。
        self._is_kernel = is_kernel
        # kernel → 记号 → 宿主的进程号。
        self._holds: dict[str, dict[str, int | None]] = {}

    @modifies("kernels")
    def heartbeat(self, kernel: Annotated[str, MinLen(1), Title("kernel")]) -> None:
        """我还在，别收。

        点一下：记下此刻见到了人。它是给管理员的信号，回收不因它被拒；不问是谁、怎么踩。从这一刻起这个 kernel 所在的一家
        属于“有声明的”一组，按离开多久判。常驻的参与者改用门上的按住（loommux attend），断开的那一刻就知道人走了。
        筛选以分钟计，半分钟点一下就够；点得更勤不出错，只是看板一直在动。

        :param kernel: kernel 的号（组里的写完整的号）。
        :raises NotAKernelError: 不是此刻开着的 kernel，或它正在回收。
        """

        if not self._is_kernel(kernel):
            raise NotAKernelError(f"没有号为 {kernel} 的 kernel（或它正在回收），没有记下在场")
        self._mark(kernel)

    def _receive(self, message: Arrived | Left, sender: str | None) -> None:
        """门投来的按住开始与结束。消息没有调用方可以回答：不是 kernel 的按住不记，不认识的记号不理。"""

        del sender
        match message:
            case Arrived(kernel=kernel, token=token, host=host):
                if self._is_kernel(kernel):
                    self._holds.setdefault(kernel, {})[token] = host
                    self._mark(kernel)
            case Left(kernel=kernel, token=token):
                if token in self._holds.get(kernel, {}):
                    del self._holds[kernel][token]
                    self._mark(kernel)

    def _directory(self, current: Sequence[ObjectDescriptor]) -> None:
        """目录变了：结束了的、正在回收的 kernel 的声明随之删去。

        目录只是叫醒这一步的铃，删不删问此刻是不是 kernel：目录是最终一致的值，晚到的一份旧目录里还没有刚申请的
        kernel，照它删会删掉刚记下的声明。
        """

        del current
        for kernel in [kernel for kernel in {*self.kernels, *self._holds} if not self._is_kernel(kernel)]:
            self._forget(kernel)

    def _mark(self, kernel: str) -> None:
        holds = self._holds.get(kernel, {})
        hosts = sorted({host for host in holds.values() if host is not None})
        self.kernels[kernel] = Seen(attendees=len(holds), hosts=hosts, last_seen=wall_clock())

    def _forget(self, kernel: str) -> None:
        self._holds.pop(kernel, None)
        self.kernels.pop(kernel, None)
