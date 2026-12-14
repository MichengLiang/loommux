"""运行时副本：把 Hypermorph、docparts 的两个模块与圈点同步进 ``vendor/``，或核对它们与账本一致。

loommux 运行时要的这三样都没有发布，发出去的 wheel 带着它们的副本（:doc:`/explanation/distribution`）。副本从各自仓库的一个提交取，
不读工作区：账本 ``vendor/vendored.json`` 记着每个来源的仓库、提交、取哪些（``take``）与明写不取的（``leave``），每个文件的哈希，
以及副本要的第三方依赖。副本里不改，缺陷回上游修，修好、提交以后再同步。

在项目根运行::

    python scripts/vendor.py sync                       # 三个来源各跟到自己仓库的 HEAD，重写 vendor/ 与账本
    python scripts/vendor.py sync --commit docparts=…   # 某个来源跟到指定的提交
    python scripts/vendor.py check                      # 离线：vendor/ 与账本逐一相符，副本之间的导入都落在副本里
    python scripts/vendor.py verify                     # 从账本记下的提交重新推出副本，与 vendor/ 比（要上游的仓库）

``check`` 不碰上游：门禁里由 ``tests/repository/test_vendor.py`` 跑，CI 上（``.github/workflows/ci.yml``）也跑，公开仓库上来的拉取请求改了副本，
在那里报出来。``verify`` 要上游的仓库，同步与审读时在工作台里用。
"""

from __future__ import annotations

import argparse
import ast
import hashlib
import json
import re
import runpy
import subprocess
import sys
import tempfile
import tomllib
import zipfile
from collections import Counter
from collections.abc import Iterator, Mapping
from email.parser import HeaderParser
from pathlib import Path, PurePosixPath
from typing import Any

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

ROOT = Path(__file__).resolve().parents[1]
VENDOR = ROOT / "vendor"
LEDGER = VENDOR / "vendored.json"

# 副本里的路径（相对 vendor/）→（它在来源里的位置，写成“<来源>/<路径>”；字节）。
type Copies = dict[str, tuple[str, bytes]]

# 只按 extras 取舍的环境标记。别的条件（平台、Python 版本）要原样留给装 wheel 的那台机器判断，这里拆不开，遇到就停下让人处理。
_ONLY_EXTRA = re.compile(r"""extra == (["'])([^"']+)\1""")


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _git(repository: Path, *arguments: str) -> bytes:
    return subprocess.run(["git", "-C", str(repository), *arguments], check=True, capture_output=True, timeout=60).stdout


def _repository(spec: Mapping[str, Any]) -> Path:
    # 账本里的仓库路径相对账本所在的目录，与 web/vendored.json 一样。
    return (VENDOR / spec["repository"]).resolve()


def _left(spec: Mapping[str, Any], path: str) -> bool:
    """这个路径（来源里的写法）是不是账本明写不取的：``leave`` 里以 ``/`` 结尾的是整个目录。"""

    return any(path == leave or (leave.endswith("/") and path.startswith(leave)) for leave in spec.get("leave", []))


def _from_git(name: str, spec: Mapping[str, Any], commit: str) -> Copies:
    """按 ``take`` 从这个提交取文件：``from`` 以 ``/`` 结尾是整个目录，否则是一个文件；``leave`` 里的不取。"""

    repository = _repository(spec)
    copies: Copies = {}
    for take in spec["take"]:
        origin, target = take["from"], take["to"]
        if origin.endswith("/"):
            # -z 交出原始路径，中文与空格不受 core.quotePath 影响。
            listed = _git(repository, "ls-tree", "-r", "-z", "--name-only", commit, "--", origin).decode().split("\0")
            pairs = [(target + path.removeprefix(origin), path) for path in listed if path]
        else:
            pairs = [(target, origin)]
        for local, path in pairs:
            if _left(spec, path):
                continue
            copies[local] = (f"{name}/{path}", _git(repository, "show", f"{commit}:{path}"))
    return copies


