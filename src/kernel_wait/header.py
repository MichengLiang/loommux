"""格子头：一格第一行的 ``%%kernel_wait``，说这一格的约定与等它的说法。

约定是交给哪个 kernel、要不要一次读完；等它的说法是等谁、最多多久、多久没动静算卡住。

写法与 IPython 的 cell magic 一样，可它不交给 IPython 解释（``docs/explanation/design.rst`` 的“格子头：提交与等待写在一起”）。
语法与每个选项的说明只写在这里一处，几个读者都用它，所以不会对语法各执一词：

* 守护者的 ``submit``、``look`` 读 ``--full-output``，记在槽位上；
* kernel 对象的 ``submit``、``look`` 用 :func:`same_kernel` 核对 ``--kernel``：别的门都经过它，指名的地方各不相同，核对只在这一处；
* kernel 里的转换器（本模块作为 IPython 扩展加载，``--ext kernel_wait.header``）化掉它；
* 观察者的 ``cell``、``look`` 读 ``--wait``、``--silence``、``--watch``；
* 命令行的 ``cell``、``look``、``wait`` 把收到的选项交给 :func:`parse`，帮助里的选项说明取自 :func:`options_help`；
  选项里的 ``--kernel`` 与位置参数 ``NAME`` 也用 :func:`same_kernel` 核对。

守护者一侧与命令行都导入本模块，所以模块顶层只用标准库：命令行是一次调用一个进程的信使，它的导入闭包就是每次调用的
启动成本（``docs/explanation/design.rst`` 的“命令行”）。IPython 的输入清理函数在读源码第一行时才导入，魔法在扩展加载时才注册。
"""

from __future__ import annotations

import argparse
import math
import shlex
from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal, NoReturn

if TYPE_CHECKING:
    from IPython.core.interactiveshell import InteractiveShell

MAGIC = "kernel_wait"
_PREFIX = f"%%{MAGIC}"

type Reader = Literal["cell", "look", "wait"]
"""谁在读这些选项：交一格（全部选项）、看一眼（不认 ``--watch``）、接着等（不认 ``--full-output``）。"""


class HeaderError(ValueError):
    """格子头的语法不对；消息说出哪里不对。"""


@dataclass(frozen=True)
class Header:
    """一个格子头说了什么；没说的为 None 或空：没有格子头的一格什么都没说。"""

    kernel: str | None = None
    full_output: bool = False
    wait: float | None = None
    silence: float | None = None
    watches: tuple[str, ...] = ()


class _Parser(argparse.ArgumentParser):
    # argparse 报错的办法是打印用法再退出进程：那会结束守护者或 kernel；语法错是一个要交回去的值。
    def error(self, message: str) -> NoReturn:
        raise HeaderError(message)


def _seconds(value: str) -> float:
    try:
        seconds = float(value)
    except ValueError:
        seconds = math.nan
    if not math.isfinite(seconds) or seconds <= 0:
        raise argparse.ArgumentTypeError(f"要一个正的秒数，收到 {value!r}")
    return seconds


# 只收选项，写全：argparse 默认的前缀匹配会把手误的 --wai 5 悄悄读成 --wait 5，位置参数会把漏了两个横杠的字读成
# 别的东西；两样都不收，写错就是错（loommux 的 cell_header.py 也这样）。默认值都是 None：没说与说了 10 秒是两回事，
# 观察者要分得出“参数与格子头都说了”。
# help 是每个选项唯一的说明：解析器、格子头的求助（%%kernel_wait?）与命令行的帮助都从这张表取。
_OPTIONS: dict[str, dict[str, Any]] = {
    "--kernel": {
        "metavar": "NAME",
        "help": "哪个 kernel：写完整的身份，子 kernel 写 小汤/build；别处已经指了名（句柄、路由的路径、命令行的 NAME）时只核对是不是同一台",
    },
    "--full-output": {"action": "store_true", "help": "醒来的那一页整段交付这一格的输出，不受 8,192 token 的上限"},
    "--wait": {"type": _seconds, "metavar": "SECONDS", "help": "最多等多久（默认 10 秒）"},
    "--silence": {"type": _seconds, "metavar": "SECONDS", "help": "等的那几样连续这么久没有动静就先回来（默认 10 秒）"},
    "--watch": {
        "action": "append",
        "default": [],
        "metavar": "NAME",
        "help": "等这个名字的监视（交一格时是这一格登记的那一个）；可以写几个，任何一个结束就醒",
    },
}

