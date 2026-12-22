"""kernel 用哪一份代码：守护者启动时把 ``loommux`` 留一份在自己的临时目录里，每一生都从它起；要换新的，说一声。

守护者的模块启动时读进内存，此后不变；kernel 是新进程，从盘上现导入。不留一份，源码树一改，两边就是不同时刻的代码（loommux#061）。
见 :ref:`kernel 用哪一份代码：与守护者同一份，换新的要说一声`。
"""

from __future__ import annotations

import ast
import contextlib
import shutil
import subprocess
import time
from collections.abc import Awaitable, Callable, Iterator
from functools import partial
from importlib.metadata import version
from pathlib import Path

import anyio

from loommux.contract.refusals import BrokenCodeError, KeeperOutdatedError

# 守护者自己导入的那一份：盘上的包目录。
PACKAGE = Path(__file__).resolve().parents[1]

# 留下的几份都在守护者临时目录的这一个子目录里。守夜人（platforms 下的 warden.py）不导入 loommux，认的是同一个名字，那边各写着一遍。
PLACE = "code"

# 换得上的只有它：只在 kernel 里跑的那一半。
_KERNEL_SIDE = "in_kernel"

# 问 git 只为给人看；它卡住时不拖住守护者。
_GIT_SECONDS = 5


class Code:
    """此后拉起的每一生用的那一份 ``loommux``，与给人看的一句话。"""

    def __init__(self, package: Path, said: str, source: Path | None = None) -> None:
        self.package = package
        self.said = said
        # 换新的时照它们拼：盘上的原件，守护者启动时的那一份，与说它的那一句。
        self._source = package if source is None else source
        self._first = package
        self._first_said = said
        self._number = 1

    @property
    def launcher(self) -> Path:
        """拉起一生时交给解释器的脚本。"""

        return self.package / _KERNEL_SIDE / "launch.py"

    async def refresh(self, holds: Callable[[Path], Awaitable[None]]) -> str:
        """换上此刻盘上的 ``in_kernel``，交回此后的 ``said``；与正用着的一字不差时不换，``said`` 照旧。

        :param holds: 拿新的一份（包的目录）试开一台；起不来就抛。
        :raises KeeperOutdatedError: 守护者与 kernel 照同一份说话的约定变了，要重启守护者。
        :raises BrokenCodeError: 此刻盘上的读不成语法树，或 ``holds`` 说它起不来。
        """

        if changed := await anyio.to_thread.run_sync(_changed, self._first, self._source):
            raise KeeperOutdatedError(
                f"{'、'.join(changed)} 与守护者启动时的不同：这是守护者与 kernel 照同一份说话的约定，只换 kernel 这一边就对不上，要重启守护者"
            )
        if await anyio.to_thread.run_sync(_same, self.package / _KERNEL_SIDE, self._source / _KERNEL_SIDE):
            return self.said
        self._number += 1
        place = self._first.parents[1] / str(self._number)
        try:
            package = await anyio.to_thread.run_sync(_composed, place, self._first, self._source)
            await holds(package)
            replaced = await anyio.to_thread.run_sync(_commit, self._source / _KERNEL_SIDE)
        except BaseException:
            with anyio.CancelScope(shield=True):
                await anyio.to_thread.run_sync(partial(shutil.rmtree, place, ignore_errors=True))
            raise
        self.package = package
        self.said = f"{self._first_said}；{_KERNEL_SIDE} 换于 {time.strftime('%m-%d %H:%M:%S')}{f' · {replaced}' if replaced else ''}"
        return self.said


async def keep(directory: Path, package: Path | None = None) -> Code:
    """把 ``package``（不给时是守护者自己导入的那一份）拷进守护者的临时目录 ``directory``，交回它。"""

    return await anyio.to_thread.run_sync(_keep, directory, PACKAGE if package is None else package)


def _keep(directory: Path, package: Path) -> Code:
    kept = directory / PLACE / "1" / "loommux"

    # 页面工程不拷；构建好的页面留一个链接：在 kernel 里托管守护者的人，门从这一份里找它。
    def pages(place: str, _names: list[str]) -> list[str]:
        return ["web", "browser"] if Path(place) == package else []

    # 连 __pycache__ 与各文件的修改时刻一起拷：.pyc 凭它认源文件，拷过去仍作数，开机不必重新编译。
    shutil.copytree(package, kept, ignore=pages, copy_function=_copy)
    if (package / "browser").is_dir():
        (kept / "browser").symlink_to(package / "browser", target_is_directory=True)
    commit = _commit(package)
    return Code(kept, f"{version('loommux')} · {commit}" if commit else version("loommux"), package)


