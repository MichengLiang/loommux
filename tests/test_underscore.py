"""kernel 里：不进历史的执行只显示值，不记下它（:ref:`看一眼：不走格子的一扇门`）。

用真的 IPython shell：``_`` 停住、``Out[n]`` 被改这两样都出在 displayhook 自己的账上（loommux#027），替身里没有那本账。

证明的规格：:ref:`kernel 进程 <loommux 规格::kernel 进程>`。
"""

import threading
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from IPython.core.interactiveshell import InteractiveShell
from traitlets.config import Config

from loommux.in_kernel import underscore


@pytest.fixture
def shell(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> InteractiveShell:
    """一个装上扩展的 shell。它把 user_module 登记进 sys.modules：另起名字，不顶掉 pytest 的 ``__main__``，测试完摘掉。"""

    module = ModuleType("loommux_test_shell")
    monkeypatch.setitem(__import__("sys").modules, module.__name__, module)
    made = InteractiveShell(ipython_dir=str(tmp_path), user_module=module, config=Config({"HistoryManager": {"enabled": False}}))
    underscore.load_ipython_extension(made)
    return made


def cell(shell: InteractiveShell, source: str) -> None:
    assert shell.run_cell(source, store_history=True).success, source


def look(shell: InteractiveShell, source: str) -> None:
    shell.run_cell(source, store_history=False)


def underscores(shell: InteractiveShell) -> list[Any]:
    return [shell.user_ns[name] for name in ("_", "__", "___")]


def test_a_look_shows_its_value_and_records_it_nowhere(shell: InteractiveShell, capsys: pytest.CaptureFixture[str]) -> None:
    cell(shell, "'cell'")
    capsys.readouterr()
    look(shell, "'glance'")
    assert "'glance'" in capsys.readouterr().out
    assert underscores(shell) == ["cell", "", ""]
    # 一眼不推进执行计数，displayhook 眼里它就是上一格：记下来的话，改的是上一格的。
    assert (shell.user_ns["Out"], shell.user_ns["_1"]) == ({1: "cell"}, "cell")
    assert shell.history_manager is not None
    assert shell.history_manager.output_hist_reprs == {1: "'cell'"}


def test_cells_after_a_look_go_on_moving_the_underscores(shell: InteractiveShell) -> None:
    cell(shell, "'first'")
    look(shell, "'glance'")
    cell(shell, "'second'")
    assert underscores(shell) == ["second", "first", ""]
    look(shell, "'glance'")
    cell(shell, "'third'")
    assert underscores(shell) == ["third", "second", "first"]


def test_a_look_that_fails_leaves_the_next_cell_recorded(shell: InteractiveShell) -> None:
    look(shell, "1 / 0")
    look(shell, "not python")
    cell(shell, "'cell'")
    assert underscores(shell) == ["cell", "", ""]


def test_an_underscore_the_user_assigned_is_kept(shell: InteractiveShell) -> None:
    cell(shell, "_ = 'mine'")
    look(shell, "'glance'")
    cell(shell, "'cell'")
    assert shell.user_ns["_"] == "mine"


def test_an_underscore_assigned_in_a_look_is_the_users_own(shell: InteractiveShell) -> None:
    look(shell, "_ = 'mine'")
    assert shell.user_ns["_"] == "mine"


def test_a_cell_that_runs_during_a_look_is_recorded(shell: InteractiveShell) -> None:
    looking, finished = threading.Event(), threading.Event()
    shell.push({"looking": looking, "finished": finished}, interactive=False)
    other = threading.Thread(target=look, args=(shell, "looking.set(); finished.wait(10)\n'glance'"))
    other.start()
    assert looking.wait(10)
    cell(shell, "'foreground'")
    finished.set()
    other.join(10)
    assert not other.is_alive()
    assert underscores(shell) == ["foreground", "", ""]
    assert shell.user_ns["Out"] == {1: "foreground"}


def test_a_cell_that_starts_before_a_look_and_ends_inside_it_is_recorded(shell: InteractiveShell) -> None:
    # 前台先开始、先结束，一眼夹在中间：两边共用一本账，前台收尾时看到的就是那一眼的。
    running, looking, ended = threading.Event(), threading.Event(), threading.Event()
    shell.push({"running": running, "looking": looking, "ended": ended}, interactive=False)

    def glance() -> None:
        assert running.wait(10)
        look(shell, "looking.set(); ended.wait(10)\n'glance'")

    other = threading.Thread(target=glance)
    other.start()
    cell(shell, "running.set(); looking.wait(10)\n'foreground'")
    ended.set()
    other.join(10)
    assert not other.is_alive()
    assert underscores(shell) == ["foreground", "", ""]
    assert shell.user_ns["Out"] == {1: "foreground"}


@pytest.mark.parametrize("inner", ["'inner'", "   "], ids=["a cell", "a blank one"])
def test_a_look_stays_unrecorded_after_running_another_cell_inside(shell: InteractiveShell, inner: str) -> None:
    # 空白的一次只触发 post_run_cell，不触发 pre_run_cell：不能把外面那一眼的记号带走。
    shell.push({"shell": shell}, interactive=False)
    look(shell, f"shell.run_cell({inner!r}, store_history=True);\n'outer'")
    assert "outer" not in [*underscores(shell), *shell.user_ns["Out"].values()]
