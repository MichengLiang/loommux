"""旁路消息：kernel 对守护者说的控制话（``docs/spec.rst`` 的"旁路消息"）。

它们是 MIME 类型为 :data:`MIME` 的展示消息。展示消息跟随当前上下文的父消息头，所以监视在自己的任务里说的话落在
监视名下，读者据此认出是谁在说；Comm 消息的父消息头取自创建任务的那个格子（ipykernel 7.4 实测），监视改不了它，
所以不用 Comm。

kernel 与守护者两边都导入本模块：IPython 只在真正发消息时才导入，守护者读消息时用不着它。
"""

from __future__ import annotations

from typing import Any, Literal, TypedDict

MIME = "application/vnd.kernel-wait+json"


class Registered(TypedDict):
    """一个监视登记了；它此后的输出以 ``msg_id`` 作父消息号。发在登记它的那一格的父消息头下。"""

    event: Literal["registered"]
    name: str
    msg_id: str


class Done(TypedDict):
    """一个监视结束了。发在监视自己的父消息头下。"""

    event: Literal["done"]
    name: str
    status: Literal["ok", "error", "cancelled"]
    error: str | None


class Said(TypedDict):
    """环境的一句话。"""

    event: Literal["notice"]
    text: str


type Payload = Registered | Done | Said


def send(payload: Payload) -> None:
    """在当前父消息头下发一条旁路消息。在 kernel 里调用。"""

    from IPython.display import display

    display({MIME: payload}, raw=True)


def notify(text: str) -> None:
    """环境对使用者说一句话：它进入 kernel 对象的 ``notices``，不混进格子的输出。在 kernel 里调用。"""

    send({"event": "notice", "text": text})


def payload_in(data: dict[str, Any]) -> Payload | None:
    """一条展示消息的数据里带着旁路内容时，交出它。"""

    return data.get(MIME)
