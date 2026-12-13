"""格子头：一格第一行的 ``%%loommux``，说这一格的约定与等它的说法。

约定是交给哪个 kernel、要不要一次读完；等它的说法是等谁、最多多久、多久没动静算卡住。

写法与 IPython 的 cell magic 一样，可它不交给 IPython 解释（:ref:`格子头：提交与等待写在一起`）。
语法与每个选项的说明只写在这里一处，几个读者都用它，所以不会对语法各执一词：

* 守护者的 ``submit``、``look`` 读 ``--full-output``，记在槽位上；
* 解析时照 :func:`loommux.contract.names.kernel_id_problem` 核对 ``--kernel`` 写的是不是号；kernel 对象的 ``submit``、``look``
  用 :func:`same_kernel` 核对它指的是不是自己：别的门都经过它，指名的地方各不相同，核对只在这一处；
* kernel 里的转换器（:mod:`loommux.in_kernel.header`，作为 IPython 扩展加载）化掉它；
* 观察者的 ``cell``、``look`` 读 ``--wait``、``--silence``、``--watch``；
* 命令行的 ``cell``、``look``、``wait`` 把收到的选项交给 :func:`parse`，帮助里的选项说明取自 :func:`options_help`，usage 行里的
  选项取自 :func:`usage`；选项里的 ``--kernel`` 与位置参数 ``KERNEL`` 也用 :func:`same_kernel` 核对。
* MCP 门收到写成了工具参数的说法时，用 :func:`options_for` 拼出该写的那几个选项，交回去。

守护者一侧与命令行都导入本模块，所以模块顶层只用标准库：命令行是一次调用一个进程的信使，它的导入闭包就是每次调用的
启动成本（:ref:`命令行：每一样公共能力一条命令`）。IPython 的输入清理函数在读源码第一行时才导入。
"""

from __future__ import annotations

import argparse
import math
import shlex
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal, NoReturn

from loommux.contract.names import kernel_id_problem

MAGIC = "loommux"

PREFIX = f"%%{MAGIC}"

type Reader = Literal["cell", "look", "wait"]
"""谁在读这些选项：交一格（全部选项）、看一眼（不认 ``--watch``）、接着等（不认 ``--full-output``）。"""


class HeaderError(ValueError):
    """格子头的语法不对；消息说出哪里不对。"""


class KernelMismatchError(ValueError):
    """格子头的 ``--kernel`` 指的与别处指的不是同一台。"""


class SaidTwiceError(ValueError):
    """同一个说法参数与格子头都写了。"""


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


def kernel_id(value: str) -> str:
    """argparse 的 ``type``：写的不是号就是用法错，当场说出号怎样写，不去目录里找。格子头的 ``--kernel`` 与命令行的 ``KERNEL`` 都用它。"""

    if (problem := kernel_id_problem(value)) is not None:
        raise argparse.ArgumentTypeError(problem)
    return value


# 只收选项，写全：argparse 默认的前缀匹配会把手误的 --wai 5 悄悄读成 --wait 5，位置参数会把漏了两个横杠的字读成
# 别的东西；两样都不收，写错就是错（loommux 0.4 的 cell_header.py 也这样）。默认值都是 None：没说与说了 10 秒是两回事，
# 观察者要分得出“参数与格子头都说了”。
# help 是每个选项唯一的说明：解析器、格子头的求助（%%loommux?）与命令行的帮助都从这张表取。
# 说明只写三个读者共有的意思：cell、look、wait 都对一台 kernel 操作，--kernel 说的就是哪一台（:ref:`说明：一份正文，各扇门各自读`）。
# dest 是同一个说法写成 Python 参数时的名字（loommux.cell、look、wait 的参数）；没写的，就是选项的名字。
_OPTIONS: dict[str, dict[str, Any]] = {
    "--kernel": {
        "type": kernel_id,
        "metavar": "KERNEL",
        "help": "哪一台 kernel：写它的号，组里的写完整的号，例如 7/2",
    },
    "--full-output": {"action": "store_true", "help": "这一格的输出整段交回，不受 8,192 token 的上限"},
    "--wait": {"type": _seconds, "dest": "timeout", "metavar": "SECONDS", "help": "这一次最多等多久（默认 10 秒）"},
    "--silence": {"type": _seconds, "metavar": "SECONDS", "help": "等的那一格或监视连续这么久没有新输出就先回来（默认 10 秒）"},
    "--watch": {
        "action": "append",
        "dest": "watches",
        "default": [],
        "metavar": "NAME",
        "help": "等这个名字的监视；可以写几个，任何一个结束就醒",
    },
}

# 读者不认的选项与不认的缘由：写了就是语法不对，说出为什么。
_REFUSED: dict[Reader, dict[str, str]] = {
    "cell": {},
    "look": {"--watch": "一眼不认 --watch：一眼在子壳的线程里执行，监视不从一眼里登记；要等监视，交一格"},
    "wait": {"--full-output": "wait 不认 --full-output：要不要一次读完是那一格交的时候说的，等待只是迟一点去取"},
}


def _parser() -> _Parser:
    parser = _Parser(prog=PREFIX, add_help=False, allow_abbrev=False)
    for flag, spec in _OPTIONS.items():
        parser.add_argument(flag, **spec)
    return parser


_PARSER = _parser()


