"""旁路消息：监视对守护者说的控制话（``docs/reference/spec.rst`` 的"旁路消息"），以及环境的话（workbench 的 notice 约定）。

它们是 MIME 类型为 :data:`MIME` 的展示消息。展示消息跟随当前上下文的父消息头，所以监视在自己的任务里说的话落在
监视名下，读者据此认出是谁在说；Comm 消息的父消息头取自创建任务的那个格子（ipykernel 7.4 实测），监视改不了它，
所以不用 Comm。

环境的话越过上界时要指出是谁说的（``docs/explanation/design.rst`` 的“环境的话：信封、上界与来源”）：本模块作为 IPython 扩展加载
（``--ext kernel_wait.sideband``）时，给每一句补上说话的地方；``speaker()`` 登记一个说话者，带上名字、上界与登记的地方。

kernel 与守护者两边都导入本模块：IPython 只在真正发消息时才导入，守护者读消息时用不着它。
"""

from __future__ import annotations

import importlib.util
import os
import traceback
from collections.abc import Callable
from functools import cache
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, TypedDict

from kernel_wait import delivery

if TYPE_CHECKING:
    from IPython.core.interactiveshell import InteractiveShell

MIME = "application/vnd.kernel-wait+json"

# 环境的话的约定：loommux（notice.py）与体征（.aktant/vitals_ipython）认的是同一个名字。带着它的展示消息就是一句
# 环境的话，不论同一个 bundle 里还带着什么：说话的一方会附 text/plain，给不认得 notice 的前端看。
NOTICE_MIME = "application/vnd.workbench.notice"

# 说话的地方与登记的地方各留最里面的几帧：够认出是哪个工具、哪个钩子，又不把报告撑成一整页调用栈。
FRAMES = 6

# 这些包与模块里的帧是 IPython 怎样把一句话送出去的经过，不是谁在说：事件的分发、发布器、事件循环、线程。
_FRAMEWORKS = ("IPython", "ipykernel", "traitlets", "zmq", "tornado", "jupyter_client", "asyncio", "threading", "kernel_wait")


class NoticeFields(TypedDict, total=False):
    """约定的 metadata（``metadata[NOTICE_MIME]``），每一样都可以省略。"""

    speaker: str
    budget: int
    registered: list[str]
    spoke: list[str]


class Registered(TypedDict):
    """一个监视登记了；它此后的输出以 ``msg_id`` 作父消息号。发在登记它的那一格的父消息头下；``full_output`` 是登记时说的。"""

    event: Literal["registered"]
    name: str
    msg_id: str
    full_output: bool


class Done(TypedDict):
    """一个监视结束了。发在监视自己的父消息头下。"""

    event: Literal["done"]
    name: str
    status: Literal["ok", "error", "cancelled"]
    error: str | None


type Payload = Registered | Done


def send(payload: Payload) -> None:
    """在当前父消息头下发一条旁路消息。在 kernel 里调用。"""

    from IPython.display import display

    display({MIME: payload}, raw=True)


def notify(text: str) -> None:
    """环境对使用者说一句话：它进入 kernel 对象的 ``notices``，不混进格子的输出。在 kernel 里调用。

    发的是 workbench 的 notice 约定，附着同一行 ``text/plain``；不在 IPython 里时只能 print。没有登记：越过上界时按
    说话的地方认出它，上界 8,192 token；要说长话，用 :func:`speaker` 登记。
    """

    _publish(text, {})


def speaker(name: str, *, budget: int = delivery.LIMIT) -> Callable[[str], None]:
    """登记一个说话者，交回它说话的函数。在 kernel 里调用。

    ``budget`` 是它在一格里至多说多少 token（看得见的字，``o200k_base``）；越过时，它在这一格说的话换成一份报告，
    指出它是谁、在哪里登记、在哪里说的。每一句都带上名字、上界与登记的地方。
    """

    # 上界与报告的准确样子：docs/reference/spec.rst 的“环境的话的上界”。
    if budget <= 0:
        raise ValueError(f"上界要一个正数，收到 {budget}")
    fields = NoticeFields(speaker=name, budget=budget, registered=here())

    def say(text: str) -> None:
        _publish(text, fields)

    return say


def _publish(text: str, fields: NoticeFields) -> None:
    from IPython import get_ipython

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
        frame
        for frame in traceback.extract_stack()
        if not frame.filename.startswith("<frozen")
        and Path(frame.filename).name != "ipykernel_launcher.py"
        and not frame.filename.startswith(places)
    ]
    return [f'File "{frame.filename}", line {frame.lineno}, in {frame.name}' for frame in frames[-FRAMES:]]


def load_ipython_extension(shell: InteractiveShell) -> None:
    """kernel 里：环境的话发出之前补上说话的地方（``spoke``），说话的一方照约定直接发消息就行，体征不必改。"""

    publisher = shell.display_pub
    original = publisher.publish

    # 发布在说话者自己的线程上，这一刻的调用栈里，滤掉框架的帧，剩下的就是说话的那段代码（docs/explanation/design.rst 的约束表）。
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


def payload_in(data: dict[str, Any]) -> Payload | None:
    """一条展示消息的数据里带着监视的控制话时，交出它。"""

    return data.get(MIME)


def notice_in(data: dict[str, Any]) -> str | None:
    """一条展示消息是环境的话时，交出那一行。"""

    text = data.get(NOTICE_MIME)
    return None if text is None else str(text)


def notice_fields(metadata: dict[str, Any] | None) -> NoticeFields:
    """一句环境的话随消息带来的约定字段；不合约定的一样当作没说（说话的一方不一定是 kernel-wait）。"""

    raw = (metadata or {}).get(NOTICE_MIME)
    if not isinstance(raw, dict):
        return NoticeFields()
    fields = NoticeFields()
    if isinstance(speaker := raw.get("speaker"), str) and speaker:
        fields["speaker"] = speaker
    if isinstance(budget := raw.get("budget"), int) and not isinstance(budget, bool) and budget > 0:
        fields["budget"] = budget
    for key in ("registered", "spoke"):
        lines = raw.get(key)
        if isinstance(lines, list) and all(isinstance(line, str) for line in lines):
            fields[key] = list(lines)
    return fields
