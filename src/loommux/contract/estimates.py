"""交格子、等一件事的人对这件工作的两个预估：预计多久做完、健康时最长安静多久（:ref:`预估写成对工作的断言`）。

没写时的默认、“参数、格子头、默认”的取法与写了 ``timeout`` 时的那句话只写在这里：观察者照它等，守护者照它往 kernel 里说
（:ref:`期限往里说一层`），Python 入口与 HTTP 路由拒收 ``timeout`` 时说的也是这里的话。
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Protocol

# 两个预估都没写时各是 10 秒：几秒内结束的格子不用写，第一次跑的先回来看进度（:ref:`预估写成对工作的断言`）。
DEFAULT_SECONDS = 10.0

DONE_WITHIN = "预计多少秒之内做完，照上一次的耗时写"
LONGEST_QUIET = "健康地跑着时两次输出之间最长安静多久"

# timeout 是满世界写等待时的那个词，读的人没读到它也会写出来，所以写了它的那一刻说一句这里怎样写；不说它改过名：
# 读的人没有那段历史（:ref:`预估写成对工作的断言`）。别的不认的名字照 Python 不认一个参数的样子拒收，说明里也不提。
NO_TIMEOUT = f"这里没有 timeout：写 done_within=，{DONE_WITHIN}"


class Said(Protocol):
    """格子头说的两个预估（:class:`loommux.contract.header.Header` 就是）。只认这两样：格子头从这里取默认，这里不反过来认它。"""

    @property
    def done_within(self) -> float | None: ...

    @property
    def longest_quiet(self) -> float | None: ...


@dataclass(frozen=True)
class Estimates:
    """这一次的两个预估（秒，生效值）与写的人说了哪几个。

    写没写要一直带到画页那里：写了的才是预估，估得离谱时那一页并排写出来；没写的是默认的 10 秒，不是谁的判断。"""

    done_within: float
    longest_quiet: float
    written: frozenset[str]

    @property
    def hears_quiet(self) -> bool:
        """安静那一道这一次听不听。

        安静靠输出分辨“在跑”与“卡住”，只对会出声的活有用。写了 ``longest_quiet`` 又不小于 ``done_within``，是写的人说这件活
        中途不出声、安静不算信号：这一次只按 ``done_within`` 醒，醒来说的是过了预计，不说安静（:ref:`预估写成对工作的断言`）。
        没写的 10 秒不是谁的判断，照旧听：两个默认同时到时说“没有新输出”，读的人由此知道它一声没出。"""

        return "longest_quiet" not in self.written or self.longest_quiet < self.done_within

    @classmethod
    def of(cls, done_within: float | None, longest_quiet: float | None, said: Said | None = None) -> Estimates:
        """给了参数就用它，没给取格子头，都没说时 :data:`DEFAULT_SECONDS`（:ref:`格子头：提交与等待写在一起`）。

        :raises ValueError: 写了的不是正的有限秒数；在交出去之前说，消息用新名字。
        """

        done_within = done_within if done_within is not None else (said.done_within if said is not None else None)
        longest_quiet = longest_quiet if longest_quiet is not None else (said.longest_quiet if said is not None else None)
        for name, value in (("done_within", done_within), ("longest_quiet", longest_quiet)):
            if value is not None and (
                isinstance(value, bool) or not isinstance(value, int | float) or not (math.isfinite(value) and value > 0)
            ):
                raise ValueError(f"{name} 要一个正的有限秒数，收到 {value!r}")
        written = frozenset(name for name, value in (("done_within", done_within), ("longest_quiet", longest_quiet)) if value is not None)
        return cls(
            DEFAULT_SECONDS if done_within is None else float(done_within),
            DEFAULT_SECONDS if longest_quiet is None else float(longest_quiet),
            written,
        )
