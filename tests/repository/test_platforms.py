"""平台：每个平台的那一份跟上原文的接口，核心代码不用只有某个平台才有的接口。

见 :ref:`译本跟上原文：类型检查按平台各跑一遍`。
按 Linux 查的那一遍是门禁的类型检查车道（pyproject 的 ``pythonPlatform``）；这里按别的平台各跑一遍 basedpyright。选择处的
``here: 接口 = native`` 让漏了接口里一项的那一份当场报错，核心代码用了那个平台没有的接口也报错。
"""

from __future__ import annotations

import json
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest
from project import ROOT, SOURCE

# 平台 -> 按它查时不看的路径（相对 src/loommux）：别的操作系统的设施、这个操作系统容不下的边界，按这个平台查，用到的接口本来就不在。
_ELSEWHERE = {
    "Darwin": ("platforms/linux", "platforms/windows", "platforms/systemd_scope", "platforms/job_object", "platforms/process_tree/linux"),
    "Windows": ("platforms/linux", "platforms/macos", "platforms/systemd_scope", "platforms/process_tree"),
}
# 平台 -> 它自己的测试（只在那个平台上跑）：在 Linux 上至少按那个平台查一遍。Windows 只留了口，还没有。
_OWN_TESTS = {"Darwin": ROOT / "tests/platforms/macos"}


@pytest.mark.integration
@pytest.mark.parametrize("platform", sorted(_ELSEWHERE))
def test_each_translation_keeps_up_with_the_original(platform: str, tmp_path: Path) -> None:
    files = [str(path) for path in sorted(SOURCE.rglob("*.py")) if not path.relative_to(SOURCE).as_posix().startswith(_ELSEWHERE[platform])]
    own = [_OWN_TESTS[platform]] if platform in _OWN_TESTS else []
    files += [str(path) for directory in own for path in sorted(directory.glob("*.py"))]
    # 设置照 pyproject 的那一份，只换平台与文件。不能在项目里直接点名文件：落在它 exclude 里的文件点名了也不查（basedpyright 1.40.2
    # 实测，“No source files found”），那个平台的那一份与测试正被它排除。
    settings = tomllib.loads((ROOT / "pyproject.toml").read_text())["tool"]["basedpyright"]
    config = tmp_path / "pyrightconfig.json"
    # 那个平台自己的测试导入同目录的模块（它的 pytest.ini 写着 pythonpath = .）。
    extra = [str(directory) for directory in own]
    config.write_text(json.dumps({**settings, "pythonPlatform": platform, "include": files, "exclude": [], "extraPaths": extra}))
    command = [
        str(Path(sys.executable).with_name("basedpyright")),
        "--project",
        str(config),
        "--pythonpath",
        sys.executable,
        "--outputjson",
    ]
    done = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, timeout=60)
    report = json.loads(done.stdout)
    assert done.returncode == 0, [
        (item["file"], item["range"]["start"]["line"] + 1, item["message"]) for item in report["generalDiagnostics"]
    ]
    # 一份都没查也是 0 错：数一数查了的。
    assert report["summary"]["filesAnalyzed"] == len(files)


def test_what_linux_does_not_type_check_it_does_not_measure_either() -> None:
    # Linux 上跑不到的那几份（别的操作系统的设施、Linux 容不下的边界）在两处排除：类型检查与覆盖率。少排一处，Linux 的覆盖率就被跑不到的代码拉下来
    # （2026-12-17 搬家以后就是这样掉到 93%）；多排一处，Linux 上的代码就不受检。两份要说的是同一件事。
    settings = tomllib.loads((ROOT / "pyproject.toml").read_text())["tool"]
    unchecked = {path.removeprefix("src/") for path in settings["basedpyright"]["exclude"] if path.startswith("src/loommux/platforms/")}
    unmeasured = {path.removeprefix("*/src/").removesuffix("/*") for path in settings["coverage"]["run"]["omit"]}
    assert unchecked and unchecked == unmeasured, (unchecked, unmeasured)
