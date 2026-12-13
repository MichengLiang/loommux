"""代码组织：包之间谁认识谁，每个入口开机时实际加载了什么（:ref:`由什么守着`）。

静态的边交给 import-linter（pyproject 的 [tool.importlinter]），进程实际加载了什么在新进程里看。

见 :ref:`代码住在哪里：按进程分包，合同守着方向::推出的形状`。

证明的规格：:ref:`kernel 进程 <loommux 规格::kernel 进程>`。
"""

from __future__ import annotations

import ast
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

from loommux.keeper.process import _OwnInterpreter

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "src/loommux"


def test_page_comments_point_at_sections_that_exist() -> None:
    # 页面工程的注释指向文档时写“docs/…/某篇.rst 的“某节””：quire 不读 TypeScript，这些引用不在图上，文章搬家或
    # 改标题时由这里报出来。节写标题全文，或标题冒号前的那一段。components/live 是从 Hypermorph 的 registry 装进来的
    # 拷贝，那里的路径指 Hypermorph 自己的文档，由它守着。
    heading = re.compile(r"^#+ (.+)$", re.M)
    live = PACKAGE / "web/src/components/live"
    comments = [path for part in ("src", "e2e") for path in (PACKAGE / "web" / part).rglob("*.ts*") if live not in path.parents]
    assert comments
    broken = []
    for path in comments:
        # 一句引用可能跨行：去掉续行开头的注释记号再找；折行处的空格随之没了，所以比较时不看空白。
        text = re.sub(r"\n\s*(?:\*(?!/)|//)\s?", "", path.read_text(encoding="utf-8"))
        for document, section in re.findall(r"(docs/[\w/.-]+\.rst) 的“([^”]+)”", text):
            target = ROOT / document
            titles = ["".join(title.split()) for title in heading.findall(target.read_text(encoding="utf-8"))] if target.is_file() else []
            wanted = "".join(section.split())
            if not any(title == wanted or title.startswith(f"{wanted}：") for title in titles):
                broken.append(f"{path.relative_to(ROOT)}: {document} 的“{section}”")
    assert not broken, broken


@pytest.mark.integration
def test_import_contracts() -> None:
    command = [str(Path(sys.executable).with_name("lint-imports")), "--no-cache", "--no-logo"]
    done = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stdout + done.stderr


def _extensions() -> list[str]:
    """守护者交给每个 kernel 的 ``--ext`` 清单。"""
    argv = _OwnInterpreter("probe", [], Path("history.sqlite")).get_kernel_spec("python3").argv
    return [argv[index + 1] for index, item in enumerate(argv) if item == "--ext"]


def test_the_extensions_are_exactly_the_modules_in_the_kernel() -> None:
    # 连同 in_kernel/prelude/：那里的一样能力也是一个扩展，登记在同一份清单里。
    paths = {
        ".".join(path.relative_to(PACKAGE.parent).with_suffix("").parts): path
        for path in (PACKAGE / "in_kernel").rglob("*.py")
        if path.stem != "__init__"
    }
    defined = {
        name
        for name, path in paths.items()
        if any(isinstance(node, ast.FunctionDef) and node.name == "load_ipython_extension" for node in ast.parse(path.read_text()).body)
    }
    assert set(_extensions()) == defined == set(paths)


# 入口 -> (它之后不得出现的 loommux 子包, 不得出现的第三方包)
_BOUNDARIES = {
    "loommux": (("cli", "serving", "contract", "observer", "keeper", "door", "in_kernel", "platforms"), ("hypermorph",)),
    "loommux.cli": (
        ("serving", "observer", "keeper", "door", "in_kernel", "platforms"),
        ("anyio", "pydantic", "IPython", "jupyter_client", "fastapi"),
    ),
    ",".join(_extensions()): (
        ("cli", "serving", "observer", "keeper", "door"),
        # matplotlib：figures 认 inline 后端的回调只看模块名，开机不为它导入（:ref:`看一眼：不走格子的一扇门`）。
        ("hypermorph", "fastapi", "fastmcp", "psutil", "pydantic", "matplotlib"),
    ),
    "loommux.observer.waiting": (
        ("keeper", "door", "in_kernel", "serving", "platforms"),
        ("jupyter_client", "fastapi", "fastmcp", "psutil", "IPython"),
    ),
    "loommux.keeper.application": (("door", "in_kernel", "observer", "serving"), ("fastapi", "fastmcp")),
}


@pytest.mark.integration
@pytest.mark.parametrize(("entry", "boundary"), _BOUNDARIES.items(), ids=["root", "cli", "kernel-boot", "observer", "keeper"])
def test_what_an_entry_loads(entry: str, boundary: tuple[tuple[str, ...], tuple[str, ...]]) -> None:
    program = (
        "import importlib, json, sys\nfor m in sys.argv[1].split(','): importlib.import_module(m)\nprint(json.dumps(sorted(sys.modules)))"
    )
    done = subprocess.run([sys.executable, "-c", program, entry], capture_output=True, text=True, timeout=60, check=True)
    loaded = set(json.loads(done.stdout))
    inside, outside = boundary
    assert not [m for m in loaded if m.split(".")[:1] == ["loommux"] and len(m.split(".")) > 1 and m.split(".")[1] in inside]
    assert not sorted(set(outside) & loaded)


@pytest.mark.integration
def test_public_names_come_from_one_catalogue_and_shadow_no_submodule() -> None:
    stub = ast.parse((PACKAGE / "__init__.pyi").read_text())
    imports = [node for node in stub.body if isinstance(node, ast.ImportFrom)]
    # from . import x 是子包与入口模块的登记，其余的是公开名字。
    registered = [alias.asname for node in imports if node.module is None for alias in node.names]
    names = [alias.asname for node in imports if node.module is not None for alias in node.names]
    submodules = {path.stem for path in PACKAGE.glob("*.py") if not path.stem.startswith("_")} | {
        path.parent.name for path in PACKAGE.glob("*/__init__.py")
    }
    assert sorted(registered) == sorted(submodules)
    assert len(names) == len(set(names))
    assert not set(names) & submodules
    import loommux

    assert sorted(names + registered) == sorted(loommux.__all__)
    for name in names + registered:
        getattr(loommux, name)
