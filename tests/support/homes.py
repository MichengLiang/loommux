"""放错了当场说：一条测试有没有住处，住对了没有，带来的辅助是不是第二份（:ref:`放错了当场说`）。

收集完、筛选完以后核对被选中的那些文件，毛病记在一条测试上，轮到它时失败，失败信息说出该怎样放。落在测试上，不在收集时中止：8 个 worker
里中止，只留下一段看不懂的栈。
"""

import ast
import tomllib
from collections.abc import Iterable, Iterator, Sequence
from contextlib import suppress
from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path

import pytest

# 不是包、却有自己的家的三种（:ref:`目录：坏了该去改谁`）。方向在这里不查：接缝与旅程本来就横跨几家，查仓库的读的是源码。
_ACROSS = {"seams": "两家靠同一份约定对上的地方", "journeys": "从头走到尾的路", "repository": "查仓库自己的"}
# 命令行与守护进程的入口是同一个程序的两头，测试住一家。
_ENTRIES = {"__main__": "cli", "serving": "cli"}

_Definition = ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef


@dataclass(frozen=True)
class Chosen:
    """被选中的一条测试：哪个文件、哪个函数、是不是单元测试。"""

    file: Path
    function: str
    unit: bool


@dataclass(frozen=True)
class _Use:
    """用到的一个名字，与它住在哪个包里。"""

    package: str
    name: str


class _File:
    """一个测试文件的顶层：定义了什么，导入了什么。"""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.defined: dict[str, ast.stmt] = {}
        self.imported: dict[str, str] = {}
        for node in _top_level(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, _Definition):
                self.defined[node.name] = node
            elif isinstance(node, ast.Assign | ast.AnnAssign):
                stored = (name for name in ast.walk(node) if isinstance(name, ast.Name) and isinstance(name.ctx, ast.Store))
                self.defined.update((name.id, node) for name in stored)
            else:
                self.imported |= _imports(node)

    @property
    def helpers(self) -> Iterator[_Definition]:
        """测试以外的函数、夹具与类。"""

        return (node for name, node in self.defined.items() if isinstance(node, _Definition) and not name.startswith("test_"))

    @cached_property
    def bare(self) -> dict[str, str]:
        """每个辅助去掉说明与类型以后的样子：抄一份、只改了说明的，仍是第二份。"""

        return {node.name: _bare(node) for node in self.helpers}


