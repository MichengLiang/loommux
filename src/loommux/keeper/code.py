"""kernel 用哪一份代码：守护者启动时把 ``loommux`` 留一份在自己的临时目录里，每一生都从它起。

守护者的模块启动时读进内存，此后不变；kernel 是新进程，从盘上现导入。不留一份，源码树一改，两边就是不同时刻的代码（loommux#061）。
见 :ref:`kernel 用哪一份代码：与守护者同一份，换新的要说一声`。
"""

from __future__ import annotations

import contextlib
import shutil
import subprocess
from dataclasses import dataclass
from importlib.metadata import version
from pathlib import Path

import anyio

# 守护者自己导入的那一份：盘上的包目录。
PACKAGE = Path(__file__).resolve().parents[1]

# 留下的几份都在守护者临时目录的这一个子目录里。守夜人（platforms 下的 warden.py）不导入 loommux，认的是同一个名字，那边各写着一遍。
PLACE = "code"

# 问 git 只为给人看；它卡住时不拖住守护者。
_GIT_SECONDS = 5


@dataclass
class Code:
    """此后拉起的每一生用的那一份 ``loommux``，与给人看的一句话。"""

    package: Path
    said: str

    @property
    def launcher(self) -> Path:
        """拉起一生时交给解释器的脚本。"""

        return self.package / "in_kernel" / "launch.py"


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
    return Code(kept, _described(package))


def _copy(source: str, target: str) -> None:
    # 列出目录到拷它之间不见了的，是别的进程写到一半的临时文件（Python 写 .pyc、编辑器存盘都先写临时文件再改名）：它不是代码。
    with contextlib.suppress(FileNotFoundError):
        shutil.copy2(source, target)


def _described(package: Path) -> str:
    """给人看的一句：版本；盘上有 git 跟踪着这个包时，再加最近一次动到它的提交，与有没有没提交的改动。"""

    said = version("loommux")
    # 先问跟不跟踪，只查索引：装在别人仓库的 .venv 里时，照路径翻历史要翻完整个仓库。
    if not _git(package, "ls-files", "--", "__init__.py"):
        return said
    said += f" · {_git(package, 'log', '-1', '--format=%h', '--', '.')}"
    return f"{said}，有没提交的改动" if _git(package, "status", "--porcelain", "--", ".") else said


def _git(package: Path, *arguments: str) -> str:
    """一条 git 命令的输出；没有 git、不在仓库里、问不出来，都是空的。"""

    try:
        done = subprocess.run(["git", *arguments], cwd=package, capture_output=True, text=True, check=False, timeout=_GIT_SECONDS)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return done.stdout.strip()
