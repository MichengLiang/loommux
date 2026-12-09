"""kernel 里：中断落在开头的钩子里也结束这一格，作为 IPython 扩展加载（``--ext loommux.in_kernel.interrupt``）。

IPython 在执行正文之前依次触发 ``pre_execute`` 与 ``pre_run_cell`` 的回调；这时 ipykernel 已经换上中断处理，守护者也已经看到
``execute_input``。``EventManager.trigger`` 把回调里的 ``KeyboardInterrupt`` 当成回调出了错：打一段回溯，接着跑正文
（loommux#025）。这里在主线程上接管这两个事件的触发，接住回调里的中断、记一笔；执行正文之前的 AST 变换看到这一笔，把
正文换成一句 ``raise KeyboardInterrupt``，这一格像中断落在第一行那样结束。回调本身照旧被打断：一个慢的钩子拖不住中断。
见 :ref:`落在开头钩子里的中断`。

它与 :mod:`loommux.in_kernel.wakeup` 各等各的上游：上游 https://github.com/ipython/ipython/issues/15502 让开头钩子里的中断结束
这一格以后，这个扩展连同它的 ``--ext`` 删掉（:mod:`loommux.in_kernel.reply` 用到的 ``BEFORE_BODY`` 挪过去）。
"""

from __future__ import annotations

import ast
import threading
from typing import TYPE_CHECKING

from loommux.contract import callbacks

if TYPE_CHECKING:
    from collections.abc import Callable

    from IPython.core.events import EventManager
    from IPython.core.interactiveshell import InteractiveShell

_OPENING = ("pre_execute", "pre_run_cell")
BEFORE_BODY = "中断落在正文执行之前，这一格的代码一行也没有执行"


class _Pending:
    """主线程上这一格的开头回调里来过一次中断。只有主线程读写它：看一眼在子壳的线程里，不碰。"""

    def __init__(self) -> None:
        self.interrupted = False


class _Opening:
    """包在 ``events.trigger`` 外面的一层：主线程上的开头事件由它触发，别的交给前一层。"""

    def __init__(self, events: EventManager, pending: _Pending) -> None:
        self._events = events
        # 包住实例上已有的 trigger，不是类上的：figures 已经包在那里（按线程分 post_execute），别的事件与线程要经过它。
        self._trigger: Callable[..., None] = events.trigger
        self._pending = pending

    def __call__(self, event: str, *args: object, **kwargs: object) -> None:
        if event not in _OPENING or threading.current_thread() is not threading.main_thread():
            self._trigger(event, *args, **kwargs)
            return
        if event == "pre_execute":
            # 每一格从这里开始：语法错误的格子走不到闸门，它留下的一笔不能落到这一格头上。
            self._pending.interrupted = False
        # 照 IPython 的 EventManager.trigger 依次调一份拷贝；被中断打断的回调停在那里，接着调下一个，开头与收尾的钩子照旧成对。
        for callback in self._events.callbacks[event][:]:
            self._call(callback, event, args, kwargs)

    def _call(self, callback: Callable[..., object], event: str, args: tuple[object, ...], kwargs: dict[str, object]) -> None:
        try:
            callback(*args, **kwargs)
        except KeyboardInterrupt:
            self._pending.interrupted = True
        except Exception:  # noqa: BLE001 - 回溯照 IPython 报进格子的输出，那是使用者的回调
            callbacks.report(self._events, callback, event, args, kwargs)


class _Gate(ast.NodeTransformer):
    """加载时放在 ``shell.ast_transformers`` 末尾的一道：记过一笔就把正文换成一句 ``raise``。

    之后别人再加的变换排在它后面，照样执行：正文已经只剩那一句 ``raise``，它们改不出一个会执行正文的格子。

    不抛异常：变换里抛出 ``InputRejected`` 以外的异常，IPython 会把这个变换摘掉；``InputRejected`` 的错误名又不是 ``KeyboardInterrupt``。
    """

    def __init__(self, pending: _Pending) -> None:
        super().__init__()
        self._pending = pending

    def visit_Module(self, node: ast.Module) -> ast.Module:  # noqa: N802 - NodeTransformer 按节点类名分派
        if threading.current_thread() is not threading.main_thread() or not self._pending.interrupted:
            return node
        self._pending.interrupted = False
        raising = ast.Raise(exc=ast.Call(ast.Name("KeyboardInterrupt", ast.Load()), [ast.Constant(BEFORE_BODY)], []), cause=None)
        if node.body:
            ast.copy_location(raising, node.body[0])
        node.body = [ast.fix_missing_locations(raising)]
        return node


def load_ipython_extension(shell: InteractiveShell) -> None:
    pending = _Pending()
    shell.events.trigger = _Opening(shell.events, pending)  # pyright: ignore[reportAttributeAccessIssue] -- 包住实例上的方法
    shell.ast_transformers.append(_Gate(pending))