@dataclass
class Homes:
    """一个项目的 ``tests/``：有哪几家，每个文件里有什么。"""

    root: Path
    package: str = field(init=False)
    ranks: dict[str, int] = field(init=False)
    public: dict[str, str] = field(init=False)
    files: dict[Path, _File] = field(init=False)

    def __post_init__(self) -> None:
        # 方向只有一份，在 import-linter 的分层合同里：排在前面的在上，"a | b" 是互不相识的同一层。
        rules = tomllib.loads((self.root / "pyproject.toml").read_text(encoding="utf-8"))["tool"]["importlinter"]
        # 一家里面也可以有自己的分层（containers 是那个子包），这里要的是各家之间的那一份。
        self.package = rules["root_package"]
        layers = next(
            contract["layers"]
            for contract in rules["contracts"]
            if contract["type"] == "layers" and contract["containers"] == [self.package]
        )
        self.ranks = {name.strip(): rank for rank, layer in enumerate(layers) for name in layer.split("|")}
        self.public = _public(self.root / "src" / self.package / "__init__.pyi")
        tests = self.root / "tests"
        # 带着自己的 pytest 配置的目录是另一套测试（macOS 译本的），用不上这里的辅助，有一样的也不算第二份。
        apart = [config.parent for config in tests.rglob("pytest.ini")]
        self.files = {}
        for path in sorted(tests.rglob("*.py")):
            # 一棵工作树几个人共用：别人写到一半、语法还不对的文件跳过，不让它拦住所有人。选中它的人由 pytest 自己报。
            with suppress(SyntaxError):
                if not any(path.is_relative_to(other) for other in apart):
                    self.files[path] = _File(path)

    def complaints(self, chosen: Sequence[Chosen]) -> Iterator[tuple[Chosen, str]]:
        """每个文件的每一种毛病说一次，记在一条测试上。

        记在哪一条只看它在文件里的先后，不看这次跑的顺序：``--lf`` 接着只跑失败的那一条，顺序是乱的，也还落在它身上。
        """

        by_file: dict[Path, list[Chosen]] = {}
        for test in chosen:
            by_file.setdefault(test.file, []).append(test)
        for path, tests in by_file.items():
            order = {name: place for place, name in enumerate(self.files[path].defined)}
            # 从别的文件导入来的测试不在这个文件里定义：排在最后，用到了谁在它写着的那个文件里查。
            tests.sort(key=lambda test: order.get(test.function, len(order)))
            if (said := self._homeless(path)) is not None:
                yield tests[0], said
            elif (said := self._strayed(path)) is not None:
                yield tests[0], said
            else:
                yield from self._misplaced(path, tests)
            if (said := self._copied(path)) is not None:
                yield tests[0], said

    @property
    def _homes(self) -> list[str]:
        return sorted({_ENTRIES.get(package, package) for package in self.ranks})

    def _told(self, path: Path) -> str:
        return path.relative_to(self.root).as_posix()

    def _family(self, path: Path) -> str:
        """它住在哪一家；``tests/`` 根上的没有。"""

        parts = path.relative_to(self.root / "tests").parts
        return parts[0] if len(parts) > 1 else ""

    def _homeless(self, path: Path) -> str | None:
        if self._family(path) in {*self._homes, *_ACROSS}:
            return None
        return (
            f"{self._told(path)} 没有住处。先答一句：它说的约定坏了，该去改谁？答案就是它的目录：\n"
            f"  {'  '.join(f'{home}/' for home in self._homes)}\n"
            + "".join(f"  {home}/ {meaning}\n" for home, meaning in _ACROSS.items())
            + "每一家的 conftest.py 开头写着那一家答应什么、手边有什么。理由在 docs/explanation/testing.rst 的“目录：坏了该去改谁”。"
        )

    def _strayed(self, path: Path) -> str | None:
        """跟这一家的一个模块同名，子目录却与它不同：改那个模块的人照名字找不到它。没有同名模块的，名字说的是约定，不管。"""

        source, tests = (root / self._family(path) for root in (self.root / "src" / self.package, self.root / "tests"))
        modules = sorted(source.rglob(f"{path.stem.removeprefix('test_')}.py"))
        if not modules or path.parent.relative_to(tests) in {module.parent.relative_to(source) for module in modules}:
            return None
        homes = "、".join(f"{self._told(tests / module.parent.relative_to(source))}/" for module in modules)
        return (
            f"{self._told(path)} 与 {'、'.join(self._told(module) for module in modules)} 同名，却不在同一个子目录里："
            f"改了那个模块的人照名字来找它，会找不到。\n搬到 {homes}；它验的要不是那个模块，换一个说约定的名字。"
            "\n理由在 docs/explanation/testing.rst 的“放错了当场说”。"
        )

    def _misplaced(self, path: Path, tests: Iterable[Chosen]) -> Iterator[tuple[Chosen, str]]:
        """单元测试住错了家：用到了自己这一家以外、又不在它下面的包；或者反过来，从头到尾只用到下面的，一点没用到自己，守的是下面那一家的约定。

        集成测试经公开的名字从外面进去，不受这一条管。一个包都没用到的，看不出是谁的，也不管。
        """

        family = self._family(path)
        if family in _ACROSS:
            return
        rank = min(rank for package, rank in self.ranks.items() if _ENTRIES.get(package, package) == family)
        low: dict[Chosen, set[_Use]] = {}
        high: dict[Chosen, set[_Use]] = {}
        above: dict[Chosen, set[_Use]] = {}
        for test in tests:
            uses = self._uses(self.files[path], test.function) if test.unit and test.function in self.files[path].defined else set()
            others = {use for use in uses if _ENTRIES.get(use.package, use.package) != family}
            if reaching := {use for use in others if self.ranks[use.package] <= rank}:
                low[test], above[test] = uses, reaching
            elif uses and uses == others:
                high[test] = uses
        reason = "包的上下取自 pyproject.toml 的 [tool.importlinter]，理由在 docs/explanation/testing.rst 的“放错了当场说”。"
        if low:
            said = [f"{self._told(path)} 住在 {family}/，单元测试只用得到 {family} 与它下面的包："]
            said += [f"  {test.function} 用到 {_listed(reaching)}" for test, reaching in above.items()]
            said += [f"搬到 tests/{self._owner(low.values())}/；要是只有一两句断言用到，把那几句分出来搬过去。", reason]
            yield next(iter(low)), "\n".join(said)
        if high:
            said = [f"{self._told(path)} 住在 {family}/，这几条单元测试却从头到尾没用到 {family}："]
            said += [f"  {test.function} 只用到 {_listed(uses)}，搬到 tests/{self._owner([uses])}/" for test, uses in high.items()]
            said += ["守的是那一家的约定：改那一家的人照“改哪个跑哪个”跑，它住在这里就碰不到。", reason]
            yield next(iter(high)), "\n".join(said)

    def _owner(self, used: Iterable[set[_Use]]) -> str:
        """该搬去的是用到的里面最上面的那一家；最上面有互不相识的两家，就是接缝。"""

        uses = set[_Use]().union(*used)
        top = min(self.ranks[use.package] for use in uses)
        owners = {_ENTRIES.get(use.package, use.package) for use in uses if self.ranks[use.package] == top}
        return owners.pop() if len(owners) == 1 else "seams"

    def _copied(self, path: Path) -> str | None:
        """它的辅助里，``tests/`` 别处已经有一模一样的。"""

        mine = self.files[path]
        found = [
            (helper, other)
            for helper in mine.helpers
            for other in self.files.values()
            if other is not mine and other.bare.get(helper.name) == mine.bare[helper.name]
        ]
        if not found:
            return None
        return "\n".join(self._kept_once(path, helper, other) for helper, other in found) + (
            "\n改了一处、另一处必须跟着改的，只留一份。手边有什么，见 docs/explanation/testing.rst 的“共用的夹具”。"
        )

    def _kept_once(self, path: Path, helper: _Definition, other: _File) -> str:
        said = f"{self._told(path)}:{helper.lineno} 的 {helper.name} 是第二份，{self._told(other.path)}:{other.defined[helper.name].lineno} 已经有一模一样的"
        family = self._family(path)
        if self._family(other.path) == "support":
            return f"{said}：从 {other.path.stem} 导入那一份。"
        if other.path.name == "conftest.py":
            return f"{said}：删掉这一份，直接用夹具。"
        fixture = _is_fixture(helper)
        if fixture and self._family(other.path) == family:
            return f"{said}：收进 tests/{family}/conftest.py。"
        return f"{said}：收进 tests/support/，两边都导入它。"

    def _uses(self, file: _File, name: str, seen: set[tuple[Path, str]] | None = None) -> set[_Use]:
        """一个函数（连同它用到的同文件的、``support/`` 里的辅助与夹具）用到了项目的哪些包。"""

        seen = set() if seen is None else seen
        if (file.path, name) in seen:
            return set()
        seen.add((file.path, name))
        node = file.defined[name]
        imported = file.imported | _imports(node)
        uses: set[_Use] = set()
        for used in _names(node, file):
            if used[0] in file.defined:
                uses |= self._uses(file, used[0], seen)
            elif used[0] in imported:
                uses |= self._through([*imported[used[0]].split("."), *used[1:]], seen)
        return uses

    def _through(self, parts: list[str], seen: set[tuple[Path, str]]) -> set[_Use]:
        """一个导入进来的名字：项目自己的，看它住在哪个包；``support/`` 的，接着看那个辅助用了什么。"""

        if len(parts) == 1:
            return set()
        if parts[0] == self.package:
            return {_Use(self.public.get(parts[1], parts[1]), ".".join(parts[:4]))}
        helper = self.files.get(self.root / "tests" / "support" / f"{parts[0]}.py")
        if helper is None or parts[1] not in helper.defined:
            return set()
        return {_Use(use.package, f"{use.name}（经 {parts[0]}.{parts[1]}）") for use in self._uses(helper, parts[1], seen)}


