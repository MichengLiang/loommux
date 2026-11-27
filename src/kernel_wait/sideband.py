"""旁路消息：监视对守护者说的控制话（``docs/spec.rst`` 的"旁路消息"），以及环境的话（workbench 的 notice 约定）。

它们是 MIME 类型为 :data:`MIME` 的展示消息。展示消息跟随当前上下文的父消息头，所以监视在自己的任务里说的话落在
监视名下，读者据此认出是谁在说；Comm 消息的父消息头取自创建任务的那个格子（ipykernel 7.4 实测），监视改不了它，
所以不用 Comm。

kernel 与守护者两边都导入本模块：IPython 只在真正发消息时才导入，守护者读消息时用不着它。
"""

from __future__ import annotations

from typing import Any, Literal, TypedDict

MIME = "application/vnd.kernel-wait+json"

# 环境的话的约定：loommux（notice.py）与体征（.aktant/vitals_ipython）认的是同一个名字。带着它的展示消息就是一句
# 环境的话，不论同一个 bundle 里还带着什么：说话的一方会附 text/plain，给不认得 notice 的前端看。
NOTICE_MIME = "application/vnd.workbench.notice"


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

    发的是 workbench 的 notice 约定，附着同一行 ``text/plain``；不在 IPython 里时只能 print。
    """

    from IPython import get_ipython

    # 用当前 shell 的发布器：IPython.display.publish_display_data 在没有 shell 的进程里会新建一个。
    shell = get_ipython()
    if shell is None:
        print(text)
    else:
        shell.display_pub.publish({NOTICE_MIME: text, "text/plain": text})


def payload_in(data: dict[str, Any]) -> Payload | None:
    """一条展示消息的数据里带着监视的控制话时，交出它。"""

    return data.get(MIME)


def notice_in(data: dict[str, Any]) -> str | None:
    """一条展示消息是环境的话时，交出那一行。"""

    text = data.get(NOTICE_MIME)
    return None if text is None else str(text)
