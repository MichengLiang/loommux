"""配置目录：往上找最近的 ``.loommux/``，普通名字就是设置，写错不启动；``init`` 写出的示例出自同一份声明。

见 :doc:`/explanation/config`。

证明的规格：:ref:`配置目录`。
"""

import re
from pathlib import Path

import pytest

from kernel_wait.contract import config


def test_the_nearest_directory_counts_and_a_named_one_is_not_searched(tmp_path: Path) -> None:
    outer = tmp_path / ".loommux"
    inner = tmp_path / "project" / ".loommux"
    (deep := tmp_path / "project" / "src" / "pkg").mkdir(parents=True)
    outer.mkdir()
    inner.mkdir()
    # 嵌套的仓库：在项目里起的找到项目自己的那一份。
    assert config.locate(deep, None) == (inner, "found")
    assert config.locate(tmp_path / "project", "../.loommux") == (outer, "named")
    # 一个叫 .loommux 的文件不算，接着往上找。
    (lonely := tmp_path / "elsewhere").mkdir()
    (lonely / ".loommux").write_text("")
    assert config.find(lonely) == outer
    with pytest.raises(config.ConfigError, match="不存在"):
        config.locate(tmp_path, "nowhere")


def test_plain_names_are_settings_and_the_file_may_keep_its_own(tmp_path: Path) -> None:
    home = tmp_path / ".loommux"
    home.mkdir()
    (home / "config.py").write_text(
        "import os\nfrom pathlib import Path\n_here = Path(__file__).parent\ndef _helper(): ...\nclass Kind: ...\n"
        'port = 8812\nlog_dir = str(_here / "elsewhere")\n',
        encoding="utf-8",
    )
    settings = config.load(home)
    assert (settings.port, settings.log_dir, settings.host) == (8812, str(home / "elsewhere"), "127.0.0.1")
    assert config.log_file(home, settings) == home / "elsewhere" / "daemon.jsonl"
    assert config.load(None) == config.Settings() and config.log_file(None, config.Settings()) is None


@pytest.mark.parametrize(
    ("text", "problem"),
    [
        ("prot = 8812\n", "不认识的设置 'prot'"),
        ("port = True\n", "port = True 不对"),
        ("log_keep_days = 0\n", "log_keep_days = 0 不对"),
        ("log_dir = ''\n", "log_dir = '' 不对"),
        ("recycle_when = {'everyone': {}}\n", "recycle_when"),
        ("1 / 0\n", "执行时出错：ZeroDivisionError"),
    ],
)
def test_a_wrong_setting_is_an_error_not_a_default(text: str, problem: str, tmp_path: Path) -> None:
    home = tmp_path / ".loommux"
    home.mkdir()
    (home / "config.py").write_text(text, encoding="utf-8")
    with pytest.raises(config.ConfigError, match=re.escape(problem)):
        config.load(home)


def test_startup_files_run_in_name_order(tmp_path: Path) -> None:
    startup = tmp_path / ".loommux" / "startup"
    startup.mkdir(parents=True)
    for name in ("20-b.ipy", "10-a.py", "readme.md", ".hidden.py", "05-data.json"):
        (startup / name).write_text("")
    (startup / "30-dir.py").mkdir()
    assert [path.name for path in config.startup_files(startup.parent)] == ["10-a.py", "20-b.ipy"]
    assert config.startup_files(None) == []


def test_the_example_comes_from_the_declaration(tmp_path: Path) -> None:
    # init 写出的 config.py 原样加载就是全默认；每一项都在，去掉 # 就是能用的写法（例子那一行也是）。
    config.init(tmp_path)
    home = tmp_path / ".loommux"
    written = (home / "config.py").read_text(encoding="utf-8")
    assert written == config.render()
    assert config.load(home) == config.Settings()
    for setting in config.SETTINGS:
        assert f"# {setting.name} = " in written, setting.name
    (home / "config.py").write_text(re.sub(r"^# (\w+ = )", r"\1", written, flags=re.MULTILINE), encoding="utf-8")
    assert config.load(home).recycle_when == {"undeclared": {"idle_minutes": 240, "away_minutes": None, "running": "exclude"}}
    assert (home / ".gitignore").read_text(encoding="utf-8").splitlines() == ["logs/", "__pycache__/"]