def _listed(uses: Iterable[_Use]) -> str:
    return "、".join(sorted({use.name for use in uses}))


def _public(stub: Path) -> dict[str, str]:
    """包根公开的名字各由哪个包定义：``from .keeper.kernel_object.kernel import Kernel as Kernel``、``from . import keeper as keeper``。"""

    imports = (node for node in ast.parse(stub.read_text(encoding="utf-8")).body if isinstance(node, ast.ImportFrom))
    return {alias.asname or alias.name: (node.module or alias.name).split(".")[0] for node in imports for alias in node.names}


def _top_level(node: ast.AST) -> Iterator[ast.stmt]:
    """模块一级的语句；写在 ``if``、``try``、``with`` 里的也是模块一级的名字。"""

    for child in ast.iter_child_nodes(node):
        if isinstance(child, ast.If | ast.Try | ast.With | ast.ExceptHandler):
            yield from _top_level(child)
        elif isinstance(child, ast.stmt):
            yield child


def _imports(node: ast.AST) -> dict[str, str]:
    """这一段里的导入：在这里叫什么，原来的全名。"""

    names: dict[str, str] = {}
    for found in ast.walk(node):
        if isinstance(found, ast.Import):
            # import a.b 绑定的是 a；import a.b as c 绑定的是 a.b。
            names |= {
                alias.asname or alias.name.split(".")[0]: alias.name if alias.asname else alias.name.split(".")[0] for alias in found.names
            }
        elif isinstance(found, ast.ImportFrom) and found.module:
            names |= {alias.asname or alias.name: f"{found.module}.{alias.name}" for alias in found.names}
    return names