def _composed(place: Path, first: Path, source: Path) -> Path:
    """拼一份新的：守护者启动时的那一份，``in_kernel`` 换成 ``source`` 此刻的。"""

    package = place / "loommux"

    def kernel_side(directory: str, _names: list[str]) -> list[str]:
        return [_KERNEL_SIDE] if Path(directory) == first else []

    shutil.copytree(first, package, ignore=kernel_side, symlinks=True)
    shutil.copytree(source / _KERNEL_SIDE, package / _KERNEL_SIDE, copy_function=_copy)
    return package


def _copy(source: str, target: str) -> None:
    # 列出目录到拷它之间不见了的，是别的进程写到一半的临时文件（Python 写 .pyc、编辑器存盘都先写临时文件再改名）：它不是代码。
    with contextlib.suppress(FileNotFoundError):
        shutil.copy2(source, target)


def _same(one: Path, other: Path) -> bool:
    """两处的 Python 源码一字不差。"""

    def sources(root: Path) -> dict[Path, bytes]:
        return {path.relative_to(root): path.read_bytes() for path in root.rglob("*.py")}

    return sources(one) == sources(other)


def _changed(first: Path, source: Path) -> list[str]:
    """``in_kernel`` 脚下的各份里，代码与守护者启动时不同的几份；只改说明与注释的不算。"""

    before, now = dict(_footing(first)), dict(_footing(source))
    return sorted(name for name in before.keys() | now.keys() if before.get(name) != now.get(name))


def _footing(package: Path) -> Iterator[tuple[str, str]]:
    """``in_kernel`` 站在上面的：``contract`` 的全部，``platforms`` 里除守护者那一侧以外的，公开名字的目录里取自 ``in_kernel`` 的几行。"""

    for path in sorted([*(package / "contract").rglob("*.py"), *(package / "platforms").rglob("*.py")]):
        # 各平台给守护者用的那一半都叫 keeper.py（docs/explanation/platforms.rst），kernel 里不认识它（import-linter 守着）。
        if path.name != "keeper.py":
            name = str(path.relative_to(package))
            yield name, ast.dump(_without_words(_parsed(path, name)))
    stub = "__init__.pyi"
    names = [
        ast.dump(node)
        for node in _parsed(package / stub, stub).body
        if isinstance(node, ast.ImportFrom) and (node.module or "").split(".")[0] == _KERNEL_SIDE
    ]
    yield stub, "\n".join(names)


def _parsed(path: Path, name: str) -> ast.Module:
    try:
        return ast.parse(path.read_bytes())
    except SyntaxError as error:
        # 多半是正改到一半：还说不出约定变没变。
        raise BrokenCodeError(f"{name} 此刻不成语法，没有换：第 {error.lineno} 行，{error.msg}") from None


def _without_words(tree: ast.Module) -> ast.Module:
    """去掉只写着一个字符串的语句：文档字符串，与属性下面的说明。注释本来就不在语法树里。"""

    for node in ast.walk(tree):
        if isinstance(body := getattr(node, "body", None), list):
            node.body = [  # pyright: ignore[reportAttributeAccessIssue] -- 刚看过它有
                statement
                for statement in body
                if not (
                    isinstance(statement, ast.Expr) and isinstance(statement.value, ast.Constant) and isinstance(statement.value.value, str)
                )
            ]
    return tree


def _commit(directory: Path) -> str:
    """给人看：最近一次动到这个目录的提交，与有没有没提交的改动；没有 git 跟踪着它时是空的。"""

    # 先问跟不跟踪，只查索引：装在别人仓库的 .venv 里时，照路径翻历史要翻完整个仓库。
    if not _git(directory, "ls-files", "--", "__init__.py"):
        return ""
    commit = _git(directory, "log", "-1", "--format=%h", "--", ".")
    return f"{commit}，有没提交的改动" if _git(directory, "status", "--porcelain", "--", ".") else commit


def _git(directory: Path, *arguments: str) -> str:
    """一条 git 命令的输出；没有 git、不在仓库里、问不出来，都是空的。"""

    # --no-optional-locks：status 会顺手改写索引，撞上别人正在做的 git 操作；这里只是问一句，不抢锁。
    command = ["git", "--no-optional-locks", *arguments]
    try:
        done = subprocess.run(command, cwd=directory, capture_output=True, text=True, check=False, timeout=_GIT_SECONDS)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return done.stdout.strip()
