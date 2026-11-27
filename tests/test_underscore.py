"""kernel 里：不进历史的执行不改 ``_``（docs/explanation/design.rst 的“看一眼”）。用一个只有命名空间与事件的 shell 替身。"""

import threading
from types import SimpleNamespace
from typing import Any

from kernel_wait import underscore


class Shell:
    def __init__(self) -> None:
        self.user_ns: dict[str, Any] = {"_": "previous", "__": "older", "___": "oldest"}
        self.callbacks: dict[str, Any] = {}
        self.events = SimpleNamespace(register=self.callbacks.__setitem__)

    def run(self, value: object, *, store_history: bool, between: Any = None) -> None:
        """照 IPython 的次序：pre_run_cell，displayhook 把值设成 _，（别处的事），post_run_cell。"""
        self.callbacks["pre_run_cell"](SimpleNamespace(store_history=store_history))
        self.user_ns["___"], self.user_ns["__"], self.user_ns["_"] = self.user_ns["__"], self.user_ns["_"], value
        if between is not None:
            between()
        self.callbacks["post_run_cell"](SimpleNamespace(result=value))


def loaded() -> Shell:
    shell = Shell()
    underscore.load_ipython_extension(shell)
    return shell


def test_a_look_puts_the_underscores_back() -> None:
    shell = loaded()
    shell.run(42, store_history=False)
    assert [shell.user_ns[name] for name in ("_", "__", "___")] == ["previous", "older", "oldest"]


def test_a_cell_keeps_what_the_displayhook_set() -> None:
    shell = loaded()
    shell.run(42, store_history=True)
    assert shell.user_ns["_"] == 42


def test_a_foreground_result_that_lands_during_the_look_is_kept() -> None:
    shell = loaded()

    def foreground_finishes() -> None:
        shell.user_ns["_"] = "foreground"

    shell.run(42, store_history=False, between=foreground_finishes)
    assert shell.user_ns["_"] == "foreground"


def test_looks_and_cells_on_different_threads_are_remembered_apart() -> None:
    shell = loaded()
    shell.callbacks["pre_run_cell"](SimpleNamespace(store_history=False))
    other = threading.Thread(target=shell.run, args=(7,), kwargs={"store_history": True})
    other.start()
    other.join()
    assert shell.user_ns["_"] == 7
