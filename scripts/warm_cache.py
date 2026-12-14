"""把冒烟要离线用到的东西下载进 uv 缓存：构建后端 hatchling，与 workbench 根 ``uv.lock`` 里 loommux 锁定的第三方依赖。

``tests/journeys/test_wheel.py`` 的冒烟离线建 wheel、离线装进全新的环境，只装锁里的版本：外网不是门禁的输入，门禁的指纹记着
``uv.lock``，不记 uv 缓存里碰巧有哪些版本（Hypermorph 的分发验收也这样做，它的 ``scripts/delivery/warm_cache.py``）。共享环境
``uv sync`` 时下载过的通常都在；缓存被清理或修剪过，或者锁里换了版本、共享环境还没同步时就会缺，冒烟会说出来。缺的时候在项目
目录运行 ``just warm-cache``：它要联网，不进门禁。

导出约束的参数只写在这里，冒烟从这个模块取同一份：备齐的范围就是冒烟安装的范围。
"""

from __future__ import annotations

import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def export_lock_constraints(path: Path) -> Path:
    """把 loommux 的依赖在锁里的版本写成约束文件 ``path``，交回它。

    只含第三方依赖：工作台里的 hypermorph 在依赖组里（``--no-default-groups`` 不要它），loommux 与别的工作区成员不写
    （``--no-emit-workspace``）；发出去的 wheel 带着副本，不向包索引要它们。环境标记照写，装哪些由安装时的平台决定。
    """

    exported = subprocess.run(
        [
            "uv",
            "export",
            "--frozen",
            "--package",
            "loommux",
            "--no-default-groups",
            "--no-emit-workspace",
            "--no-hashes",
            "--no-header",
            "--no-annotate",
            "-o",
            str(path),
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=30,
    )
    if exported.returncode != 0:
        raise RuntimeError(f"uv export 失败：\n{exported.stderr}")
    return path


def main() -> None:
    (ROOT / "tmp").mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="warm-cache-", dir=ROOT / "tmp") as scratch:
        directory = Path(scratch)
        # 建一次 wheel：构建后端 hatchling 由此进了缓存。
        subprocess.run(["uv", "build", "--wheel", "--out-dir", str(directory / "dist")], cwd=ROOT, check=True, timeout=300)
        constraints = export_lock_constraints(directory / "constraints.txt")
        # 装进一个用完就删的环境，要的只是安装途中进了缓存的那些 wheel。解释器与冒烟建环境用的相同，下载的是同一组平台的 wheel。
        environment = directory / "environment"
        subprocess.run(["uv", "venv", "-q", "--python", sys.executable, str(environment)], check=True, timeout=30)
        subprocess.run(
            ["uv", "pip", "install", "--python", str(environment / "bin/python"), "-r", str(constraints)], check=True, timeout=600
        )
    print("uv 缓存里已有冒烟要的构建后端与全部锁定版本。")


if __name__ == "__main__":
    main()
