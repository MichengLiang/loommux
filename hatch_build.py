"""发出去的 wheel 带着运行时副本：构建真正的 wheel 时，``vendor/`` 下的每个包放成 wheel 里顶层的同名包。

可编辑安装不带：工作台的共享环境里放了副本，就盖住活的上游。hatchling 构建可编辑安装时交来的 ``version`` 是 ``editable``，
构建真正的 wheel（直接从源码树，或从源码包重建）时是 ``standard``（loommux#030 的实测）。见 :doc:`/explanation/distribution`。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from hatchling.builders.hooks.plugin.interface import BuildHookInterface


class RuntimeCopies(BuildHookInterface):
    """把 ``vendor/<包>`` 放成 wheel 里的 ``<包>``。"""

    def initialize(self, version: str, build_data: dict[str, Any]) -> None:
        if version != "standard":
            return
        # vendor/ 下只有副本与账本（scripts/vendor.py check 守着），每个目录就是一个顶层包；账本是文件，不进 wheel。
        for package in sorted(path for path in (Path(self.root) / "vendor").iterdir() if path.is_dir()):
            build_data["force_include"][str(package)] = package.name
