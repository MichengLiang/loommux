"""声明的依赖：发出去的元数据只写第三方依赖，副本要的都声明了；工作台里用的是活的上游，不是副本。

见 :ref:`只进发出去的 wheel`。装好分发物再用它的那一条在 ``tests/journeys/test_wheel.py``。
"""

from __future__ import annotations

import importlib.util
import json
import sysconfig
import tomllib
from pathlib import Path

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name
from project import ROOT

LEDGER = json.loads((ROOT / "vendor/vendored.json").read_text(encoding="utf-8"))


def _declared() -> dict[str, Requirement]:
    dependencies = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["dependencies"]
    return {canonicalize_name(requirement.name): requirement for requirement in map(Requirement, dependencies)}


def test_the_metadata_names_none_of_the_copies() -> None:
    # 写了，工作台之外装进来的是 PyPI 上一个无关的同名 hypermorph（loommux#030）。
    assert {canonicalize_name(name) for name in LEDGER["sources"]} & _declared().keys() == set()


def test_what_the_copies_need_is_declared_no_wider_than_they_need_it() -> None:
    declared = _declared()
    problems = []
    for source, spec in LEDGER["sources"].items():
        for written in spec.get("requires", []):
            needed = Requirement(written)
            ours = declared.get(canonicalize_name(needed.name))
            if ours is None:
                problems.append(f"{source} 要的 {written} 没有声明")
            elif not needed.extras <= ours.extras:
                problems.append(f"{source} 要的 {written}：声明的 {ours} 少了 extras")
            # 副本的每一个约束都原样在声明里：声明可以更紧（loommux 自己要得更紧的写在同一条里），不能更宽。
            elif not {str(clause) for clause in needed.specifier} <= {str(clause) for clause in ours.specifier}:
                problems.append(f"{source} 要的 {written}：声明的 {ours} 比它宽")
    assert problems == []


def test_the_workbench_uses_the_live_upstreams_not_the_copies() -> None:
    # 构建钩子只在真正的 wheel 里放副本（hatch_build.py）；可编辑安装放了，共享环境里的副本就盖住工作台里活的上游。
    site = Path(sysconfig.get_paths()["purelib"])
    origins = {name: spec.origin if (spec := importlib.util.find_spec(name)) else None for name in LEDGER["sources"]}
    assert {name: origin for name, origin in origins.items() if origin is None or Path(origin).is_relative_to(site)} == {}
