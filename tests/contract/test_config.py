"""配置目录：往上找最近的 ``.loommux/``，普通名字就是设置，写错不启动；``init`` 写出的示例出自同一份声明。

见 :ref:`配置：往上找最近的 .loommux/`。

证明的规格：:ref:`配置目录`。
"""

import re
from pathlib import Path

import pytest

from loommux.contract import config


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
    with pytest.raises(config.ConfigError, match=re.escape(f"配置目录 {tmp_path / 'nowhere'} 不存在")):
        config.locate(tmp_path, "nowhere")
    with pytest.raises(config.ConfigError, match=re.escape(f"配置目录 {lonely / '.loommux'} 不是目录")):
        config.locate(lonely, ".loommux")


def test_no_directory_all_the_way_up_is_said_as_none(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    # tmp_path 在项目里，往上真会找到 loommux 自己那一份。
    monkeypatch.setattr(config, "find", lambda _start: None)
    assert config.locate(tmp_path, None) == (None, "none")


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
        ("port = 65536\n", "port = 65536 不对，要 0 到 65535 的整数"),
        ("host = ''\n", "host = '' 不对"),
        ("host = 127\n", "host = 127 不对"),
        ("log_level = 'loud'\n", "log_level = 'loud' 不对，要 debug、info、warning、error 之一"),
        ("log_keep_days = 0\n", "log_keep_days = 0 不对"),
        ("log_dir = ''\n", "log_dir = '' 不对"),
        # 认哪几种由平台说，守护者在绑端口之前查（tests/cli）；这里只认形状。
        ("boundary = ''\n", "boundary = '' 不对，要一种边界的名字"),
        ("boundary = 1\n", "boundary = 1 不对"),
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


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("port", 0),
        ("port", 65535),
        ("log_keep_days", 1),
        ("log_dir", None),
        ("boundary", None),
        ("boundary", "process_tree"),
        ("recycle_when", {"declared": {"idle_minutes": None, "away_minutes": 5, "running": "exclude"}}),
    ],
)
def test_the_outermost_values_a_setting_allows_are_taken(name: str, value: object, tmp_path: Path) -> None:
    (tmp_path / "config.py").write_text(f"{name} = {value!r}\n", encoding="utf-8")
    assert getattr(config.load(tmp_path), name) == value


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
    home = tmp_path / ".loommux"
    said = [f"{home / 'config.py'}", f"{home / '.gitignore'}"]
    startup = f"开机文件放在 {home / 'startup'}"
    assert config.init(tmp_path).splitlines() == [*(f"新建 {path}" for path in said), startup]
    # 再建一次，一个都不动。
    assert config.init(tmp_path).splitlines() == [*(f"原来就在 {path}" for path in said), startup]
    written = (home / "config.py").read_text(encoding="utf-8")
    assert written == config.render()
    assert config.load(home) == config.Settings()
    for setting in config.SETTINGS:
        assert f"# {setting.name} = " in written, setting.name
        assert all(f"# {line}\n" in written for line in setting.metadata["meaning"].splitlines()), setting.name
    (home / "config.py").write_text(re.sub(r"^# (\w+ = )", r"\1", written, flags=re.MULTILINE), encoding="utf-8")
    assert config.load(home).recycle_when == {"undeclared": {"idle_minutes": 240, "away_minutes": None, "running": "exclude"}}
    assert (home / ".gitignore").read_text(encoding="utf-8").splitlines() == ["logs/", "__pycache__/"]


@pytest.mark.parametrize(
    ("host", "url"),
    [
        ("127.0.0.1", "http://127.0.0.1:8811"),
        ("0.0.0.0", "http://127.0.0.1:8811"),
        ("::", "http://[::1]:8811"),
        ("::1", "http://[::1]:8811"),
        ("192.168.1.5", "http://192.168.1.5:8811"),
    ],
)
def test_kernels_reach_a_wildcard_listener_on_loopback(host: str, url: str) -> None:
    # kernel 与守护者在同一台电脑上：听着通配地址的守护进程，交给 kernel 的是回环地址。
    assert config.reachable(host, 8811) == url
