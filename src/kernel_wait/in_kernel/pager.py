"""kernel 里：``obj?``、``obj??`` 的说明直接打印出来，作为 IPython 扩展加载（``--ext kernel_wait.in_kernel.pager``）。

IPython 经 ``show_in_pager`` 钩子交出说明；ipykernel 以优先级 99 装的那一个把它写成 ``execute_reply`` 的 page payload，不经 IOPub，
Jupyter 的前端放进 pager。kernel-wait 的读者只读 IOPub 上的输出，这份说明就哪里都不在（kernel-wait#014）。这里以更靠前的优先级装一个
直接打印的钩子，像终端里没有 pager 的 IPython：说明成了标准输出上的字，归它所在的那一格或那一眼，kernel 对象、这一生的历史与
``Outputs`` 照常拿到同一串（:ref:`存：一串分段`）。不分页、不等回答：读的一方没有键盘。
"""

from __future__ import annotations

import sys
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from IPython.core.interactiveshell import InteractiveShell

# IPython 的钩子链按优先级从小到大试；ipykernel 装 payload 的那一个是 99。
_BEFORE_PAYLOAD = 10


def _print(_shell: InteractiveShell, data: str | dict[str, Any], start: int = 0, *_args: object, **_kwargs: object) -> None:
    text = data.get("text/plain", "") if isinstance(data, dict) else data
    lines = str(text).splitlines(keepends=True)[max(0, start) :]
    body = "".join(lines)
    sys.stdout.write(body if body.endswith("\n") or not body else body + "\n")
    sys.stdout.flush()


def load_ipython_extension(shell: InteractiveShell) -> None:
    shell.set_hook("show_in_pager", _print, _BEFORE_PAYLOAD)
