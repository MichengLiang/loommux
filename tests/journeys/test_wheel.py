"""发出去的 wheel：装进工作台外一个全新的环境，起得来守护进程，交得了一格；带着的 shellwork 照 README 的开机文件开机就在。

见 :ref:`只进发出去的 wheel`。
"""

from __future__ import annotations

import json
import os
import runpy
import signal
import subprocess
import sys
from pathlib import Path

import pytest
from configs import config_dir
from project import ROOT

WARM = runpy.run_path(str(ROOT / "scripts/warm_cache.py"))

# 装好的环境里切一段说明，走到副本里的方言读者（docparts.notation 与圈点）；用副本里的 shellwork 起一条命令；报出哪些包不是从
# 这个环境的 site-packages 来的。
_PROBE = """
import json, sys, sysconfig
from pathlib import Path
import hypermorph, docparts, quandian, shellwork, loommux
explained = hypermorph.explain("切一段说明。\\n\\n:param doc: 一段说明。", frozenset({"doc"}))
ran = shellwork.run([sys.executable, "-c", "print(6 * 7)"])
site = Path(sysconfig.get_paths()["purelib"])
modules = [hypermorph, docparts, quandian, shellwork, loommux, sys.modules["docparts.notation"]]
print(json.dumps({
    "elsewhere": [module.__name__ for module in modules if not Path(module.__file__).is_relative_to(site)],
    "parameters": sorted(explained.parameters),
    "ran": ran.output,
}))
"""


# 估 9 秒：建一次 wheel，建一个全新的环境、离线装进去，再起守护进程交一格。预算留到四倍，小于 60 秒的时限。
@pytest.mark.fail_slow("40s")
@pytest.mark.e2e
def test_the_wheel_installs_outside_the_workbench_and_serves_a_cell(tmp_path: Path) -> None:
    python = _installed(_built(tmp_path / "dist"), tmp_path / "environment")
    # 装好的程序只认这个环境：门禁量覆盖率时的 PYTHONPATH、测试跑在 kernel 里时 loommux 的环境变量都不带过去。
    environment = {
        name: value
        for name, value in os.environ.items()
        if not name.startswith(("PYTHON", "COVERAGE", "LOOMMUX_")) and name != "VIRTUAL_ENV"
    }

    probed = subprocess.run([str(python), "-I", "-c", _PROBE], capture_output=True, text=True, timeout=60, cwd=tmp_path, env=environment)
    assert probed.returncode == 0, probed.stderr
    # shellwork.run 先在 stdout 写一行结局（%1 · 退出码 0 · …），探针的结论是最后一行。
    assert json.loads(probed.stdout.splitlines()[-1]) == {"elsewhere": [], "parameters": ["doc"], "ran": "42\n"}, probed.stdout

    # README 教的开机文件：wheel 带着的 shellwork 在全新环境的 kernel 里开机就在。
    startup = tmp_path / "shellwork.ipy"
    startup.write_text("import shellwork\n%load_ext shellwork.ipython\n", encoding="utf-8")
    home = config_dir(tmp_path / "serve", startup=[startup])
    command = [str(python.parent / "loommux")]
    errors = tmp_path / "serve.stderr"
    with (
        errors.open("w") as stderr,
        subprocess.Popen(
            [*command, "serve", "--config", str(home), "--announce"],
            stdout=subprocess.PIPE,
            stderr=stderr,
            text=True,
            cwd=home.parent,
            env=environment,
        ) as server,
    ):
        assert server.stdout is not None
        url = server.stdout.readline().strip()
        try:
            assert url, errors.read_text()

            def run(*arguments: str, stdin: str | None = None) -> subprocess.CompletedProcess[str]:
                return subprocess.run(
                    [*command, "--url", url, *arguments],
                    input=stdin,
                    capture_output=True,
                    text=True,
                    timeout=90,
                    cwd=home.parent,
                    env=environment,
                )

            created = run("daemon", "create", "--description", "smoke")
            assert created.returncode == 0 and json.loads(created.stdout) == {"value": "1"}, created.stderr
            waited = run("wait", "1", "--done-within", "60", "--longest-quiet", "60")
            assert waited.stdout == "kernel 空闲，这一生还没交过格子\n", (waited.stdout, waited.stderr, errors.read_text())
            cell = run("cell", "1", stdin='print(6 * 7, "shellwork.ipython" in get_ipython().extension_manager.loaded)\n')
            assert cell.returncode == 0 and cell.stdout.splitlines()[1:] == ["42 True"], (cell.stdout, cell.stderr)
        finally:
            server.send_signal(signal.SIGINT)
            server.wait(timeout=60)


def _built(directory: Path) -> Path:
    """离线建 wheel（直接从源码树）：构建后端从 uv 缓存来。"""

    built = subprocess.run(
        ["uv", "build", "--wheel", "--offline", "--out-dir", str(directory)], cwd=ROOT, capture_output=True, text=True, timeout=120
    )
    _cached(built)
    return next(directory.glob("*.whl"))


def _installed(wheel: Path, directory: Path) -> Path:
    """建一个全新的环境，离线装进 wheel 与锁里的第三方依赖，交回它的解释器。不把工作区成员交给解析器：副本就在 wheel 里。"""

    subprocess.run(["uv", "venv", "-q", "--python", sys.executable, str(directory)], check=True, timeout=30)
    python = directory / "bin/python"
    constraints = WARM["export_lock_constraints"](directory.parent / "constraints.txt")
    installed = subprocess.run(
        ["uv", "pip", "install", "--offline", "--python", str(python), "--constraint", str(constraints), str(wheel)],
        capture_output=True,
        text=True,
        timeout=120,
    )
    _cached(installed)
    return python


def _cached(done: subprocess.CompletedProcess[str]) -> None:
    if done.returncode != 0 and "network was disabled" in done.stderr:
        pytest.fail(
            f"uv 缓存里缺冒烟要的构建后端或锁定版本：在项目目录运行 just warm-cache（要联网）补齐缓存，再重跑。\n{done.stderr}",
            pytrace=False,
        )
    assert done.returncode == 0, done.stdout + done.stderr
