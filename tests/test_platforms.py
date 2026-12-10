"""平台：每个平台的那一份跟上原文的接口，核心代码不用只有某个平台才有的接口。

见 :ref:`译本跟上原文：类型检查按平台各跑一遍`。
按 Linux 查的那一遍是门禁的类型检查车道（pyproject 的 ``pythonPlatform``）；这里按别的平台各跑一遍 basedpyright。选择处的
``here: 接口 = native`` 让漏了接口里一项的那一份当场报错，核心代码用了那个平台没有的接口也报错。
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "src/loommux"

# 平台 -> 按它查时不看的路径（相对 src/loommux）：别的平台的那一份按这个平台查，用到的接口本来就不在。
_ELSEWHERE = {
    "Darwin": (
        "platforms/linux",
        "platforms/windows",
        # kernel 一侧还没有 macOS 的译本（loommux#029 的下一包），那边的选择处没有 darwin 一支：补上以后去掉这两项。
        "in_kernel",
        "platforms/in_kernel.py",
    ),
}


@pytest.mark.integration
@pytest.mark.parametrize("platform", sorted(_ELSEWHERE))
def test_each_translation_keeps_up_with_the_original(platform: str) -> None:
    files = [
        str(path) for path in sorted(PACKAGE.rglob("*.py")) if not path.relative_to(PACKAGE).as_posix().startswith(_ELSEWHERE[platform])
    ]
    command = [str(Path(sys.executable).with_name("basedpyright")), "--pythonplatform", platform, *files]
    done = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stdout + done.stderr
