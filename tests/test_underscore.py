"""kernel 里：不进历史的执行不改 ``_``（:ref:`看一眼：不走格子的一扇门`）。替身只有命名空间、displayhook 与事件。"""

import threading
from types import SimpleNamespace
from typing import Any

from kernel_wait.in_kernel import underscore

# 执行结果里的值：照实的写法是这一次显示的那个值；kernel-wait#008 那种交错里，它被填进了前台的结果，这一眼的是 None。
_SHOWN = object()


class DisplayHook:
    """IPython 的 displayhook 设 ``_`` 的那一步：把旧的往后挤。"""

    def __init__(self, user_ns: dict[str, Any]) -> None:
        self.user_ns = user_ns

    def update_user_ns(self, value: object) -> None:
        self.user_ns["___"], self.user_ns["__"], self.user_ns["_"] = self.user_ns["__"], self.user_ns["_"], value


class Shell:
    def __init__(self) -> None:
        self.user_ns: dict[str, Any] = {"_": "previous", "__": "older", "___": "oldest"}
        self.displayhook = DisplayHook(self.user_ns)
        self.callbacks: dict[str, Any] = {}
        self.events = SimpleNamespace(register=self.callbacks.__setitem__)

    def run(self, value: object, *, store_history: bool, between: Any = None, result: object = _SHOWN) -> None:
        """照 IPython 的次序：pre_run_cell，displayhook 把值设成 _（value 为 None 时最后一行不是表达式，不设），（别处的事），post_run_cell。"""
        self.callbacks["pre_run_cell"](SimpleNamespace(store_history=store_history))
        if value is not None:
            self.displayhook.update_user_ns(value)
        if between is not None:
            between()
        self.callbacks["post_run_cell"](SimpleNamespace(result=value if result is _SHOWN else result))


def loaded() -> Shell:
    shell = Shell()
    underscore.load_ipython_extension(shell)
    return shell


def underscores(shell: Shell) -> list[Any]:
    return [shell.user_ns[name] for name in ("_", "__", "___")]


def test_a_look_puts_the_underscores_back() -> None:
    shell = loaded()
    shell.run(42, store_history=False)
    assert underscores(shell) == ["previous", "older", "oldest"]


def test_a_cell_keeps_what_the_displayhook_set() -> None:
    shell = loaded()
    shell.run(42, store_history=True)
    assert shell.user_ns["_"] == 42


def test_a_foreground_result_that_lands_during_the_look_is_kept() -> None:
    shell = loaded()

    def foreground_finishes() -> None:
        # 前台在主线程上结束，它的 displayhook 设下自己的 _。
        other = threading.Thread(target=shell.displayhook.update_user_ns, args=("foreground",))
        other.start()
        other.join()

    shell.run(42, store_history=False, between=foreground_finishes)
    assert shell.user_ns["_"] == "foreground"


def test_a_look_whose_value_landed_in_the_foreground_result_is_still_put_back() -> None:
    # kernel-wait#008：displayhook 共用的 exec_result 被前台换成了它的，这一眼的值填了过去，这一眼的 result 是 None。
    shell = loaded()
    shell.run(42, store_history=False, result=None)
    assert underscores(shell) == ["previous", "older", "oldest"]


def test_a_look_that_shows_nothing_changes_nothing() -> None:
    shell = loaded()
    shell.run(None, store_history=False)
    assert underscores(shell) == ["previous", "older", "oldest"]


def test_looks_and_cells_on_different_threads_are_remembered_apart() -> None:
    shell = loaded()
    shell.callbacks["pre_run_cell"](SimpleNamespace(store_history=False))
    other = threading.Thread(target=shell.run, args=(7,), kwargs={"store_history": True})
    other.start()
    other.join()
    assert shell.user_ns["_"] == 7