def _delivery(spec: Mapping[str, Any], commit: str, scratch: Path) -> Path:
    """用来源自己的交付脚本把这个提交打成 wheel，交回 wheel 的路径。

    Hypermorph 的交付件从提交导出、页面已经构建好、同一个提交逐字节相同（它的 ``maintenance/build-and-check.rst`` 的“交付到别处”）：
    wheel 里该装什么由它自己的打包配置定过一次，这里不另写一份清单。
    """

    deliver = runpy.run_path(str(_repository(spec) / spec["delivery"]), run_name="vendored_delivery")
    built = deliver["deliver"](scratch, reading=False, commit=deliver["revision"](commit))
    return next(path for path in built if path.suffix == ".whl")


def _from_wheel(name: str, spec: Mapping[str, Any], wheel: Path) -> Copies:
    copies: Copies = {}
    with zipfile.ZipFile(wheel) as archive:
        members = [member for member in archive.namelist() if not member.endswith("/")]
        for take in spec["take"]:
            origin, target = take["from"], take["to"]
            for member in members:
                if (member == origin or (origin.endswith("/") and member.startswith(origin))) and not _left(spec, member):
                    copies[target + member.removeprefix(origin)] = (f"{name}/{member}", archive.read(member))
    return copies


def _needed_extras(name: str) -> set[str]:
    """loommux 在工作台里依赖这个来源的那一条（``pyproject.toml`` 里）用了哪几组 extras：副本要带的就是它们要的第三方依赖。"""

    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    groups = pyproject.get("dependency-groups", {}).values()
    for item in [*pyproject["project"].get("dependencies", []), *(item for group in groups for item in group)]:
        if isinstance(item, str) and canonicalize_name((requirement := Requirement(item)).name) == canonicalize_name(name):
            return set(requirement.extras)
    raise SystemExit(f"pyproject.toml 里没有依赖 {name} 的那一条：不知道副本要它的哪几组 extras")


def _requires(name: str, wheel: Path, vendored: set[str]) -> list[str]:
    """副本要的第三方依赖：wheel 的 ``Requires-Dist`` 按 loommux 用的 extras 取舍，去掉同样随 wheel 带走的来源，照原文记。"""

    with zipfile.ZipFile(wheel) as archive:
        metadata = archive.read(next(member for member in archive.namelist() if member.endswith(".dist-info/METADATA"))).decode()
    extras = _needed_extras(name)
    found: dict[str, None] = {}
    for line in HeaderParser().parsestr(metadata).get_all("Requires-Dist") or []:
        written, _, marker = (part.strip() for part in line.partition(";"))
        if canonicalize_name(Requirement(written).name) in vendored:
            continue
        if marker:
            if not (only := _ONLY_EXTRA.fullmatch(marker)):
                raise SystemExit(f"{name} 的依赖 {line!r} 带着 extras 以外的条件：副本的依赖怎样写，要人来定")
            if only.group(2) not in extras:
                continue
        found[written] = None
    return list(found)


def derive(name: str, spec: Mapping[str, Any], commit: str, scratch: Path, vendored: set[str]) -> tuple[Copies, dict[str, Any]]:
    """从这个提交推出一个来源的副本，连同要记进账本的来历（交付件、要的第三方依赖）。``vendored`` 是全部来源的名字。"""

    if "delivery" not in spec:
        return _from_git(name, spec, commit), {}
    wheel = _delivery(spec, commit, scratch)
    facts = {"wheel": {"file": wheel.name, "sha256": digest(wheel.read_bytes())}, "requires": _requires(name, wheel, vendored)}
    return _from_wheel(name, spec, wheel), facts


def _files(vendor: Path) -> Iterator[str]:
    """``vendor`` 下的副本文件（不含账本），相对 ``vendor``。"""

    for path in sorted(vendor.rglob("*")):
        if path.is_file() and path != vendor / LEDGER.name:
            yield path.relative_to(vendor).as_posix()


