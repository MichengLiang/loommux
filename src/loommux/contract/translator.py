"""把 Jupyter 消息译成事件：守护者的读者与 kernel 里的记录器用同一份翻译，两边的输出因此是同一份。"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal

from loommux.contract import segments, sideband
from loommux.contract.events import (
    CellFinished,
    CellMoved,
    CellOutput,
    CellRunning,
    Event,
    Notice,
    WatchCancelling,
    WatchFinished,
    WatchMoved,
    WatchOutput,
    WatchReminded,
    WatchStarted,
)

type Message = dict[str, Any]


@dataclass
class _Closing:
    """一格收尾的两条消息：shell 上的回执给出成败，iopub 上的 idle 说明输出已经到齐。两条先后不定，都到才算结束。"""

    reply: Literal["ok", "error", "aborted"] | None = None
    idle: bool = False
    error: str | None = None
    # 两条消息头里的时刻，取较晚的作结束：输出到齐与成败都定了，这一格才算结束。
    at: datetime | None = None

    def stamp(self, message: Message) -> None:
        moment = _date(message)
        if moment is not None and (self.at is None or moment > self.at):
            self.at = moment


class Translator:
    """一次进程生命里的翻译：记着哪个父消息号属于哪一格、哪个监视。

    见 :ref:`读者把 Jupyter 消息译成事件`。
    """

    def __init__(self) -> None:
        self._cells: dict[str, str] = {}
        self._watches: dict[str, str] = {}
        self._closing: dict[str, _Closing] = {}

    def expect(self, msg_id: str, ticket: str) -> None:
        """登记一格的父消息号。

        监督在 ``execute`` 返回以后、下一个 ``await`` 之前调用它：事件循环是单线程的，读者这时还读不到这一格的任何回音。
        """
        self._cells[msg_id] = ticket
        self._closing[msg_id] = _Closing()

    def iopub(self, message: Message) -> list[Event]:
        parent = message["parent_header"].get("msg_id", "")
        content = message["content"]
        match message["header"]["msg_type"]:
            case "execute_input" if parent in self._cells:
                return [CellRunning(self._cells[parent], content["execution_count"], _date(message))]
            case "stream":
                return self._output(parent, content["text"])
            case "display_data" | "execute_result":
                return self._displayed(parent, content, _date(message))
            case "error":
                if (closing := self._closing.get(parent)) is not None:
                    closing.error = f"{content['ename']}: {content['evalue']}"
                # 回溯原样交出，连同 IPython 上的颜色：剥不剥由读的人定。
                return self._output(parent, "\n".join(content["traceback"]) + "\n")
            case "status" if content["execution_state"] == "idle" and parent in self._closing:
                self._closing[parent].idle = True
                self._closing[parent].stamp(message)
                return self._finish(parent)
            case _:
                return []

    def shell(self, message: Message) -> list[Event]:
        parent = message["parent_header"].get("msg_id", "")
        if message["header"]["msg_type"] == "execute_reply" and parent in self._closing:
            self._closing[parent].reply = message["content"]["status"]
            self._closing[parent].stamp(message)
            return self._finish(parent)
        return []

    def _displayed(self, parent: str, content: dict[str, Any], at: datetime | None) -> list[Event]:
        """一条展示消息：先认几种约定，都不是才是输出。"""

        data = content["data"]
        if (notice := sideband.notice_in(data)) is not None:
            # 环境的话不看父消息号；同一个 bundle 里附着的 text/plain 是给别的前端的，不另成输出。
            fields = sideband.notice_fields(content.get("metadata"))
            return [
                Notice(
                    notice,
                    fields.get("speaker"),
                    fields.get("budget"),
                    tuple(fields.get("registered", ())),
                    tuple(fields.get("spoke", ())),
                    fields.get("wakes", True),
                )
            ]
        if sideband.ACTIVITY_MIME in data:
            return self._moved(parent, at)
        if (payload := sideband.payload_in(data)) is not None:
            return self._sideband(parent, payload, at)
        if segments.has_bitmap(data):
            # 带位图的展示是一张图，存它交来的整个 bundle：挑哪一种表示是读的那一方的事（:ref:`存：一串分段`）。
            return self._output(parent, segments.Display(data=dict(data)))
        text = data.get("text/plain")
        return [] if text is None else self._output(parent, text + "\n")

    def _output(self, parent: str, piece: segments.Segment) -> list[Event]:
        # 格子起的后台任务与线程在这一格结束以后打印的内容，父消息号仍是这一格的，所以仍归它。
        if (ticket := self._cells.get(parent)) is not None:
            return [CellOutput(ticket, piece)]
        if (name := self._watches.get(parent)) is not None:
            return [WatchOutput(name, piece)]
        return []

    def _moved(self, parent: str, at: datetime | None) -> list[Event]:
        if (ticket := self._cells.get(parent)) is not None:
            return [CellMoved(ticket, at)]
        if (name := self._watches.get(parent)) is not None:
            return [WatchMoved(name, at)]
        return []

    def _sideband(self, parent: str, payload: sideband.Payload, at: datetime | None) -> list[Event]:
        match payload:
            case {"event": "registered", "name": str() as name, "msg_id": str() as msg_id, "full_output": bool() as full_output}:
                self._watches[msg_id] = name
                remind = payload.get("remind")
                service = payload.get("service") is True
                elapsed = _seconds(payload.get("elapsed")) or 0.0
                # 登记的旁路消息发在登记它的那一格的父消息头下：对上一格，就是那一格登记的。
                return [WatchStarted(name, self._cells.get(parent), full_output, at, _seconds(remind), service, elapsed)]
            case {"event": "done", "name": str() as name, "status": "ok" | "error" | "cancelled" as status}:
                return [WatchFinished(name, status, payload.get("error"), at)]
            case {"event": "remind", "name": str() as name, "seconds": int() | float() as seconds} if not isinstance(seconds, bool):
                # 改约的那一格的那一页上不亮：那一格刚把它交代过。
                return [WatchReminded(name, float(seconds), at, self._cells.get(parent))]
            case {"event": "cancelling", "name": str() as name}:
                return [WatchCancelling(name, at)]
            case _:
                return []

    def _finish(self, parent: str) -> list[Event]:
        closing = self._closing[parent]
        if closing.reply is None or not closing.idle:
            return []
        del self._closing[parent]
        error = None if closing.reply == "ok" else closing.error
        return [CellFinished(self._cells[parent], closing.reply, error, closing.at)]


def _date(message: Message) -> datetime | None:
    """消息头里 kernel 打下的时刻；jupyter_client 已经把它解成带时区的 datetime。"""

    moment = message["header"].get("date")
    return moment if isinstance(moment, datetime) else None


def _seconds(value: object) -> float | None:
    """登记时说的一个秒数；不是数的当作没说。"""

    return float(value) if isinstance(value, int | float) and not isinstance(value, bool) else None
