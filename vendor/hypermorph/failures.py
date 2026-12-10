"""存下来、可能交给不止一位领取者的失败。

Runtime 的关闭、来源的结果、宿主持有的应用都把失败存进结果凭证，让每个领取者得到同一个
异常对象（身份不变，``is`` 成立）。但每次 ``raise`` 都会把领取者的帧接到异常的
``__traceback__`` 上：直接重抛存下的异常，第 N 位领取者看到的 traceback 里叠着前 N-1 位的帧，
还一直引用着它们的局部变量。所以失败当时就把 traceback 一起记下，每次交付先复位到这一份，
形状与 :class:`asyncio.Future` 存 ``_exception_tb`` 相同。
"""

from __future__ import annotations

from dataclasses import dataclass
from types import TracebackType
from typing import NoReturn


@dataclass(frozen=True, slots=True)
class Failure:
    """一份失败与它失败当时的 traceback。"""

    error: BaseException
    traceback: TracebackType | None

    @classmethod
    def of(cls, error: BaseException) -> Failure:
        """在失败当时记下；之后的领取都从这一份 traceback 开始。"""

        return cls(error, error.__traceback__)

    def deliver(self) -> NoReturn:
        """把同一个异常交给这一位领取者，traceback 只含失败当时的帧与这位领取者自己的帧。"""

        raise self.error.with_traceback(self.traceback)
