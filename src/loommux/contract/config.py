"""起守护进程的人在哪里说话：往上找最近的 ``.loommux/``（:ref:`配置：往上找最近的 .loommux/`）。

守护者（``serve``）读全部，命令行只读地址，所以它住在 ``contract``，只用标准库：命令行的导入闭包就是每次调用的启动成本。
每项设置的名字、类型、默认、意思与校验只在 :class:`Settings` 的字段上声明一处，启动时的校验、:func:`init` 写出的示例都取自它。
"""

from __future__ import annotations

import dataclasses
import inspect
import json
import runpy
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

DIRECTORY = ".loommux"
"""配置目录的名字。"""

LEVELS = ("debug", "info", "warning", "error")

type How = Literal["found", "named", "none"]

_HOST = "127.0.0.1"
_PORT = 8811


class ConfigError(ValueError):
    """配置目录或 ``config.py`` 不成立：消息说清是哪个文件、哪个名字、为什么。``serve`` 因此不启动，命令行因此不连。"""


def _text(value: object) -> str | None:
    return None if isinstance(value, str) and value else "要一段不空的文字"


def _port(value: object) -> str | None:
    ok = isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= 65535
    return None if ok else "要 0 到 65535 的整数"


def _policy(value: object) -> str | None:
    # 每一条筛选的形状由守护者照 selection.Filter 再校验（它要 pydantic，不进 contract）；这里只认外层。
    ok = isinstance(value, dict) and all(group in ("declared", "undeclared") and isinstance(rule, dict) for group, rule in value.items())
    return None if ok else '要一个字典：组（"declared"、"undeclared"）到一条筛选'


def _level(value: object) -> str | None:
    return None if value in LEVELS else f"要 {'、'.join(LEVELS)} 之一"


def _directory(value: object) -> str | None:
    return None if value is None or (isinstance(value, str) and value) else "要一个目录（文字），或 None"


def _boundary(value: object) -> str | None:
    # 认哪几种由平台说（守护者在绑端口之前按名字取，不认得的同样是配置不成立）；contract 不认识平台，这里只认形状。
    return None if value is None or (isinstance(value, str) and value) else "要一种边界的名字（文字），或 None"


def _days(value: object) -> str | None:
    ok = isinstance(value, int) and not isinstance(value, bool) and value >= 1
    return None if ok else "要至少 1 的整数"


def _setting(default: object, meaning: str, check: Callable[[object], str | None], *, example: tuple[str, object] | None = None) -> Any:  # noqa: ANN401 - 与 dataclasses.field() 一样，交回的东西在类型上当作字段自己的类型
    # 字段的 metadata 带着给起守护进程的人读的意思、校验（交回问题，没有问题时 None），与可选的一个例子（一句话、一个值）：
    # 默认值说明不了用法时，init 写出的示例里多一行照抄就能用的。可变的默认每次给一份新的。
    metadata = {"meaning": meaning, "check": check, "example": example}
    if isinstance(default, dict):
        return field(default_factory=dict, metadata=metadata)
    return field(default=default, metadata=metadata)


@dataclass(frozen=True)
class Settings:
    """一个配置目录说的设置；没说的取默认。"""

    host: str = _setting(_HOST, '守护者听在哪个地址；IPv6 也可以，例如 "::1"。', _text)
    port: int = _setting(_PORT, "端口；0 由系统挑一个空着的（托管它的程序配 serve --announce 读实际的那一个）。", _port)
    boundary: str | None = _setting(
        None,
        '每一生以什么为界。None 取这个操作系统的第一种：Linux 上是 "systemd_scope"，systemd 用户实例的一个 scope（一个 cgroup），\n'
        '回收收得掉一生派生的全部进程。没有 systemd 用户实例的 Linux（多数容器与云沙箱）写 "process_tree"：进程组加以 kernel 为根的进程树，\n'
        '用新会话逃出进程组、又过继走的进程（双重 fork）收不掉，看板上的内存偏多。macOS 上只有 "process_tree"，Windows 上只有 "job_object"（还没有译本）。\n'
        "选的那一种在这台机器上开不起来，守护者不启动，说出原话与别的选择。",
        _boundary,
        example=("例如没有 systemd 用户实例的容器里：", "process_tree"),
    )
    recycle_when: dict[str, dict[str, object]] = _setting(
        {},
        "自动回收：组名 → 一条筛选；默认 {}，什么都不自动收。\n"
        '组名两个："declared" 是有人声明过在场的那几家（MCP 会话、loommux attend、presence heartbeat 踩过的），'
        '"undeclared" 是没声明过的。\n'
        '一条筛选三个键："idle_minutes" 最后操作超过几分钟；"away_minutes" 这一家此刻没人按住、离开超过几分钟，只能写给 "declared"；\n'
        '"running" 在跑的怎样对待："exclude" 不收，"include" 也收，"only" 只收在跑的。\n'
        "两个时间至少写一个，不按它判的写 None；都写时两个都到了才收。\n"
        "这里写的是守护者启动时的那一份；运行中在页面上改，只活到守护者重启。",
        _policy,
        example=(
            "例如没人声明过在场的那几家，最后操作超过 4 小时的收掉，在跑的不收：",
            {"undeclared": {"idle_minutes": 240, "away_minutes": None, "running": "exclude"}},
        ),
    )
    log_level: str = _setting("info", f"终端上的日志从哪一级起印：{'、'.join(LEVELS)}。日志文件总是从 info 记起。", _level)
    log_dir: str | None = _setting(
        "logs", "日志文件的目录，相对路径按这个 .loommux/ 解析；None 不落盘。文件是 daemon.jsonl，JSON 一行一条。", _directory
    )
    log_keep_days: int = _setting(30, "日志过零点换一个文件；今天这一份之外，再留几份旧的。", _days)


