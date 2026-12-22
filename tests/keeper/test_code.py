"""kernel 用哪一份代码：守护者启动时留下的那一份；源码树后来怎样变都不影响它，kernel 派生的进程照旧读源码树。

设计见 :ref:`kernel 用哪一份代码：与守护者同一份，换新的要说一声`。要改“源码”的测试改的是一份拷贝，不碰真的 ``src``。守护者被 SIGKILL 以后那一份不留在
临时目录里，由 ``tests/platforms`` 里杀守护进程的两条看着。

证明的规格：:ref:`kernel 进程 <loommux 规格::kernel 进程>`、:ref:`loommux 规格::对象 daemon`。
"""

from __future__ import annotations

import json
import shutil
import subprocess
from importlib.metadata import version
from pathlib import Path

import pytest
from becoming import becomes
from cells import ran
from keepers import DaemonFactory
from project import SOURCE

import loommux
from loommux.keeper import code

# 开机就导入的一个，与用到才导入的一个。
_EARLY, _LATE = "contract/names.py", "observer/page.py"
_STAMPS = """
import loommux.contract.names, loommux.observer.page
print(loommux.contract.names.STAMP, loommux.observer.page.STAMP)
"""

_WHERE = """
import json, os, subprocess, sys
import loommux.observer.page
child = subprocess.run([sys.executable, "-c", "import loommux; print(loommux.__file__)"], capture_output=True, text=True, check=True)
print(json.dumps({
    "here": [loommux.__file__, loommux.observer.page.__file__],
    "child": child.stdout.strip(),
    "path": sys.path,
    "environment": list(os.environ.values()),
}))
"""


def _package(directory: Path) -> Path:
    """一份改得动的 ``loommux`` 包。"""

    package = directory / "loommux"
    shutil.copytree(SOURCE, package, ignore=shutil.ignore_patterns("web", "browser", "__pycache__"))
    return package


def _stamp(package: Path, word: str) -> None:
    for name in (_EARLY, _LATE):
        original = (SOURCE / name).read_text(encoding="utf-8")
        (package / name).write_text(f"{original}\nSTAMP = {word!r}\n", encoding="utf-8")


# 估三秒：拉起三次，各半秒，源码没有 .pyc，头一次另要编译。
async def test_a_change_in_the_source_reaches_neither_a_new_kernel_nor_a_restarted_one(
    daemon: DaemonFactory, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    package = _package(tmp_path / "src")
    _stamp(package, "old")
    monkeypatch.setattr(code, "PACKAGE", package)
    async with daemon() as hosted:
        _stamp(package, "new")
        first = await hosted.kernel("a")
        assert (await ran(first, _STAMPS)).output == "old old\n"
        await first.restart()
        await becomes(first, lambda state: state["launch"] == 2 and loommux.is_idle(state))
        assert (await ran(first, _STAMPS)).output == "old old\n"
        # 一个扩展的源码没了，也不影响后来拉起的。
        (package / "in_kernel" / "watches.py").unlink()
        second = await hosted.kernel("b")
        assert (await ran(second, "print(type(watches).__name__)")).output == "Watches\n"


@pytest.mark.parametrize("cwd", ["elsewhere", "the source tree"])
async def test_processes_a_kernel_starts_read_the_source_tree(daemon: DaemonFactory, tmp_path: Path, cwd: str) -> None:
    async with daemon() as hosted:
        kernel = await hosted.kernel(cwd=SOURCE.parent if cwd == "the source tree" else tmp_path)
        told = json.loads((await ran(kernel, _WHERE)).output)
    kept = {str(Path(place).parents[depth]) for place, depth in zip(told["here"], (0, 1), strict=True)}
    assert len(kept) == 1 and str(SOURCE) not in kept
    assert told["child"] == str(SOURCE / "__init__.py")
    # 留在这两处，派生的进程就跟着读到旧的一份：改着新代码、测着旧代码，一片绿。
    root = str(Path(kept.pop()).parent)
    assert not [part for part in (*told["path"], *told["environment"]) if root in part]


@pytest.mark.integration
async def test_what_is_said_about_the_copy_names_the_commit_and_uncommitted_changes(tmp_path: Path) -> None:
    package = tmp_path / "src" / "loommux"
    package.mkdir(parents=True)
    (package / "__init__.py").touch()

    async def said(name: str) -> str:
        return (await code.keep(tmp_path / name, package)).said

    def git(*arguments: str) -> str:
        identity = ("-c", "user.name=t", "-c", "user.email=t@example.com")
        return subprocess.run(["git", *identity, *arguments], cwd=tmp_path, capture_output=True, text=True, check=True).stdout.strip()

    git("init")
    # 仓库里，可没有跟踪它：装在别人项目的 .venv 里就是这样。
    assert await said("untracked") == version("loommux")
    git("add", "src")
    git("commit", "-m", "one")
    commit = git("log", "-1", "--format=%h")
    assert await said("clean") == f"{version('loommux')} · {commit}"
    # 仓库别处的改动不算。
    (tmp_path / "elsewhere").touch()
    assert await said("changed elsewhere") == f"{version('loommux')} · {commit}"
    (package / "__init__.py").write_text("changed = True\n")
    assert await said("changed") == f"{version('loommux')} · {commit}，有没提交的改动"


@pytest.mark.integration
async def test_the_copy_keeps_the_bytecode_valid_links_the_page_and_leaves_its_source_behind(tmp_path: Path) -> None:
    package = tmp_path / "src" / "loommux"
    for name in ("in_kernel/__pycache__/launch.cpython-313.pyc", "in_kernel/launch.py", "web/package.json", "browser/index.html"):
        (package / name).parent.mkdir(parents=True, exist_ok=True)
        (package / name).write_text(name)
    kept = await code.keep(tmp_path / "keeper", package)
    assert kept.launcher.read_text() == "in_kernel/launch.py"
    # .pyc 里记着源文件的修改时刻：时刻跟着走，它才作数。
    assert kept.launcher.stat().st_mtime == (package / "in_kernel/launch.py").stat().st_mtime
    assert (kept.package / "in_kernel/__pycache__/launch.cpython-313.pyc").exists()
    assert not (kept.package / "web").exists()
    assert (kept.package / "browser").is_symlink() and (kept.package / "browser/index.html").read_text() == "browser/index.html"
