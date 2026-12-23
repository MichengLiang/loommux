"""kernel 用哪一份代码：守护者启动时留下的那一份；源码树后来怎样变都不影响它，说一声才换；kernel 派生的进程照旧读源码树。

设计见 :ref:`kernel 用哪一份代码：与守护者同一份，换新的要说一声`。要改“源码”的测试改的是一份拷贝，不碰真的 ``src``。守护者被 SIGKILL 以后那一份不留在
临时目录里，由 ``tests/platforms`` 里杀守护进程的两条看着。

证明的规格：:ref:`kernel 进程 <loommux 规格::kernel 进程>`、:ref:`loommux 规格::对象 daemon`。
"""

from __future__ import annotations

import contextlib
import json
import logging
import shutil
import subprocess
from importlib.metadata import version
from pathlib import Path
from typing import Any

import anyio
import procfs
import pytest
from becoming import becomes
from cells import ran
from hypermorph import ObjectHandle
from keepers import DaemonFactory
from logbook import written
from project import SOURCE

import loommux
from loommux.contract.refusals import BrokenCodeError, KeeperOutdatedError
from loommux.keeper import code, process
from loommux.keeper.process import KernelProcess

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


@pytest.fixture
def source(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """守护者以为自己导入的那一份：改得动的一份拷贝。"""

    package = _package(tmp_path / "src")
    monkeypatch.setattr(code, "PACKAGE", package)
    return package


def _append(path: Path, text: str) -> None:
    path.write_text(f"{path.read_text(encoding='utf-8')}\n{text}\n", encoding="utf-8")


async def _restarted(kernel: ObjectHandle[Any]) -> None:
    await kernel.restart()
    await becomes(kernel, lambda state: state["launch"] == 2 and loommux.is_idle(state))


# 换上的那一份里，扩展多了一个、另一个换了地方：清单与模块一起换，才加载得上。
_ADDED = """
def load_ipython_extension(shell):
    shell.push({"added": "new"})
"""


# 估四秒：拉起四次，另试开一台，源码没有 .pyc，头一次另要编译。
async def test_refreshing_gives_the_new_kernel_side_to_new_and_restarted_kernels_only(
    daemon: DaemonFactory, source: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    async with daemon() as hosted:
        running, restarted = await hosted.kernel("在跑"), await hosted.kernel("重启")
        handle = await hosted.client.get("daemon")
        before = (await handle.snapshot())["code"]
        (source / "in_kernel" / "added.py").write_text(_ADDED)
        (source / "in_kernel" / "quiet.py").rename(source / "in_kernel" / "hush.py")
        launcher = source / "in_kernel" / "launch.py"
        launcher.write_text(
            launcher.read_text().replace('"loommux.in_kernel.quiet",', '"loommux.in_kernel.hush", "loommux.in_kernel.added",')
        )
        _append(source / "observer" / "page.py", "STAMP = 'new'")

        said = await handle.refresh_code()
        assert said.startswith(f"{before}；in_kernel 换于 ") and (await handle.snapshot())["code"] == said
        await _restarted(restarted)
        for kernel in (restarted, await hosted.kernel("新开")):
            told = await ran(
                kernel, "import loommux.in_kernel.hush\nimport loommux.observer.page as page\nprint(added, hasattr(page, 'STAMP'))"
            )
            # 观察者不在换上的那一半里：它仍与守护者同一时刻。
            assert told.output == "new False\n"
        # 正在跑的不动，它还没导入的也仍出自自己那一份。
        told = await ran(running, "import importlib.util as u\nprint('added' in globals(), u.find_spec('loommux.in_kernel.hush'))")
        assert told.output == "False None\n"
        assert [fields for event, fields in written(caplog) if event == "code.refreshed"] == [{"code": said}]
    # 试开的那一生不是谁的 kernel，收掉它不记：每一条都说得出是哪台。
    assert sorted(fields.get("kernel", "没有号") for event, fields in written(caplog) if event == "kernel.ended") == ["1", "2", "2", "3"]


async def test_refreshing_with_nothing_changed_does_nothing(daemon: DaemonFactory, source: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    async with daemon() as hosted:
        handle = await hosted.client.get("daemon")
        before = (await handle.snapshot())["code"]
        # 守护者自己那一侧、页面的改动，都不是 kernel 用的。
        _append(source / "keeper" / "board.py", "CHANGED = True")
        monkeypatch.setattr(code, "_composed", lambda *_: pytest.fail("没有东西要换"))
        assert await handle.refresh_code() == before


@pytest.mark.parametrize(
    ("name", "text", "said"),
    [
        # 扩展抛了异常：平时 IPython 报一句就接着加载下一个，那一样能力悄悄没有了。
        ("watches.py", "def load_ipython_extension(shell):\n    raise LookupError('坏了')", "LookupError: 坏了"),
        ("watches.py", "def (", "SyntaxError: invalid syntax"),
        ("launch.py", "raise SystemExit('入口坏了')", "入口坏了"),
    ],
)
async def test_a_kernel_side_that_does_not_come_up_is_refused_and_the_old_one_stays(
    daemon: DaemonFactory, source: Path, caplog: pytest.LogCaptureFixture, name: str, text: str, said: str
) -> None:
    caplog.set_level(logging.INFO)
    async with daemon() as hosted:
        handle = await hosted.client.get("daemon")
        before = (await handle.snapshot())["code"]
        (source / "in_kernel" / name).write_text(text)
        with pytest.raises(BrokenCodeError, match=said):
            await handle.refresh_code()
        assert (await handle.snapshot())["code"] == before
        kernel = await hosted.kernel()
        kept = Path((await ran(kernel, "import loommux; print(type(watches).__name__, loommux.__file__)")).output.split()[1])
        # 没换成的那一份与试开的那一生，什么都不留。
        assert [path.name for path in kept.parents[2].iterdir()] == ["1"]
        assert len(list(kept.parents[3].iterdir())) == 2
        (refused,) = [fields for event, fields in written(caplog) if event == "code.refresh_refused"]
        assert refused["reason"] == "broken" and said in refused["said"]


async def test_a_changed_agreement_is_refused_and_names_the_file(daemon: DaemonFactory, source: Path) -> None:
    async with daemon() as hosted:
        handle = await hosted.client.get("daemon")
        _append(source / "contract" / "names.py", "CHANGED = True")
        with pytest.raises(KeeperOutdatedError, match=r"^contract/names\.py 与守护者启动时的不同.*要重启守护者$"):
            await handle.refresh_code()
        # 只有约定变了、in_kernel 没变时同样说出来：交回原来那一句，读的人会以为换好了。
        _append(source / "in_kernel" / "watches.py", "CHANGED = True")
        with pytest.raises(KeeperOutdatedError):
            await handle.refresh_code()


@pytest.fixture
def hanging(source: Path, monkeypatch: pytest.MonkeyPatch) -> list[int]:
    """试开的那一台起来以后一直说不出就绪；交回它们的进程号。"""

    pids: list[int] = []
    real = KernelProcess._ready

    async def never(trial: KernelProcess) -> None:
        await real(trial)
        pids.append(trial.pid)
        await anyio.sleep_forever()

    monkeypatch.setattr(KernelProcess, "_ready", never)
    monkeypatch.setattr(process, "TRIAL_SECONDS", 2)
    # 守护者启动时留下的与盘上的是同一份：不当作没有变化，去试开。
    monkeypatch.setattr(code, "_same", lambda *_: False)
    # 标准错误里另有一句不相干的：它不是没起来的原因。
    launcher = source / "in_kernel" / "launch.py"
    launcher.write_text(
        launcher.read_text().replace("def main() -> None:\n", "def main() -> None:\n    print('不相干的警告', file=sys.stderr)\n")
    )
    return pids


async def test_a_trial_that_never_gets_ready_is_given_up_within_its_bound(daemon: DaemonFactory, hanging: list[int]) -> None:
    async with daemon() as hosted:
        handle = await hosted.client.get("daemon")
        with pytest.raises(BrokenCodeError, match="没有换：2 秒里没有就绪；它在标准错误里的最后一行：不相干的警告$"):
            await handle.refresh_code()
        assert len(hanging) == 1 and not await anyio.Path(f"/proc/{hanging[0]}").exists()


async def test_a_daemon_that_leaves_during_the_trial_takes_it_along(daemon: DaemonFactory, hanging: list[int]) -> None:
    async with anyio.create_task_group() as tasks:
        async with daemon() as hosted:
            tasks.start_soon(_ignoring_refusal, await hosted.client.get("daemon"))
            await procfs.until(lambda: bool(hanging))
        assert not await anyio.Path(f"/proc/{hanging[0]}").exists()


async def _ignoring_refusal(handle: ObjectHandle[Any]) -> None:
    # 守护者走了，等着的一方收到什么由 SDK 定。
    with contextlib.suppress(Exception):
        await handle.refresh_code()


@pytest.mark.integration
@pytest.mark.parametrize(
    ("name", "changed"),
    [
        ("contract/names.py", True),
        ("contract/new.py", True),
        ("platforms/linux/in_kernel.py", True),
        ("platforms/systemd_scope/warden.py", True),
        # 守护者那一侧的，kernel 里不认识。
        ("platforms/keeper.py", False),
        ("platforms/linux/keeper.py", False),
        ("keeper/process.py", False),
        ("observer/page.py", False),
        ("in_kernel/watches.py", False),
    ],
)
def test_only_what_the_kernel_side_stands_on_counts_as_the_agreement(source: Path, name: str, changed: bool) -> None:
    path = source / name
    path.write_text(f"{path.read_text() if path.exists() else ''}\nCHANGED = True\n")
    assert code._changed(SOURCE, source) == ([name] if changed else [])


@pytest.mark.integration
def test_words_are_not_the_agreement(source: Path) -> None:
    names = source / "contract" / "names.py"
    whole = names.read_text()
    # 模块的说明、函数的说明、属性下面的说明与注释。
    names.write_text(f'# 换了注释\n{whole.replace('"""', '"""改过，', 1)}\n"""属性下面的说明。"""\n')
    assert code._changed(SOURCE, source) == []


@pytest.mark.integration
def test_public_names_taken_from_the_kernel_side_are_part_of_the_agreement(source: Path) -> None:
    stub = source / "__init__.pyi"
    whole = stub.read_text()
    stub.write_text(f"{whole}from .observer.page import other as other\n")
    assert code._changed(SOURCE, source) == []
    stub.write_text(whole.replace(".in_kernel.sideband import notify", ".in_kernel.elsewhere import notify"))
    assert code._changed(SOURCE, source) == ["__init__.pyi"]


@pytest.mark.integration
def test_an_agreement_half_written_is_not_called_changed(source: Path) -> None:
    (source / "contract" / "names.py").write_text("def half(\n")
    with pytest.raises(BrokenCodeError, match=r"contract/names\.py 此刻不成语法"):
        code._changed(SOURCE, source)
