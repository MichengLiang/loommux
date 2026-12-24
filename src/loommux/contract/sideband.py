"""旁路消息与环境的话在消息里的样子：kernel 里发、读者读，两边照这一份。"""

from __future__ import annotations

from typing import Any, Literal, TypedDict

MIME = "application/vnd.loommux.watch+json"

# 环境的话的约定是 workbench 的，家在 workbench 的 .aktant/notifications/docs/design.md：体征、伙伴的钟声、上游订阅照它说，
# loommux 照它读。带着它的展示消息就是一句环境的话，不论同一个 bundle 里还带着什么：说话的一方会附 text/plain，给不认得
# notice 的前端看。
NOTICE_MIME = "application/vnd.workbench.notice"

# “动了”的约定也是 workbench 的，家在同一篇：正在等一件事的代码，看见那件事有了动静，就发一条带着它的展示消息。内容不看，只看它发在
# 谁的父消息头下；不附 text/plain，哪一种前端都画不出字。shellwork 等命令、loommux 的观察者等别的 kernel，都照它说。
ACTIVITY_MIME = "application/vnd.workbench.activity"

# 第三条约定往里说，家也在同一篇：守护者交格子时，把交它的人对这件工作的两个预估放进 execute_request 的 metadata，这是键；
# 秒数从这条消息头的 date 算起。shellwork 的前台等待没写自己等多久时跟着它（:ref:`期限往里说一层`）。
EXPECTATION_KEY = "application/vnd.workbench.expectation"


class Expectation(TypedDict):
    """交格子的人对这件工作的预估（``metadata[EXPECTATION_KEY]``），秒（:ref:`预估写成对工作的断言`）。"""

    done_within: float
    longest_quiet: float


class NoticeFields(TypedDict, total=False):
    """约定的 metadata（``metadata[NOTICE_MIME]``），每一样都可以省略。"""

    speaker: str
    budget: int
    registered: list[str]
    spoke: list[str]
    # 叫不叫醒正等着的人；没说就是叫（:ref:`有话到了：第三个先回来的条件`）。
    wakes: bool


class Registered(TypedDict):
    """一个监视登记了；它此后的输出以 ``msg_id`` 作父消息号。

    发在登记它的那一格的父消息头下；``full_output``、``remind``（约的秒数）与 ``service`` 是登记时说的，``elapsed`` 是登记以前这件事已经跑了几秒。
    """

    event: Literal["registered"]
    name: str
    msg_id: str
    full_output: bool
    remind: float | None
    service: bool
    elapsed: float


class Done(TypedDict):
    """一个监视结束了。发在监视自己的父消息头下。"""

    event: Literal["done"]
    name: str
    status: Literal["ok", "error", "cancelled"]
    error: str | None


class Remind(TypedDict):
    """一个监视改约：``seconds`` 秒以后再看。发在改约它的那一格（或那一眼）的父消息头下：读者凭它认出是哪一格改的约。"""

    event: Literal["remind"]
    name: str
    seconds: float


class Cancelling(TypedDict):
    """有人请求取消一个监视。在请求的那一刻发，不等取消在事件循环上落地；在哪里发都行，读者不看它的父消息头。"""

    event: Literal["cancelling"]
    name: str


type Payload = Registered | Done | Remind | Cancelling


def payload_in(data: dict[str, Any]) -> Payload | None:
    """一条展示消息的数据里带着监视的控制话时，交出它。"""

    return data.get(MIME)


def notice_in(data: dict[str, Any]) -> str | None:
    """一条展示消息是环境的话时，交出那一行。"""

    text = data.get(NOTICE_MIME)
    return None if text is None else str(text)


def notice_fields(metadata: dict[str, Any] | None) -> NoticeFields:
    """一句环境的话随消息带来的约定字段；不合约定的一样当作没说（说话的一方不一定是 loommux）。"""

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
    # 只认真的布尔值：写坏了的当没说，也就是叫。话埋了没有人知道，多叫一次当场看得见。
    if isinstance(wakes := raw.get("wakes"), bool):
        fields["wakes"] = wakes
    return fields