# 读者不认的选项与不认的缘由：写了就是语法不对，说出为什么。
_REFUSED: dict[Reader, dict[str, str]] = {
    "cell": {},
    "look": {"--watch": "一眼不认 --watch：一眼在子壳的线程里执行，监视不从一眼里登记；要等监视，交一格"},
    "wait": {"--full-output": "wait 不认 --full-output：要不要一次读完是那一格交的时候说的，等待只是迟一点去取"},
}


def _parser() -> _Parser:
    parser = _Parser(prog=_PREFIX, add_help=False, allow_abbrev=False)
    for flag, spec in _OPTIONS.items():
        parser.add_argument(flag, **spec)
    return parser


_PARSER = _parser()


def _arguments(line: str) -> str | None:
    """``line`` 是格子头时交出它的参数文本，否则 None。

    ``%%kernel_wait?`` 是 IPython 对这个魔法的求助，不是格子头，所以名字之后要么是空白，要么是行尾。
    """
    if not line.startswith(_PREFIX):
        return None
    rest = line[len(_PREFIX) :]
    if rest and not rest[0].isspace():
        return None
    return rest.strip()


def parse(arguments: Sequence[str], reader: Reader = "cell") -> Header:
    """把一串已经分好的参数（例如命令行收到的 ``--watch test --wait 900``）读成一个 ``Header``。

    与格子头同一个语法：选项写全、不收位置参数；``reader`` 不认的选项写了也是语法不对（见 :data:`Reader`）。

    :raises HeaderError: 语法不对，消息说出哪里不对。
    """
    options = _PARSER.parse_args(list(arguments))
    said = Header(
        kernel=options.kernel, full_output=options.full_output, wait=options.wait, silence=options.silence, watches=tuple(options.watch)
    )
    given = {"--full-output": said.full_output, "--watch": bool(said.watches)}
    for flag, why in _REFUSED[reader].items():
        if given[flag]:
            raise HeaderError(why)
    return said


def same_kernel(said: Header, name: str, *, named_by: str) -> None:
    """别处已经指了名（``name``，由 ``named_by`` 指出）时核对 ``--kernel``：没写或是同一台照常，指向另一台就拒。

    与 ``--wait`` 两处都写就拒不同：``--wait`` 是这一次调用挑的数，两个数不知道信哪个；``--kernel`` 指的是一台机器，指的是
    同一台就没有两个说法。MCP 门照格子头挑出 kernel 再交给它，挑的与核的读的是同一行。要挡的是一格写着交给一台、却落到
    另一台（``docs/explanation/design.rst`` 的“格子头”）。

    :raises ValueError: 两处指的不是同一台，消息写明各指哪一台。
    """

    if said.kernel is not None and said.kernel != name:
        raise ValueError(f"--kernel 写的是 {said.kernel}，{named_by}是 {name}：两处指的不是同一台")


def options_help(reader: Reader = "cell") -> str:
    """``reader`` 认得的选项与各自的说明，一行一个；格子头的求助与命令行的帮助都用它。"""

    lines = []
    for flag, spec in _OPTIONS.items():
        if flag in _REFUSED[reader]:
            continue
        name = f"{flag} {spec['metavar']}" if "metavar" in spec else flag
        lines.append(f"{name:<20} {spec['help']}")
    return "\n".join(lines)


def option_help(flag: str) -> str:
    """一个选项的说明，例如 ``option_help("--wait")``；MCP 门的 ``wait`` 工具用它说明与这个选项同义的结构化参数。"""

    return _OPTIONS[flag]["help"]