SETTINGS = dataclasses.fields(Settings)
"""各项设置的字段，按声明的顺序：名字、默认，metadata 里是意思与校验。"""


def _default(setting: dataclasses.Field[Any]) -> object:
    return setting.default_factory() if setting.default is dataclasses.MISSING else setting.default  # pyright: ignore[reportCallIssue]


def address(host: str, port: int) -> str:
    """监听在 ``host:port`` 上的 HTTP 地址；IPv6 的地址加方括号。"""

    return f"http://{f'[{host}]' if ':' in host else host}:{port}"


def reachable(host: str, port: int) -> str:
    """同一台电脑上连到 ``host:port`` 的地址：通配地址换成对应的回环地址。

    通配地址听着本机的每一处，而 kernel、命令行与守护者在同一台电脑上，连回环就到
    （:ref:`kernel 里的 Kernels：每一生知道自己是谁、守护者在哪`）。
    """

    return address({"0.0.0.0": "127.0.0.1", "::": "::1"}.get(host, host), port)


URL = reachable(_HOST, _PORT)
"""没有配置目录时，命令行连的地址：``serve`` 默认听的那一个。"""


def find(start: Path) -> Path | None:
    """从 ``start`` 往上，第一个是目录的 ``.loommux``；一个都没有时 None。"""

    for place in (start, *start.parents):
        if (candidate := place / DIRECTORY).is_dir():
            return candidate
    return None


def locate(start: Path, named: str | None) -> tuple[Path | None, How]:
    """用哪个配置目录，以及它是怎样来的：点名的（相对路径按 ``start`` 解析）、往上找到的，或者没有。

    :raises ConfigError: 点名的不存在，或不是目录。
    """

    if named is None:
        found = find(start)
        return found, "none" if found is None else "found"
    directory = (start / named).resolve()
    if not directory.is_dir():
        raise ConfigError(f"配置目录 {directory} {'不是目录' if directory.exists() else '不存在'}")
    return directory, "named"


def _own(value: object) -> bool:
    # 配置文件也是一段小程序：导入的模块、定义的类与函数是它自己的，不是设置。
    return inspect.ismodule(value) or inspect.isclass(value) or inspect.isroutine(value)


def load(directory: Path | None) -> Settings:
    """``directory`` 里 ``config.py`` 说的设置，没说的取默认；没有目录或没有 ``config.py`` 时全是默认。

    执行一次 ``config.py``，模块级的普通名字就是设置：以 ``_`` 开头的、模块、类与函数不读，其余每个名字都要是一项设置。

    :raises ConfigError: ``config.py`` 执行时出错、有不认识的名字，或一项的值不对。
    """

    if directory is None or not (file := directory / "config.py").is_file():
        return Settings()
    try:
        namespace = runpy.run_path(str(file), run_name="loommux_config")
    except Exception as error:  # noqa: BLE001 - 配置文件里任何错都是“这份配置不成立”，原样转述给起守护进程的人
        raise ConfigError(f"{file} 执行时出错：{type(error).__name__}: {error}") from error
    declared = {setting.name: setting for setting in SETTINGS}
    said: dict[str, object] = {}
    for name, value in namespace.items():
        if name.startswith("_") or _own(value):
            continue
        setting = declared.get(name)
        if setting is None:
            raise ConfigError(f"{file}：不认识的设置 {name!r}；认得的有 {'、'.join(declared)}")
        if (problem := setting.metadata["check"](value)) is not None:
            raise ConfigError(f"{file}：{name} = {value!r} 不对，{problem}")
        said[name] = value
    return Settings(**said)  # pyright: ignore[reportArgumentType]