def arguments_of(line: str) -> str | None:
    """``line`` 是格子头时交出它的参数文本，否则 None。

    ``%%loommux?`` 是 IPython 对这个魔法的求助，不是格子头，所以名字之后要么是空白，要么是行尾。
    """
    if not line.startswith(PREFIX):
        return None
    rest = line[len(PREFIX) :]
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
        kernel=options.kernel,
        full_output=options.full_output,
        wait=options.timeout,
        silence=options.silence,
        watches=tuple(options.watches),
    )
    given = {"--full-output": said.full_output, "--watch": bool(said.watches)}
    for flag, why in _REFUSED[reader].items():
        if given[flag]:
            raise HeaderError(why)
    return said


def same_kernel(said: Header, kernel: str, *, named_by: str) -> None:
    """别处已经指了一台（``kernel``，由 ``named_by`` 指出）时核对 ``--kernel``：没写或是同一台照常，指向另一台就拒。

    与 ``--wait`` 两处都写就拒不同：``--wait`` 是这一次调用挑的数，两个数不知道信哪个；``--kernel`` 指的是一台机器，指的是
    同一台就没有两个说法。MCP 门照格子头挑出 kernel 再交给它，挑的与核的读的是同一行。要挡的是一格写着交给一台、却落到
    另一台。

    :raises KernelMismatchError: 两处指的不是同一台，消息写明各指哪一台。
    """

    if said.kernel is not None and said.kernel != kernel:
        raise KernelMismatchError(f"--kernel 写的是 {said.kernel}，{named_by}是 {kernel}：两处指的不是同一台")


def options_help(reader: Reader = "cell") -> str:
    """``reader`` 认得的选项与各自的说明，一行一个；格子头的求助与命令行的帮助都用它。"""

    lines = []
    for flag, spec in _OPTIONS.items():
        if flag in _REFUSED[reader]:
            continue
        name = f"{flag} {spec['metavar']}" if "metavar" in spec else flag
        lines.append(f"{name:<20} {spec['help']}")
    return "\n".join(lines)


def usage(reader: Reader = "cell") -> str:
    """``reader`` 认得的选项写成 usage 行的样子，例如 ``[--wait SECONDS] [--watch NAME]...``；命令行的 usage 行用它。

    命令行不把这些选项声明给 argparse（选项交给 :func:`parse`），argparse 就写不出它们；照这张表写，说明仍只有一处。
    """

    parts = []
    for flag, spec in _OPTIONS.items():
        if flag in _REFUSED[reader]:
            continue
        part = f"[{flag} {spec['metavar']}]" if "metavar" in spec else f"[{flag}]"
        parts.append(f"{part}..." if spec.get("action") == "append" else part)
    return " ".join(parts)


def option_help(flag: str) -> str:
    """一个选项的说明，例如 ``option_help("--wait")``；MCP 门的 ``wait`` 工具用它说明与这个选项同义的结构化参数。"""

    return _OPTIONS[flag]["help"]


def options_for(arguments: Mapping[str, object], reader: Reader) -> list[str] | None:
    """写成了参数的说法，换成格子头里该写的选项，例如 ``{"timeout": 30}`` 是 ``["--wait", "30"]``；没有一样是格子头说得出的为 None。

    认参数名，也认选项自己的名字（``wait``、``watch``）。值说的就是默认（``False``、``None``、空的列表）的不用写，所以可能是空的。
    值原样照抄，对不对由 :func:`parse` 判。

    :raises HeaderError: 写了 ``reader`` 不认的选项，消息说出为什么。
    """

    known = False
    options: list[str] = []
    for flag, spec in _OPTIONS.items():
        own = flag.removeprefix("--").replace("-", "_")
        given = [arguments[name] for name in dict.fromkeys((spec.get("dest", own), own)) if name in arguments]
        known = known or bool(given)
        values = [value for value in given if value is not None and value is not False and value != []]
        if not values:
            continue
        if (why := _REFUSED[reader].get(flag)) is not None:
            raise HeaderError(why)
        options += _written(flag, spec, values[0])
    return options if known else None


def _written(flag: str, spec: Mapping[str, Any], value: object) -> list[str]:
    """一个选项与它的值写成格子头里的几个词：开关只写选项，可以写几个的一个一个写。"""

    match spec.get("action"):
        case "store_true":
            return [flag]
        case "append" if isinstance(value, list | tuple):
            return [word for each in value for word in (flag, str(each))]
        case _:
            return [flag, str(value)]


def parse_text(arguments: str, reader: Reader = "cell") -> Header:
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
    arguments = None if line is None else arguments_of(line)
    return Header() if arguments is None else parse_text(arguments, reader)


def head(source: str) -> str:
    """``source`` 里格子头以后第一行有字的，去掉两头的空白；没有这样的一行时是空字符串。一列格子里认一格靠它，格子头在每格都差不多。"""

    # 格子头前面的空行与缩进 IPython 也跳过（_first_line），所以第一行有字的就是它看的那一行。
    lines = [line.strip() for line in source.splitlines() if line.strip()]
    if lines and arguments_of(lines[0]) is not None:
        del lines[0]
    return lines[0] if lines else ""


HELP = f"""在格子的第一行说这一格的约定与等它的说法。

    {PREFIX} [--kernel KERNEL] [--full-output] [--wait SECONDS] [--silence SECONDS] [--watch NAME]...

{options_help()}

一格只有一个格子头；下一行可以接另一个 cell magic，例如 %%bash。
"""