def _parse(arguments: str, reader: Reader = "cell") -> Header:
    try:
        tokens = shlex.split(arguments)
    except ValueError as exc:
        raise HeaderError(str(exc)) from exc
    return parse(tokens, reader)


def _first_line(lines: Sequence[str]) -> str | None:
    # IPython 认 cell magic 时看的那一行，由它自己的清理函数定：格子头前面有空行或缩进时，对两个读者要么都是格子头，
    # 要么都不是。只有读源码的守护者与 kernel 走到这里，命令行只用解析器，所以在这里才导入 IPython。
    from IPython.core.inputtransformer2 import leading_empty_lines, leading_indent

    cleaned = leading_indent(leading_empty_lines(list(lines)))
    return cleaned[0] if cleaned else None


def read(source: str, reader: Reader = "cell") -> Header:
    """读 ``source`` 第一行的格子头；没有格子头时是什么都没说的 ``Header()``。

    ``reader`` 是谁在读：看一眼的格子头写了 ``--watch`` 也是错，一眼在子壳的线程里执行，监视不从一眼里登记。

    :raises HeaderError: 第一行是格子头，可语法不对，或写了 ``reader`` 不认的选项。
    """
    line = _first_line(source.splitlines(keepends=True))
    arguments = None if line is None else _arguments(line)
    return Header() if arguments is None else _parse(arguments, reader)


def dissolve(lines: list[str]) -> list[str]:
    """kernel 里的输入转换：化掉第一行的格子头，正文就是这一格本身。

    不注册成 cell magic：cell magic 是同步的，执行正文只能嵌套 ``run_cell``，嵌套的跑不了顶层 ``await``。格子头换成一个
    空行，回溯的行号仍按写下的格子数；第二行是另一个 cell magic（例如 ``%%bash``）时，它要在第一行才认得，交出第二行起
    的正文，它的行号归它自己的解释器。语法不对或两行格子头时原样留着：IPython 把它当成 cell magic 交给同名的魔法，那里
    报出怎样写。IPython 可能把同一格转换不止一次，所以这是参数的纯函数。
    """
    if not lines or (arguments := _arguments(lines[0])) is None:
        return lines
    try:
        _parse(arguments)
    except HeaderError:
        return lines
    body = lines[1:]
    if body and _arguments(body[0]) is not None:
        return lines
    if body and body[0].startswith("%%"):
        return body
    return ["\n", *body]


HELP = f"""在格子的第一行说这一格的约定与等它的说法。

    {_PREFIX} [--kernel NAME] [--full-output] [--wait SECONDS] [--silence SECONDS] [--watch NAME]...

{options_help()}

一格只有一个格子头；下一行可以接另一个 cell magic，例如 %%bash。
"""


def _misread(line: str, cell: str) -> None:
    # 转换器原样留下的格子头才会到这里：语法不对，或者两行格子头。
    from IPython.core.error import UsageError

    try:
        _parse(line)
    except HeaderError as exc:
        raise UsageError(f"格子头 {_PREFIX} 写得不对：{exc}") from None
    raise UsageError(f"一格只有一个格子头，写在第一行；把选项都写在那一行，例如 {_PREFIX} --watch test --wait 900")


def _misplaced(line: str) -> None:
    # IPython 把不在第一行的 %%kernel_wait 读成名字带一个百分号的 line magic。
    from IPython.core.error import UsageError

    raise UsageError(f"{_PREFIX} 要写在格子的第一行")


def _one_percent(line: str) -> None:
    from IPython.core.error import UsageError

    raise UsageError(f"格子头写成 {_PREFIX}，两个百分号，写在格子的第一行")


def load_ipython_extension(shell: InteractiveShell) -> None:
    shell.input_transformers_cleanup.append(dissolve)
    _misread.__doc__ = HELP
    shell.magics_manager.register_function(_misread, "cell", MAGIC)
    shell.magics_manager.register_function(_misplaced, "line", f"%{MAGIC}")
    shell.magics_manager.register_function(_one_percent, "line", MAGIC)