def _names(node: ast.AST, file: _File) -> Iterator[list[str]]:
    """提到的名字，带点的拆开：``loommux.keeper.Kernel`` 是三段。参数只在它是同文件的夹具时才算。"""

    parts: list[str] = []
    start = node
    while isinstance(start, ast.Attribute):
        parts.append(start.attr)
        start = start.value
    if isinstance(start, ast.Name):
        yield [start.id, *reversed(parts)]
        return
    if isinstance(node, ast.arg) and _is_fixture(file.defined.get(node.arg)):
        yield [node.arg]
    for child in ast.iter_child_nodes(node):
        yield from _names(child, file)


def _is_fixture(node: ast.stmt | None) -> bool:
    return isinstance(node, _Definition) and any("fixture" in ast.unparse(decorator) for decorator in node.decorator_list)


def _bare(node: _Definition) -> str:
    copy = ast.parse(ast.unparse(node))
    for found in ast.walk(copy):
        if isinstance(found, _Definition) and ast.get_docstring(found) is not None:
            found.body = found.body[1:] or [ast.Pass()]
        if isinstance(found, ast.FunctionDef | ast.AsyncFunctionDef):
            found.returns = None
        if isinstance(found, ast.arg):
            found.annotation = None
    return ast.dump(copy)


_SAID = pytest.StashKey[list[str]]()


# trylast：testguards 在收集时照夹具补上层级的标记，-m、-k 也在这之前筛完。
@pytest.hookimpl(trylast=True)
def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    tests: dict[Chosen, pytest.Function] = {}
    for item in items:
        if isinstance(item, pytest.Function):
            unit = not any(item.get_closest_marker(layer) for layer in ("integration", "e2e"))
            # 参数化的一条只记第一组；写在类里的算在那个类名下。
            tests.setdefault(Chosen(item.path, item.function.__qualname__.split(".")[0], unit), item)
    if tests:
        for test, said in Homes(config.rootpath).complaints(list(tests)):
            tests[test].stash.setdefault(_SAID, []).append(said)


@pytest.hookimpl(tryfirst=True)
def pytest_runtest_call(item: pytest.Item) -> None:
    if said := item.stash.get(_SAID, None):
        pytest.fail("\n\n".join(said), pytrace=False)
