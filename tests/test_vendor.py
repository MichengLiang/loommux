"""运行时副本（``vendor/``）：与账本逐一相符，副本之间的导入落在副本里，git 不忽略其中任何一个文件。

见 :ref:`核对：离线的那一半进门禁`。核对住在 ``scripts/vendor.py``（CI 与公开仓库里也照它跑），这里在门禁里跑它，并在一份很小的
假副本上确认它真会报：核对空转时一样是零个问题。
"""

from __future__ import annotations

import hashlib
import json
import runpy
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
VENDOR = runpy.run_path(str(ROOT / "scripts/vendor.py"))


# 估一秒半：八百个副本逐个算哈希，Python 的再解析一遍导入，都是计算。
@pytest.mark.fail_slow("6s")
def test_the_copies_are_what_the_ledger_says() -> None:
    assert VENDOR["check"]() == []


@pytest.mark.integration
def test_git_ignores_none_of_the_copies() -> None:
    # .gitignore 里不带前导斜杠的规则（dist/、tmp/）也盖住副本里同名的目录：工作台里文件在、账本相符，提交里却没有它们。
    # 只问账本里的副本：别的文件（例如 __pycache__）不在账本里，由上一条的 check 报。
    ignored = subprocess.run(
        ["git", "-C", str(ROOT), "ls-files", "--others", "--ignored", "--exclude-standard", "-z", "--", "vendor"],
        capture_output=True,
        text=True,
        check=True,
        timeout=30,
    ).stdout
    copies = {f"vendor/{copy['file']}" for copy in json.loads((ROOT / "vendor/vendored.json").read_text(encoding="utf-8"))["copies"]}
    assert [path for path in ignored.split("\0") if path in copies] == []


def test_the_check_reports_a_changed_a_missing_an_extra_copy_and_an_import_left_behind(tmp_path: Path) -> None:
    files = {
        # 子模块、顶层绑定的名字与第三方的导入都算落在副本里；子模块与名字都不是的才报。存根登记的、账本明写不取的子模块不算缺
        # （lazy-loader 的登记，有人访问时才导入）；.py 里导入不取的那一处照报。
        "pkg/__init__.py": b"from pkg import inside\nfrom pkg.inside import present, absent\n",
        "pkg/__init__.pyi": b"from . import demos as demos\nfrom . import inside as inside\n",
        "pkg/inside.py": b"from . import missing\nimport pkg.gone\nimport pkg.demos.tour\nimport json\n\npresent = 1\n",
        "pkg/kept.txt": b"kept\n",
        "pkg/removed.txt": b"removed\n",
    }
    for file, data in files.items():
        (tmp_path / file).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / file).write_bytes(data)
    copies = [{"file": file, "from": f"pkg/src/{file}", "sha256": hashlib.sha256(data).hexdigest()} for file, data in files.items()]
    sources = {"pkg": {"take": [{"from": "pkg/", "to": "pkg/"}], "leave": ["pkg/demos/"]}}
    (tmp_path / "vendored.json").write_text(json.dumps({"sources": sources, "copies": copies}))
    (tmp_path / "pkg/kept.txt").write_bytes(b"changed\n")
    (tmp_path / "pkg/removed.txt").unlink()
    (tmp_path / "pkg/extra.txt").write_bytes(b"extra\n")

    problems = VENDOR["check"](tmp_path)

    assert problems == [
        "vendor/pkg/kept.txt 与 pkg/src/pkg/kept.txt 不再逐字节相同：副本里不改，缺陷回上游修，修好以后再同步",
        "vendor/pkg/removed.txt 不在了，账本说它拷自 pkg/src/pkg/removed.txt",
        "vendor/pkg/extra.txt 不在账本里：副本只由同步写",
        "vendor/pkg/__init__.py:2 导入 pkg.inside.absent，副本里没有",
        "vendor/pkg/inside.py:1 导入 pkg.missing，副本里没有",
        "vendor/pkg/inside.py:2 导入 pkg.gone，副本里没有",
        "vendor/pkg/inside.py:3 导入 pkg.demos.tour，副本里没有",
    ]