def _modules(vendor: Path) -> set[str]:
    """副本里有的模块与包，写成点分名。"""

    modules = set()
    for file in _files(vendor):
        path = PurePosixPath(file)
        if path.suffix in (".py", ".pyi"):
            parts = path.with_suffix("").parts
            modules.add(".".join(parts[:-1] if parts[-1] == "__init__" else parts))
    return modules


def _imported(node: ast.Import | ast.ImportFrom, package: list[str]) -> list[tuple[str, str | None]]:
    """一条导入语句导入了什么：``import x.y`` 是（``x.y``，None），``from x import y`` 是（``x``，``y``），相对导入换成绝对的。"""

    if isinstance(node, ast.Import):
        return [(alias.name, None) for alias in node.names]
    base = node.module or ""
    if node.level:
        anchor = package[: len(package) - node.level + 1]
        base = ".".join([*anchor, *([base] if base else [])])
    return [(base, alias.name) for alias in node.names]


def _bound(statements: list[ast.stmt]) -> Iterator[str]:
    """模块顶层绑定的名字：定义、赋值、导入与 ``__all__`` 里写的；进 ``if``、``try``、``with``，不进函数与类。"""

    for statement in statements:
        if isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            yield statement.name
        elif isinstance(statement, ast.TypeAlias):
            yield statement.name.id
        elif isinstance(statement, (ast.Import, ast.ImportFrom)):
            yield from ((alias.asname or alias.name).split(".")[0] for alias in statement.names)
        elif isinstance(statement, (ast.Assign, ast.AnnAssign)):
            targets = statement.targets if isinstance(statement, ast.Assign) else [statement.target]
            for target in targets:
                yield from (node.id for node in ast.walk(target) if isinstance(node, ast.Name))
            if isinstance(statement.value, (ast.List, ast.Tuple)) and any(isinstance(t, ast.Name) and t.id == "__all__" for t in targets):
                yield from (item.value for item in statement.value.elts if isinstance(item, ast.Constant) and isinstance(item.value, str))
        else:
            for field in ("body", "orelse", "finalbody"):
                yield from _bound([child for child in getattr(statement, field, []) if isinstance(child, ast.stmt)])
            for handler in getattr(statement, "handlers", []):
                yield from _bound(handler.body)


def _defines(vendor: Path, module: str) -> set[str]:
    """这个模块在副本里顶层绑定的名字（``.py`` 与 ``.pyi`` 都算：lazy-loader 的包把名字写在存根里）。"""

    base = vendor / module.replace(".", "/")
    names: set[str] = set()
    for path in (base.with_suffix(".py"), base.with_suffix(".pyi"), base / "__init__.py", base / "__init__.pyi"):
        if path.is_file():
            names.update(_bound(ast.parse(path.read_bytes(), filename=str(path)).body))
    return names


def _left_out(sources: Mapping[str, Any]) -> set[str]:
    """账本明写不取的那几处，换成副本里的点分模块名（``leave`` 写的是来源里的路径，经 ``take`` 换到副本里）。"""

    modules = set()
    for spec in sources.values():
        for leave in spec.get("leave", []):
            for take in spec.get("take", []):
                origin = take["from"]
                if origin.endswith("/") and leave.startswith(origin):
                    local = PurePosixPath((take["to"] + leave.removeprefix(origin)).rstrip("/"))
                    modules.add(".".join(local.with_suffix("").parts if local.suffix in (".py", ".pyi") else local.parts))
    return modules


def _inside(target: str, modules: set[str]) -> bool:
    return any(target == module or target.startswith(module + ".") for module in modules)


