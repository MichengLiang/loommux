"""代码组织：包之间谁认识谁，每个入口开机时实际加载了什么（docs/explanation/architecture.rst 的“由什么守着”）。

静态的边交给 import-linter（pyproject 的 [tool.importlinter]），进程实际加载了什么在新进程里看。
"""

from __future__ import annotations

import ast
import json
import subprocess
import sys
from pathlib import Path

import pytest

from kernel_wait.keeper.process import _OwnInterpreter

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "src/kernel_wait"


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
    defined = {
        f"kernel_wait.in_kernel.{path.stem}"
        for path in (PACKAGE / "in_kernel").glob("*.py")
        if any(isinstance(node, ast.FunctionDef) and node.name == "load_ipython_extension" for node in ast.parse(path.read_text()).body)
    }
    modules = {f"kernel_wait.in_kernel.{path.stem}" for path in (PACKAGE / "in_kernel").glob("*.py") if path.stem != "__init__"}
    assert set(_extensions()) == defined == modules


# 入口 -> (它之后不得出现的 kernel_wait 子包, 不得出现的第三方包)
_BOUNDARIES = {
    "kernel_wait": (("cli", "serving", "contract", "observer", "keeper", "door", "in_kernel"), ("hypermorph",)),
    "kernel_wait.cli": (
        ("serving", "observer", "keeper", "door", "in_kernel"),
        ("anyio", "pydantic", "IPython", "jupyter_client", "fastapi"),
    ),
    ",".join(_extensions()): (("cli", "serving", "observer", "keeper", "door"), ("hypermorph", "fastapi", "fastmcp", "psutil", "pydantic")),
    "kernel_wait.observer.waiting": (
        ("keeper", "door", "in_kernel", "serving"),
        ("jupyter_client", "fastapi", "fastmcp", "psutil", "IPython"),
    ),
    "kernel_wait.keeper.application": (("door", "in_kernel", "observer", "serving"), ("fastapi", "fastmcp")),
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
    assert not [m for m in loaded if m.split(".")[:1] == ["kernel_wait"] and len(m.split(".")) > 1 and m.split(".")[1] in inside]
    assert not sorted(set(outside) & loaded)


@pytest.mark.integration
def test_public_names_come_from_one_catalogue_and_shadow_no_submodule() -> None:
    stub = ast.parse((PACKAGE / "__init__.pyi").read_text())
    imports = [node for node in stub.body if isinstance(node, ast.ImportFrom)]
    # from . import x 是子包与入口模块的登记，其余的是公开名字（docs/explanation/architecture.rst 的“推出的形状”）。
    registered = [alias.asname for node in imports if node.module is None for alias in node.names]
    names = [alias.asname for node in imports if node.module is not None for alias in node.names]
    submodules = {path.stem for path in PACKAGE.glob("*.py") if not path.stem.startswith("_")} | {
        path.parent.name for path in PACKAGE.glob("*/__init__.py")
    }
    assert sorted(registered) == sorted(submodules)
    assert len(names) == len(set(names))
    assert not set(names) & submodules
    import kernel_wait

    assert sorted(names + registered) == sorted(kernel_wait.__all__)
    for name in names + registered:
        getattr(kernel_wait, name)
