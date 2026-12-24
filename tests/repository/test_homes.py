"""放错了当场说（:ref:`放错了当场说`）：在一个假的小项目里扮几种新人，看 ``homes`` 说什么、不说什么。

小项目叫 ``shop``：``door`` 在上，``keeper`` 与 ``observer`` 互不相识，``contract`` 在最下面。
"""

import os
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from textwrap import dedent

import pytest
from homes import Chosen, Homes
from project import ROOT

_SUPPORT = ROOT / "tests" / "support"
_PROJECT = f"""
[tool.importlinter]
root_package = "shop"
[[tool.importlinter.contracts]]
name = "一家里面自己的分层，不是各家的上下"
type = "layers"
containers = ["shop.door"]
layers = ["app", "mcp"]
[[tool.importlinter.contracts]]
name = "分层"
type = "layers"
containers = ["shop"]
layers = ["serving", "door", "keeper | observer", "contract"]

[tool.pytest.ini_options]
pythonpath = ["src", "tests/support", {str(_SUPPORT)!r}]
addopts = ["--import-mode=importlib"]
"""
_STANDING = {
    "pyproject.toml": _PROJECT,
    "src/shop/__init__.py": "from .observer import look as look",
    "src/shop/__init__.pyi": "from .observer import look as look",
    "src/shop/contract.py": "def price(): return 3",
    "src/shop/keeper.py": "def till(): return 3",
    "src/shop/observer.py": "def look(): return 3",
    "tests/conftest.py": 'pytest_plugins = ["testguards.tiers", "homes"]',
    "tests/support/tills.py": "from shop import keeper\n\n\ndef opened():\n    till = keeper.till()\n    return till",
}

type Shop = Callable[..., Path]