def _resolves(vendor: Path, module: str, name: str | None, modules: set[str], defined: dict[str, set[str]]) -> bool:
    """一条导入落在副本里：``import x`` 要 x 是副本里的模块；``from x import y`` 要 ``x.y`` 是模块，或 y 是 x 顶层绑定的名字。"""

    if name is None:
        return module in modules
    if f"{module}.{name}" in modules:
        return True
    if module not in modules:
        return False
    # x 定义了 __getattr__（lazy-loader 的写法）时名字由它给，不再追。
    names = defined.setdefault(module, _defines(vendor, module))
    return name == "*" or name in names or "__getattr__" in names


def unresolved(vendor: Path, sources: Mapping[str, Any]) -> list[str]:
    """副本之间的导入：导入的是哪个来源的模块，那个模块就要在副本里。

    只带了一部分的来源（docparts 只有两个模块）最容易漏：上游哪天多导入了一个模块，工作台里照样能用（那里是完整的包），离开工作台就是
    ``ModuleNotFoundError``。第三方的导入不在这里查：可选的 extras 本来就只在装了它们时才导入。

    存根（``.pyi``）登记的、账本明写不取的子模块不算缺：lazy-loader 的存根只是登记，有人访问那个属性时才导入（Hypermorph 的存根登记着
    不取的 ``examples``）。``.py`` 里导入不取的那几处照报：那是运行时真会走到的导入。
    """

    modules = _modules(vendor)
    left = _left_out(sources)
    defined: dict[str, set[str]] = {}
    problems = []
    for file in _files(vendor):
        path = PurePosixPath(file)
        if path.suffix not in (".py", ".pyi"):
            continue
        package = list(path.parts[:-1])
        for node in ast.walk(ast.parse((vendor / file).read_bytes(), filename=file)):
            if not isinstance(node, (ast.Import, ast.ImportFrom)):
                continue
            for module, name in _imported(node, package):
                target = module if name is None else f"{module}.{name}"
                if module.split(".")[0] not in sources or (path.suffix == ".pyi" and _inside(target, left)):
                    continue
                if not _resolves(vendor, module, name, modules, defined):
                    problems.append(f"vendor/{file}:{node.lineno} 导入 {target}，副本里没有")
    return problems


def check(vendor: Path = VENDOR) -> list[str]:
    """离线核对：账本里的每个副本都在、逐字节相同；``vendor`` 下没有账本以外的文件；副本之间的导入都落在副本里。"""

    ledger = json.loads((vendor / LEDGER.name).read_text(encoding="utf-8"))
    problems = []
    listed = {copy["file"]: copy for copy in ledger["copies"]}
    for file, copy in listed.items():
        path = vendor / file
        if not path.is_file():
            problems.append(f"vendor/{file} 不在了，账本说它拷自 {copy['from']}")
        elif digest(path.read_bytes()) != copy["sha256"]:
            problems.append(f"vendor/{file} 与 {copy['from']} 不再逐字节相同：副本里不改，缺陷回上游修，修好以后再同步")
    problems += [f"vendor/{file} 不在账本里：副本只由同步写" for file in _files(vendor) if file not in listed]
    return problems + unresolved(vendor, ledger["sources"])


def _uncommitted(spec: Mapping[str, Any]) -> list[str]:
    """来源仓库里、要取的那几处没提交的改动：副本从提交取，它们不在副本里，同步前要让人知道。"""

    paths = ["."] if "delivery" in spec else [take["from"] for take in spec["take"]]
    status = _git(_repository(spec), "status", "--porcelain", "--", *paths).decode()
    return [line for line in status.splitlines() if line]


