"""kernel 里说话：监视对守护者说的控制话，以及环境的话。

控制话见 :ref:`旁路消息`，环境的话照 workbench 的 notice 约定。

消息的样子在 :mod:`loommux.contract.sideband`，守护者的读者照同一份读；这里是发的一侧。它们是 MIME 类型为
:data:`loommux.contract.sideband.MIME` 的展示消息。展示消息跟随当前上下文的父消息头，所以监视在自己的任务里说的话落在
监视名下，读者据此认出是谁在说；Comm 消息的父消息头取自创建任务的那个格子（ipykernel 7.4 实测），监视改不了它，
所以不用 Comm。

环境的话越过上界时要指出是谁说的（:ref:`环境的话：信封、上界与来源`）：本模块作为 IPython 扩展加载
（``--ext loommux.in_kernel.sideband``）时，给每一句补上说话的地方；``speaker()`` 登记一个说话者，带上名字、上界与登记的地方。
发布在说话者自己的线程上，那一刻的调用栈滤掉框架的帧，剩下的就是说话的那段代码（:ref:`约束 <等待与醒来那一页::约束>`）。

见 :ref:`环境的话的上界`。
"""

from __future__ import annotations

import importlib.util
import os
import traceback
from functools import cache
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol

from loommux.contract import delivery
from loommux.contract.sideband import MIME, NOTICE_MIME, NoticeFields, Payload

if TYPE_CHECKING:
    from IPython.core.interactiveshell import InteractiveShell

# 说话的地方与登记的地方各留最里面的几帧：够认出是哪个工具、哪个钩子，又不把报告撑成一整页调用栈。
FRAMES = 6

# 这些包与模块里的帧是 IPython 怎样把一句话送出去的经过，不是谁在说：事件的分发、发布器、事件循环、线程。
_FRAMEWORKS = ("IPython", "ipykernel", "traitlets", "zmq", "tornado", "jupyter_client", "asyncio", "threading", "loommux")


def send(payload: Payload) -> None:
    """在当前父消息头下发一条旁路消息。在 kernel 里调用。"""

    from IPython.display import display

    display({MIME: payload}, raw=True)


def notify(text: str, *, wakes: bool = True) -> None:
    """环境对使用者说一句话：它不混进格子的输出，画在他下一页的末尾。在 kernel 里调用。

    他正在 ``cell`` 或 ``wait`` 里等着这台 kernel，这一句一到他就先回来，等的事照跑；晚几分钟读到也一样的，写 ``wakes=False``。

    发的是 workbench 的 notice 约定，附着同一行 ``text/plain``；不在 IPython 里时只能 print。没有登记：越过上界时按
    说话的地方认出它，上界 8,192 token；要说长话，用 :func:`speaker` 登记。

    :param wakes: 叫不叫醒正等着这台 kernel 的人。
    """

    _publish(text, {}, wakes=wakes)


class Say(Protocol):
    """:func:`speaker` 交回的说话的函数。"""

    def __call__(self, text: str, *, wakes: bool | None = None) -> None:
        """说一句；``wakes`` 只管这一句，不写时照登记时说的。"""
        ...


def speaker(name: str, *, budget: int = delivery.LIMIT, wakes: bool = True) -> Say:
    """登记一个说话者，交回它说话的函数。在 kernel 里调用。

    ``budget`` 是它在一格里至多说多少 token（看得见的字，``o200k_base``）；越过时，它在这一格说的话换成一份报告，
    指出它是谁、在哪里登记、在哪里说的。每一句都带上名字、上界与登记的地方。

    ``wakes`` 是它的话叫不叫醒正等着这台 kernel 的人，同 :func:`notify`；轻重不一的，说那一句时另写：``say("内存告急", wakes=True)``。
    """

    if budget <= 0:
        raise ValueError(f"上界要一个正数，收到 {budget}")
    fields = NoticeFields(speaker=name, budget=budget, registered=here())

    usual = wakes

    def say(text: str, *, wakes: bool | None = None) -> None:
        _publish(text, fields, wakes=usual if wakes is None else wakes)

    return say


def _publish(text: str, fields: NoticeFields, *, wakes: bool) -> None:
    from IPython import get_ipython

    # 叫是约定的默认，不必写；不叫才写进 metadata。
    if not wakes:
        fields = {**fields, "wakes": False}
    # 用当前 shell 的发布器：IPython.display.publish_display_data 在没有 shell 的进程里会新建一个。
    shell = get_ipython()
    if shell is None:
        print(text)
    else:
        metadata = {NOTICE_MIME: dict(fields)} if fields else None
        shell.display_pub.publish({NOTICE_MIME: text, "text/plain": text}, metadata)


@cache
def _framework_places() -> tuple[str, ...]:
    """框架的包所在的目录与模块文件；用 find_spec 找，不为此导入它们。"""

    places: list[str] = []
    for name in _FRAMEWORKS:
        spec = importlib.util.find_spec(name)
        if spec is None:
            continue
        if spec.submodule_search_locations:
            places += [str(Path(location)) + os.sep for location in spec.submodule_search_locations]
        elif spec.origin is not None:
            places.append(spec.origin)
    return tuple(places)


def here() -> list[str]:
    """调用它的这一刻在哪里：traceback 样式的行，滤掉框架的帧，最里面的在最后，至多 :data:`FRAMES` 帧。"""

    places = _framework_places()
    frames = [
        frame for frame in traceback.extract_stack() if not frame.filename.startswith("<frozen") and not frame.filename.startswith(places)
    ]
    return [f'File "{frame.filename}", line {frame.lineno}, in {frame.name}' for frame in frames[-FRAMES:]]


def load_ipython_extension(shell: InteractiveShell) -> None:
    """kernel 里：环境的话发出之前补上说话的地方（``spoke``），说话的一方照约定直接发消息就行，体征不必改。"""

    publisher = shell.display_pub
    original = publisher.publish

    # 其余实参（source、transient、update……）原样交给 IPython 的发布器，它们的类型由它定。
    def publish(
        data: dict[str, Any],
        metadata: dict[str, Any] | None = None,
        *args: Any,  # noqa: ANN401
        **kwargs: Any,  # noqa: ANN401
    ) -> None:
        if isinstance(data, dict) and NOTICE_MIME in data:
            metadata = dict(metadata or {})
            fields = dict(metadata.get(NOTICE_MIME) or {})
            if "spoke" not in fields:
                fields["spoke"] = here()
                metadata[NOTICE_MIME] = fields
        original(data, metadata, *args, **kwargs)

    publisher.publish = publish
