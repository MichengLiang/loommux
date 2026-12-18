"""交格子、等一件事的人对这件工作的两个预估：预计多久做完、健康时最长安静多久（:ref:`预估写成对工作的断言`）。

没写时的默认、“参数、格子头、默认”的取法与旧名字的改名提示只写在这里：观察者照它等，守护者照它往 kernel 里说
（:ref:`期限往里说一层`），格子头与 kernel 里的监视拒收旧名字时说的也是这里的话。
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Protocol

# 两个预估都没写时各是 10 秒：几秒内结束的格子不用写，第一次跑的先回来看进度（:ref:`预估写成对工作的断言`）。
DEFAULT_SECONDS = 10.0

DONE_WITHIN = "预计多少秒之内做完，照上一次的耗时写"
LONGEST_QUIET = "健康地跑着时两次输出之间最长安静多久"

# 旧的名字说的是观察的一方能忍多久，召唤“宽一点”的先验；不兼容：写了就拒，说出新的写法。格子头的选项与参数各有各的拼法。
RENAMED = {
    "--wait": f"--wait 改名 --done-within：{DONE_WITHIN}",
    "--silence": f"--silence 改名 --longest-quiet：{LONGEST_QUIET}",
    "timeout": f"timeout= 改名 done_within=：{DONE_WITHIN}",
    "silence": f"silence= 改名 longest_quiet=：{LONGEST_QUIET}",
    "remind": "remind= 改名：写 background=True, done_within=秒（预计多少秒以后有结果，照上一次的耗时写）",
}


class Said(Protocol):
    """格子头说的两个预估（:class:`loommux.contract.header.Header` 就是）。只认这两样：格子头从这里取改名的说法，这里不反过来认它。"""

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