def startup_files(directory: Path | None) -> list[Path]:
    """``startup/`` 里的开机文件：名字以 ``.py``、``.ipy`` 结尾的，按名字的顺序；以 ``.`` 开头的不算（IPython profile 的约定）。"""

    if directory is None or not (startup := directory / "startup").is_dir():
        return []
    return sorted(
        (path for path in startup.iterdir() if path.is_file() and path.suffix in (".py", ".ipy") and not path.name.startswith(".")),
        key=lambda path: path.name,
    )


def log_file(directory: Path | None, settings: Settings) -> Path | None:
    """日志文件的路径；没有配置目录、或 ``log_dir`` 是 None 时不落盘。"""

    if directory is None or settings.log_dir is None:
        return None
    return directory / settings.log_dir / "daemon.jsonl"


_HEADER = '''\
"""守护者的配置：在这棵目录树里起守护进程，它往上找到的最近的 .loommux/ 就是这里；命令行在树里敲，也从这里读它听在哪里。

注释掉的那一行写的是默认值，不改就不用动；要改，去掉那一行前面的 # 再改值。以“例如”开头的那一句下面是一个例子，要用它，
去掉例子那一行的 #。

模块级的名字就是设置；以 _ 开头的名字、导入的模块、定义的函数与类是这个文件自己的，不读。出现任何一个不认识的名字，或者
值不对，守护者就不启动，原因写在 stderr。这个文件在守护者启动时读一次，改了要重启守护者。

startup/ 里名字以 .py、.ipy 结尾的文件是开机文件，按名字的顺序，每个 kernel 开机与重启时执行。有哪些文件，守护者启动时看
一次：加、删文件要重启守护者。文件的内容每个 kernel 开机时现读：改一个已有的文件，重启那个 kernel 就生效。
"""
'''


def _literal(value: object) -> str:
    # 写成照抄就能用的 Python：字符串用双引号（工作区的写法），别的照 repr；字典里的字符串一样。
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, dict):
        return "{" + ", ".join(f"{_literal(key)}: {_literal(item)}" for key, item in value.items()) + "}"
    return repr(value)


def _block(setting: dataclasses.Field[Any]) -> str:
    lines = [f"# {line}" for line in setting.metadata["meaning"].splitlines()]
    lines.append(f"# {setting.name} = {_literal(_default(setting))}")
    if (example := setting.metadata["example"]) is not None:
        sentence, value = example
        lines += [f"# {sentence}", f"# {setting.name} = {_literal(value)}"]
    return "\n".join(lines) + "\n"


def render() -> str:
    """``init`` 写出的 ``config.py``：每一项设置注释掉，上面一行是它的意思，写的是默认值；有例子的再接一行例子。"""

    return _HEADER + "\n" + "\n".join(_block(setting) for setting in SETTINGS)


_IGNORED = "logs/\n__pycache__/\n"


def init(directory: str | Path = ".") -> str:
    """在 ``directory`` 里建一个 ``.loommux/``：守护者的配置目录，像 ``git init``。

    建 ``config.py``（每一项设置都在，注释掉，上面一行是它的意思，写的是默认值）、空的 ``startup/``（开机文件放这里，名字以
    ``.py``、``.ipy`` 结尾的按名字的顺序执行）与 ``.gitignore``（``logs/`` 与 ``__pycache__/``）。已经在的文件一个不覆盖。
    ``directory`` 不存在时一并建出。

    在这棵树里起守护进程，它往上找到最近的 ``.loommux/``；命令行在树里敲，也从那里读守护者听在哪里。

    :param directory: 在哪里建；默认是此刻的工作目录。
    :returns: 每个文件一行：新建的，或原来就在的。
    """

    home = Path(directory).resolve() / DIRECTORY
    (home / "startup").mkdir(parents=True, exist_ok=True)
    lines: list[str] = []
    for name, text in (("config.py", render()), (".gitignore", _IGNORED)):
        path = home / name
        if path.exists():
            lines.append(f"原来就在 {path}")
        else:
            path.write_text(text, encoding="utf-8")
            lines.append(f"新建 {path}")
    lines.append(f"开机文件放在 {home / 'startup'}")
    return "\n".join(lines)