def sync(pins: Mapping[str, str]) -> list[str]:
    """每个来源跟到 ``pins`` 里给的提交（没给的跟到它仓库的 HEAD），重写 ``vendor/`` 与账本；交回给人看的报告。"""

    ledger = json.loads(LEDGER.read_text(encoding="utf-8"))
    previous = {copy["file"]: copy["sha256"] for copy in ledger["copies"]}
    report: list[str] = []
    copies: list[dict[str, str]] = []
    with tempfile.TemporaryDirectory(prefix="loommux-vendor-") as scratch:
        for name, spec in list(ledger["sources"].items()):
            commit = _git(_repository(spec), "rev-parse", "--verify", f"{pins.get(name, 'HEAD')}^{{commit}}").decode().strip()
            report += [
                f"{name}：{(spec.get('commit') or '无')[:8]} → {commit[:8]}",
                *(f"  没提交、不在副本里：{line}" for line in _uncommitted(spec)),
            ]
            derived, facts = derive(name, spec, commit, Path(scratch) / name, set(ledger["sources"]))
            # 提交号紧跟仓库：读账本的人先看到这一份从哪里、哪一次来。
            rest = {key: value for key, value in spec.items() if key != "commit"}
            ledger["sources"][name] = {"repository": spec["repository"], "commit": commit, **rest, **facts}
            changed: Counter[str] = Counter()
            for file, (origin, data) in derived.items():
                changed["新增" if file not in previous else "更新" if previous[file] != digest(data) else "未变"] += 1
                (VENDOR / file).parent.mkdir(parents=True, exist_ok=True)
                (VENDOR / file).write_bytes(data)
                copies.append({"file": file, "from": origin, "sha256": digest(data)})
            report.append("  " + "、".join(f"{kind} {count}" for kind, count in changed.items()))
    kept = {copy["file"] for copy in copies}
    for file in [file for file in _files(VENDOR) if file not in kept]:
        (VENDOR / file).unlink()
        report.append(f"  删除 {file}")
    for directory in sorted((path for path in VENDOR.rglob("*") if path.is_dir()), reverse=True):
        if not any(directory.iterdir()):
            directory.rmdir()
    ledger["copies"] = sorted(copies, key=lambda copy: copy["file"])
    LEDGER.write_text(json.dumps(ledger, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return report


def verify() -> list[str]:
    """从账本记下的提交重新推出每个来源的副本，与账本逐一比：账本上的提交号是不是这些字节的来历。"""

    ledger = json.loads(LEDGER.read_text(encoding="utf-8"))
    recorded = {copy["file"]: copy["sha256"] for copy in ledger["copies"]}
    problems = []
    derived: dict[str, str] = {}
    with tempfile.TemporaryDirectory(prefix="loommux-vendor-") as scratch:
        for name, spec in ledger["sources"].items():
            copies, facts = derive(name, spec, spec["commit"], Path(scratch) / name, set(ledger["sources"]))
            problems += [f"{name} 的 {key} 与账本不同：重新推出的是 {value}" for key, value in facts.items() if spec.get(key) != value]
            derived.update({file: digest(data) for file, (_, data) in copies.items()})
    for file in sorted(derived.keys() | recorded.keys()):
        if file not in recorded:
            problems.append(f"vendor/{file} 从账本的提交推得出，账本里却没有")
        elif file not in derived:
            problems.append(f"vendor/{file} 在账本里，从账本的提交推不出")
        elif derived[file] != recorded[file]:
            problems.append(f"vendor/{file} 与从账本的提交推出的不同")
    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="vendor.py", description="同步运行时副本，或核对它们与账本一致。")
    commands = parser.add_subparsers(dest="command", required=True)
    syncing = commands.add_parser("sync", help="各来源跟到仓库的 HEAD（或 --commit 给的提交），重写 vendor/ 与账本")
    syncing.add_argument("--commit", action="append", default=[], metavar="来源=提交", help="这个来源跟到这个提交；可以写几次")
    commands.add_parser("check", help="离线：vendor/ 与账本逐一相符，副本之间的导入都落在副本里")
    commands.add_parser("verify", help="从账本记下的提交重新推出副本，与账本比（要上游的仓库）")
    arguments = parser.parse_args(argv)
    if arguments.command == "sync":
        print("\n".join(sync(dict(pin.split("=", 1) for pin in arguments.commit))))
    problems = verify() if arguments.command == "verify" else check()
    print("\n".join(problems) if problems else "副本与 vendor/vendored.json 一致。")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
