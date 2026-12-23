"""项目根与源码在哪里，以及一份改得动的源码。

只在这里数一次层数：测试文件自己从 ``__file__`` 往上数，挪一次目录就全错（:ref:`共用的夹具`）。
"""

import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "src" / "loommux"


def copied(directory: Path) -> Path:
    """``directory`` 里一份改得动的 ``loommux`` 包。要改“源码”的测试改它，不碰真的 ``src``：让守护者认它，换掉 ``code.PACKAGE``。"""

    package = directory / "loommux"
    shutil.copytree(SOURCE, package, ignore=shutil.ignore_patterns("web", "browser", "__pycache__"))
    return package
