"""在场簿：使用者对守护者说“我还在，别收”的地方（``docs/explanation/design.rst`` 的“在场：有人一直踩，就别收”）。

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
from hypermorph import Description, LiveObject, ObjectDescriptor, ObjectLife, Title, UpdateMode, modifies, state_field

from kernel_wait.kernel import wall_clock

type KernelName = Annotated[str, Title("kernel")]


class Seen(TypedDict):
    """一个声明过在场的 kernel：此刻按住的有几处，最近一次见到人的时刻。"""

    attendees: Annotated[int, Title("按住"), Description("此刻开着的按住连接数"), Ge(0)]
    last_seen: Annotated[datetime, Title("最后见到"), Description("最近一次点一下、按住开始或结束的时刻")]


@dataclass(frozen=True)
class Arrived:
    """门：一条按住的连接开始了。记号由门为这一条连接取，走的时候凭它摘掉。"""

    name: str
    token: str


@dataclass(frozen=True)
class Left:
    """门：那一条按住的连接结束了。"""

    name: str
    token: str


class NotAKernelError(ValueError):
    """要声明在场的不是此刻开着的 kernel：没有这个名字，它是守护者、看板或在场簿，或它正在回收。"""


class Presence(LiveObject):
    """在场簿：每个声明过在场的 kernel 一条。点一下是 heartbeat；按住走门上的 attend。"""

    public_errors = (NotAKernelError,)

    kernels: Annotated[
        dict[KernelName, Seen],
        Title("声明过在场的 kernel"),
        Description("没有那一条，就是没人声明过：没有信号，不是人走了"),
        UpdateMode("mapping"),
    ] = state_field(default_factory=dict)

    def __init__(self, *, life_of: Callable[[str], ObjectLife | None]) -> None:
        # 应用交来的：此刻开着、不在回收的那个 kernel 是哪一生，不是 kernel 时为 None。在命令里同步地问，刚申请的 kernel
        # 马上就认得；记下那一生，同名再开的新一生不继承旧的声明。
        self._life_of = life_of
        self._lives: dict[str, ObjectLife] = {}
        self._holds: dict[str, set[str]] = {}

    @modifies("kernels")
    def heartbeat(self, name: Annotated[str, MinLen(1), Title("kernel")]) -> None:
        """我还在，别收。

        点一下：记下此刻见到了人。它是给管理员的信号，回收不因它被拒；不问是谁、怎么踩。从这一刻起这个 kernel 所在的一家
        属于“有声明的”一组，按离开多久判。常驻的参与者改用门上的按住（kernel-wait attend），断开的那一刻就知道人走了。
        筛选以分钟计，半分钟点一下就够；点得更勤不出错，只是看板一直在动。

        :param name: kernel 的名字（组里的写完整身份）。
        :raises NotAKernelError: 不是此刻开着的 kernel，或它正在回收。
        """

        if not self._admit(name):
            raise NotAKernelError(f"没有叫 {name} 的 kernel（或它正在回收），没有记下在场")
        self._mark(name)

    def _receive(self, message: Arrived | Left, sender: str | None) -> None:
        """门投来的按住开始与结束。消息没有调用方可以回答：不是 kernel 的按住不记，不认识的记号不理。"""

        del sender
        match message:
            case Arrived(name=name, token=token):
                if self._admit(name):
                    self._holds.setdefault(name, set()).add(token)
                    self._mark(name)
            case Left(name=name, token=token):
                if token in self._holds.get(name, set()):
                    self._holds[name].discard(token)
                    self._mark(name)

    def _directory(self, current: Sequence[ObjectDescriptor]) -> None:
        """目录变了：结束了的那一生的声明随之删去。

        目录只是叫醒这一步的铃，删不删问此刻的 kernel 是哪一生：目录是最终一致的值，晚到的一份旧目录里还没有刚申请的
        kernel，照它删会删掉刚记下的声明。
        """

        del current
        for name in [name for name, life in self._lives.items() if self._life_of(name) != life]:
            self._forget(name)

    def _admit(self, name: str) -> bool:
        """这个名字此刻是不是开着的 kernel；同名再开的新一生，先忘掉旧一生的声明。"""

        life = self._life_of(name)
        if life is None:
            return False
        if self._lives.get(name) not in (None, life):
            self._forget(name)
        self._lives[name] = life
        return True

    def _mark(self, name: str) -> None:
        self.kernels[name] = Seen(attendees=len(self._holds.get(name, ())), last_seen=wall_clock())

    def _forget(self, name: str) -> None:
        self._lives.pop(name, None)
        self._holds.pop(name, None)
        self.kernels.pop(name, None)