@pytest.fixture
def shop(tmp_path: Path) -> Shop:
    """造出小项目，再放进几个文件：路径到源码。"""

    def build(files: dict[str, str]) -> Path:
        for path, source in (_STANDING | files).items():
            (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
            (tmp_path / path).write_text(dedent(source), encoding="utf-8")
        return tmp_path

    return build


def _heard(root: Path, path: str, *functions: str, unit: bool = True) -> list[tuple[str, str]]:
    """只选中这个文件里的这几条，听它说什么：（记在哪一条上，说的话）。"""

    chosen = [Chosen(root / path, function, unit) for function in functions]
    return [(test.function, said) for test, said in Homes(root).complaints(chosen)]


@pytest.mark.parametrize("path", ["tests/test_new.py", "tests/misc/test_new.py", "tests/support/test_new.py"])
def test_a_file_without_a_home_is_asked_who_would_have_to_change(shop: Shop, path: str) -> None:
    root = shop({path: "def test_first(): ...\ndef test_second(): ..."})
    # 选中的先后是乱的（pytest-randomly）：毛病总记在文件里的第一条上。
    [(test, said)] = _heard(root, path, "test_second", "test_first")
    assert test == "test_first"
    assert said.startswith(f"{path} 没有住处。先答一句：它说的约定坏了，该去改谁？")
    # 入口 serving 住 cli/；不是包的三家也列出来。
    assert "cli/  contract/  door/  keeper/  observer/" in said and "seams/" in said and "repository/" in said


@pytest.mark.parametrize(
    ("module", "path", "home"),
    [
        ("src/shop/door/mcp/tools.py", "tests/door/test_tools.py", "tests/door/mcp/"),
        ("src/shop/door/app.py", "tests/door/mcp/test_app.py", "tests/door/"),
    ],
    ids=["left-behind", "too-deep"],
)
def test_a_file_named_after_a_module_lives_in_the_same_subdirectory(shop: Shop, module: str, path: str, home: str) -> None:
    # 改哪个模块，就跑同名的那一份：模块搬了家、测试没跟上，照名字就找不到它。
    root = shop({module: "", path: "def test_first(): ...\ndef test_second(): ..."})
    [(test, said)] = _heard(root, path, "test_second", "test_first")
    assert test == "test_first"
    assert said.startswith(f"{path} 与 {module} 同名，却不在同一个子目录里") and f"\n搬到 {home}" in said, said


@pytest.mark.parametrize(
    ("source", "seen", "to"),
    [
        pytest.param("import shop\ndef test_it(): assert shop.look()", "shop.look", "observer", id="public-name"),
        pytest.param(
            "def test_it():\n    from shop import keeper\n    assert keeper.till()", "shop.keeper.till", "keeper", id="imported-inside"
        ),
        pytest.param(
            "import pytest, shop\n@pytest.fixture\ndef seen(): return shop.look()\ndef test_it(seen): ...",
            "shop.look",
            "observer",
            id="through-a-fixture",
        ),
        pytest.param(
            "from tills import opened\ndef test_it(): assert opened()",
            "shop.keeper.till（经 tills.opened）",
            "keeper",
            id="through-support",
        ),
        pytest.param(
            "import shop\nfrom shop import keeper\ndef test_it(): assert shop.look() == keeper.till()",
            "shop.keeper.till、shop.look",
            "seams",
            id="two-strangers",
        ),
    ],
)
def test_a_unit_test_in_the_wrong_home_is_told_what_it_used_and_where_to_go(shop: Shop, source: str, seen: str, to: str) -> None:
    path = "tests/contract/test_new.py"
    root = shop({path: f"def test_fine(): ...\n{source}"})
    [(test, said)] = _heard(root, path, "test_fine", "test_it")
    assert test == "test_it"
    assert f"  test_it 用到 {seen}\n搬到 tests/{to}/" in said, said


def test_neither_stranger_may_use_the_other(shop: Shop) -> None:
    # keeper 与 observer 在同一层，互不相识：谁用了谁都不在自己这一家与它下面。
    path = "tests/observer/test_new.py"
    root = shop({path: "import shop\nfrom tills import opened\ndef test_it(): assert shop.look() == opened()"})
    [(_, said)] = _heard(root, path, "test_it")
    assert "  test_it 用到 shop.keeper.till（经 tills.opened）\n搬到 tests/seams/" in said, said


@pytest.mark.parametrize(
    ("source", "seen", "to"),
    [
        pytest.param(
            "from shop import contract\ndef test_it(): assert contract.price()", "shop.contract.price", "contract", id="one-below"
        ),
        pytest.param(
            "from shop import contract\nfrom tills import opened\ndef test_it(): assert opened() == contract.price()",
            "shop.contract.price、shop.keeper.till（经 tills.opened）",
            "keeper",
            id="the-upper-of-two",
        ),
        pytest.param(
            "import shop\nfrom shop import keeper\ndef test_it(): assert shop.look() == keeper.till()",
            "shop.keeper.till、shop.look",
            "seams",
            id="two-strangers",
        ),
    ],
)
def test_a_unit_test_that_never_touches_its_own_home_is_sent_down_to_the_one_it_guards(shop: Shop, source: str, seen: str, to: str) -> None:
    # 住高了：改下面那一家的人照“改哪个跑哪个”跑，碰不到它。用到自己这一家的那一条，连着用下面的，不说。
    path = "tests/door/test_new.py"
    root = shop({path: f"{source}\nfrom shop import contract, door\ndef test_fine(): assert door.open() == contract.price()"})
    [(test, said)] = _heard(root, path, "test_fine", "test_it")
    assert test == "test_it"
    assert said.startswith(f"{path} 住在 door/，这几条单元测试却从头到尾没用到 door：\n  test_it 只用到 {seen}，搬到 tests/{to}/\n"), said


def test_tests_sent_down_from_one_file_each_go_to_their_own_home(shop: Shop) -> None:
    path = "tests/door/test_new.py"
    root = shop({path: "import shop\nfrom shop import keeper\ndef test_seen(): shop.look()\ndef test_till(): keeper.till()"})
    [(_, said)] = _heard(root, path, "test_seen", "test_till")
    assert "test_seen 只用到 shop.look，搬到 tests/observer/\n  test_till 只用到 shop.keeper.till，搬到 tests/keeper/\n" in said, said


def test_one_file_may_have_tests_too_low_and_tests_too_high(shop: Shop) -> None:
    path = "tests/keeper/test_new.py"
    root = shop({path: "import shop\nfrom shop import contract\ndef test_low(): shop.look()\ndef test_high(): contract.price()"})
    assert [(test, said.splitlines()[1]) for test, said in _heard(root, path, "test_high", "test_low")] == [
        ("test_low", "  test_low 用到 shop.look"),
        ("test_high", "  test_high 只用到 shop.contract.price，搬到 tests/contract/"),
    ]


_HELPER = "def opened(x: int) -> int:\n    '''{}'''\n    return x + 1\n"


@pytest.mark.parametrize(
    ("other", "advice"),
    [
        ("tests/support/counters.py", "从 counters 导入那一份。"),
        ("tests/door/test_old.py", "收进 tests/support/，两边都导入它。"),
        ("tests/keeper/conftest.py", "删掉这一份，直接用夹具。"),
    ],
)
def test_a_helper_copied_from_elsewhere_is_shown_the_one_already_there(shop: Shop, other: str, advice: str) -> None:
    path = "tests/keeper/test_new.py"
    # 说明与类型改了，仍是第二份；别处那个文件没有被选中，照样比。
    root = shop({other: _HELPER.format("原来的"), path: "def opened(x):\n    return x + 1\ndef test_it(): assert opened(1)"})
    [(test, said)] = _heard(root, path, "test_it")
    assert test == "test_it"
    assert said.startswith(f"{path}:1 的 opened 是第二份，{other}:1 已经有一模一样的：{advice}"), said


def test_a_fixture_shared_within_a_home_goes_to_its_conftest(shop: Shop) -> None:
    fixture = "import pytest\n@pytest.fixture\ndef till(): return 3\ndef test_it(till): assert till"
    root = shop({"tests/keeper/test_old.py": fixture, "tests/keeper/test_new.py": fixture})
    [(_, said)] = _heard(root, "tests/keeper/test_new.py", "test_it")
    assert "：收进 tests/keeper/conftest.py。" in said


def test_a_neighbour_half_written_stops_nobody_else(shop: Shop) -> None:
    # 一棵工作树几个人共用：别人那个文件此刻语法还不对，是他的事；选中它的人由 pytest 自己报。
    root = shop({"tests/door/test_half.py": "def test_half(", "tests/test_new.py": "def test_it(): ..."})
    [(_, said)] = _heard(root, "tests/test_new.py", "test_it")
    assert "没有住处" in said


def test_a_test_brought_in_from_another_file_is_judged_where_it_is_written(shop: Shop) -> None:
    root = shop({"tests/keeper/test_new.py": "from tills import test_shared", "tests/support/tills.py": "def test_shared(): ..."})
    assert _heard(root, "tests/keeper/test_new.py", "test_shared") == []


def test_a_test_defined_under_a_condition_is_judged_like_any_other(shop: Shop) -> None:
    path = "tests/contract/test_new.py"
    root = shop({path: "import sys, shop\nif sys.platform:\n    def test_it(): assert shop.look()"})
    [(test, said)] = _heard(root, path, "test_it")
    assert test == "test_it" and "搬到 tests/observer/" in said, said


def test_what_is_in_its_place_hears_nothing(shop: Shop) -> None:
    uses_everything = (
        "import shop\nfrom shop import contract, keeper\ndef test_it(): assert shop.look() == keeper.till() == contract.price()"
    )
    root = shop(
        {
            # 用自己这一家与它下面的。
            "tests/keeper/test_new.py": "from shop import contract, keeper\ndef test_it(): assert keeper.till() == contract.price()",
            # 集成测试经公开的名字从外面进去；同一个文件里的单元测试照查，所以按测试判，不按文件判。
            "tests/contract/test_new.py": uses_everything,
            "tests/seams/test_new.py": uses_everything,
            # 同名、做的事不同，不是第二份；带着自己的 pytest 配置的是另一套测试。
            "tests/door/test_new.py": "def opened(): return 1\ndef test_it(): assert opened()",
            "tests/observer/test_new.py": "def opened(): return 2\ndef test_it(): assert opened()",
            "tests/door/apart/pytest.ini": "",
            "tests/door/apart/test_new.py": "def opened(): return 1",
            # 跟着同名的模块住；几个子目录里都有这个名字的，跟着哪一个都行；名字说约定、没有同名模块的，不管它在哪一层。
            "src/shop/door/mcp/tools.py": "",
            "src/shop/door/web/tools.py": "",
            "tests/door/mcp/test_tools.py": "def test_it(): ...",
            "tests/door/web/test_tools.py": "def test_it(): ...",
            "tests/door/mcp/test_greeting.py": "def test_it(): ...",
        }
    )
    assert _heard(root, "tests/contract/test_new.py", "test_it", unit=False) == []
    for home in ("keeper", "seams", "door", "observer"):
        assert _heard(root, f"tests/{home}/test_new.py", "test_it") == [], home
    for placed in ("mcp/test_tools", "web/test_tools", "mcp/test_greeting"):
        assert _heard(root, f"tests/door/{placed}.py", "test_it") == [], placed


@pytest.mark.integration
def test_the_words_reach_whoever_runs_it_on_several_workers(shop: Shop) -> None:
    """每一种毛病落在一条测试上，说的是原话，不是 worker 里的一段栈；没毛病的照跑，层级照夹具补上的标记认。"""

    root = shop(
        {
            "tests/test_lost.py": "def test_lost(): ...\ndef test_beside(): ...",
            "tests/contract/test_astray.py": """
                import pytest, shop
                from testguards.tiers import tier

                @pytest.fixture
                @tier("integration")
                def outside(): return shop.look()

                def test_astray(): assert shop.look()
                def test_from_outside(outside): assert outside == shop.look()
            """,
            "tests/keeper/test_copied.py": "from shop import keeper\ndef opened():\n    till = keeper.till()\n    return till\ndef test_copied(): assert opened()",
            "tests/keeper/test_settled.py": "from shop.keeper import till\ndef test_settled(): assert till() == 3",
        }
    )
    command = [sys.executable, "-m", "pytest", "-n", "2", "-rfE", "-p", "no:cacheprovider", "tests"]
    # 外面这次运行的选项与 xdist 的 worker 记号不带进去。
    env = {name: value for name, value in os.environ.items() if not name.startswith(("PYTEST_", "COV_"))}
    done = subprocess.run(command, cwd=root, env=env, capture_output=True, text=True, timeout=50)
    said = done.stdout + done.stderr
    failed = {line.split("::")[1].split()[0] for line in said.splitlines() if line.startswith("FAILED")}
    assert failed == {"test_lost", "test_astray", "test_copied"}, said
    assert "3 failed, 3 passed" in said, said
    for words in (
        "tests/test_lost.py 没有住处。",
        "test_astray 用到 shop.look\n搬到 tests/observer/",
        "opened 是第二份，tests/support/tills.py:4 已经有一模一样的：从 tills 导入那一份。",
    ):
        assert words in said, said
    assert "Traceback" not in said, said
