"""命令行 ``kernel-wait``：一位信使，每次调用一个请求。

守护者的每一样公共能力都有一条命令（``docs/explanation/design.rst`` 的“命令行：每一样公共能力一条命令”）。读的人里有只有
Bash 的 Agent：每次调用是一个新进程，什么都留不住，所以每次带上地址与 kernel 的名字。命令行把这一次的话递到守护者的门上、
把回答带回来，自己不留也不等；等待与画页住在门里那位观察者身上。来路三种：

* 对象的命令（``daemon``、``board``、``presence``、``kernel NAME``）由 Hypermorph 的一次性终端投影挂上，命令树读随包的生成物
  ``oneshot.json``，帮助不连服务；
* 观察者那一侧的 ``cell``、``look``、``wait`` 打门上的三条路由，交回的那一页原样写到 stdout。帮助是同名函数的 docstring
  （随包的 ``help.json``），选项是格子头的语法（``header.parse``），说明都不在这里另写一份；
* ``attend`` 按住门上的 ``attend`` 路由：常驻，连接开着就算有人在（在场的另一种踩法，点一下是 ``presence heartbeat``）；
* ``serve`` 是宿主，走到它时才导入 ``kernel_wait.serving``。

本模块顶层只导入标准库、运行器与格子头的解析器：它的导入闭包就是每次调用的启动成本。两份生成物由
``scripts/export_terminal.py`` 从源码写出，测试核对它们与源码一致。
"""

from __future__ import annotations

import argparse
import http.client
import json
import os
import sys
from collections.abc import Sequence
from functools import partial
from pathlib import Path
from urllib.parse import quote, urlsplit

from hypermorph.oneshot.runner import Exit, OneShotProjection, post

from kernel_wait.contract import header
from kernel_wait.contract.header import Reader
from kernel_wait.contract.names import BOARD_ID, DAEMON_ID, NAME_VARIABLE, PRESENCE_ID, URL_VARIABLE

URL = "http://127.0.0.1:8811"
"""环境里没有 ``KERNEL_WAIT_URL`` 时 ``--url`` 的默认值：``serve`` 默认听的那个地址。在 kernel 里不退回它。"""

_HERE = Path(__file__).parent
_RAW = argparse.RawDescriptionHelpFormatter

# 根上的两个选项；写在子命令后面的选项交给那条命令自己，不在这里认。
_ROOT_OPTIONS = ("--url", "--caller")
# 观察者三条自己声明的选项：写在名字前面也认得，不当成误写在名字前面的格子头选项。
_LEAF_OPTIONS = ("-h", "--help", "--source")


def _summary(text: str | None) -> str | None:
    return text.strip().splitlines()[0] if text and text.strip() else None


def _fail(message: str, code: int) -> int:
    print(message, file=sys.stderr)
    return code


def _address(said: argparse.Namespace) -> str | None:
    """守护者的地址；在守护者没有交出地址的 kernel 里为 None。

    在 kernel-wait 的 kernel 里起的命令行，环境里有守护者交给那一生的地址与名字：不带 --url 就连托管它的守护者
    （docs/explanation/design.rst 的“kernel 里的 Kernels”）。环境里有名字没有地址，是“我在一个 kernel 里，它的守护者没有
    交出地址”：默认的 8811 上可能是另一个守护者，按下的命令会落在别人的 kernel 上（实测），所以不退回它。空的环境变量
    当作没设。
    """

    url = said.url or os.environ.get(URL_VARIABLE) or None
    if url is None and not os.environ.get(NAME_VARIABLE):
        return URL
    return url


def _source(said: argparse.Namespace) -> str | None:
    text = sys.stdin.read() if said.source is None else said.source
    return text if text.strip() else None


def _page(reader: Reader, said: argparse.Namespace, *, url: str, caller: str | None) -> int:
    """打门上 ``reader`` 那条路由，把交回的那一页写到 stdout；拿不到那一页时原因写到 stderr。

    门不认署名（三条路由不收 caller），所以 ``caller`` 不随请求发出。
    """

    del caller
    try:
        options = header.parse(said.passed, reader)
        header.same_kernel(options, said.name, named_by="NAME ")
    except ValueError as wrong:
        return _fail(str(wrong), 2)
    body: dict[str, object] = {"timeout": options.wait, "silence": options.silence}
    if reader != "wait":
        source = _source(said)
        if source is None:
            return _fail("没有要交的代码：--source 给它，或从 stdin 送进来", 2)
        body |= {"source": source, "full_output": options.full_output}
    if reader != "look":
        body["watches"] = list(options.watches)
    try:
        reply = post(url, f"/kernels/{quote(said.name, safe='')}/{reader}", body)
    except Exit as gone:
        # 连不上、回答没到、Ctrl+C：诊断已经由 post 写好。Ctrl+C 只是观察者走开，格子照常跑，不碰 kernel。
        return gone.code
    if reply.status == 200:
        # 拿到那一页就以 0 退出，不论醒来的原因：原因是那一页的第一行，格子里的错误是那一页的内容。
        sys.stdout.write(reply.text + "\n")
        sys.stdout.flush()
        return 0
    # 422：格子头的语法、同一个说法两处都说了，是用法错；404 没有这个 kernel、409 守卫拒收与其余的是 1。
    return _fail(reply.text, 2 if reply.status == 422 else 1)


def _serve(said: argparse.Namespace, *, url: str, caller: str | None) -> int:
    del url, caller
    from kernel_wait import serving

    return serving.main(said.passed)


def _attend(said: argparse.Namespace, *, url: str, caller: str | None) -> int:
    """按住一个 kernel：连接开着，它所在的一家就算有人在，断开就算走了。

    在场的常驻踩法（点一下是 presence heartbeat）：挂在后台（kernel-wait attend NAME &），或交给 MCP 门这样常驻的
    参与者。在场是给管理员按组回收时看的信号：管理员的策略可以收掉“离开超过多少分钟”的一家，按住着的不靠时间合上。
    开始按住时 stdout 写一行；一直开着，直到 Ctrl+C（130）、被杀，或 kernel 被回收、守护者断开（原因写 stderr，以 1 退出）。
    没有这个 kernel 或它正在回收时以 1 退出。
    """

    del caller
    parts = urlsplit(url)
    kind = http.client.HTTPSConnection if parts.scheme == "https" else http.client.HTTPConnection
    connection = kind(parts.hostname or "127.0.0.1", parts.port)
    path = parts.path.rstrip("/") + f"/kernels/{quote(said.name, safe='')}/attend"
    try:
        connection.request("POST", path)
        response = connection.getresponse()
        if response.status != 200:
            return _fail(response.read().decode("utf-8").strip(), 1)
        return _hold(response)
    except KeyboardInterrupt:
        # 松开就是断开：门当场投“走了一位”，这里不必再说什么。
        return 130
    except (OSError, http.client.HTTPException) as error:
        return _fail(f"连不上 {url}：{error}", 1)
    finally:
        connection.close()


def _hold(response: http.client.HTTPResponse) -> int:
    """读按住的事件流：``attending`` 的话写 stdout，``ended`` 的原因写 stderr 并以 1 退出。"""

    event = ""
    for raw in response:
        line = raw.decode("utf-8").rstrip("\r\n")
        if line.startswith("event: "):
            event = line.removeprefix("event: ")
        elif line.startswith("data: ") and event == "attending":
            print(line.removeprefix("data: "), flush=True)
        elif line.startswith("data: ") and event == "ended":
            return _fail(line.removeprefix("data: "), 1)
    return _fail("守护者断开了连接，按住随之结束", 1)


def _kernel_name(said: argparse.Namespace) -> str:
    return said.name


def parser() -> argparse.ArgumentParser:
    """命令行的整棵树：生成物里四个类的投影、观察者的三条、``attend``、``serve``。"""

    specs = json.loads((_HERE / "oneshot.json").read_text(encoding="utf-8"))
    words = json.loads((_HERE / "help.json").read_text(encoding="utf-8"))
    root = argparse.ArgumentParser(prog="kernel-wait", description=words["kernel-wait"], formatter_class=_RAW)
    root.add_argument(
        "--url", help=f"守护者的地址（默认取 {URL_VARIABLE}，没有时是 {URL}）；在守护者没有交出地址的 kernel 里不退回默认值；serve 不读它。"
    )
    root.add_argument("--caller", help=f"连接的署名（默认取 {NAME_VARIABLE}）；serve 不读它。")
    root.set_defaults(passes=False, connects=True)
    commands = root.add_subparsers(metavar="COMMAND", required=True)

    serve = commands.add_parser("serve", help=_summary(words["serve"]), add_help=False)
    serve.set_defaults(run=_serve, passes=True, connects=False)
    for reader in ("cell", "look", "wait"):
        # 选项不由命令声明，原样交给格子头的解析器：一个语法一份（design.rst 的“命令行”，“说明与选项只维护一份”）。
        epilog = "选项与源码第一行的 %%kernel_wait 是同一个语法：\n\n" + header.options_help(reader)
        leaf = commands.add_parser(reader, help=_summary(words[reader]), description=words[reader], epilog=epilog, formatter_class=_RAW)
        leaf.add_argument("name", metavar="NAME", help="kernel 的名字；写在选项前面。")
        if reader != "wait":
            leaf.add_argument("--source", metavar="TEXT", help="要交的代码；不给时从 stdin 读到底。")
        leaf.set_defaults(run=partial(_page, reader), passes=True)
    attend = commands.add_parser("attend", help=_summary(_attend.__doc__), description=_attend.__doc__, formatter_class=_RAW)
    attend.add_argument("name", metavar="NAME", help="kernel 的名字（组里的写完整身份）。")
    attend.set_defaults(run=_attend)
    for group, kind, identity in (("daemon", "Daemon", DAEMON_ID), ("board", "Board", BOARD_ID), ("presence", "Presence", PRESENCE_ID)):
        OneShotProjection(specs[kind]).add_to(commands.add_parser(group, help=_summary(specs[kind]["help"])), object_id=identity)
    kernel = commands.add_parser("kernel", help=_summary(specs["Kernel"]["help"]))
    kernel.add_argument("name", metavar="NAME", help="kernel 的名字，也就是它的对象身份。")
    OneShotProjection(specs["Kernel"]).add_to(kernel, object_id=_kernel_name)
    return root


def _command_at(arguments: Sequence[str]) -> int:
    """子命令在参数里的位置：跳过写在它前面的根选项。"""

    index = 0
    while index < len(arguments) and arguments[index].split("=", 1)[0] in _ROOT_OPTIONS:
        index += 1 if "=" in arguments[index] else 2
    return index


def main(arguments: Sequence[str] | None = None) -> int:
    """运行命令行，交回退出码。"""

    given = sys.argv[1:] if arguments is None else list(arguments)
    tree = parser()
    said, passed = tree.parse_known_args(given)
    if passed and not said.passes:
        tree.error(f"unrecognized arguments: {' '.join(passed)}")
    said.passed = passed
    at = _command_at(given)
    following = given[at + 1 : at + 2]
    # argparse 会把写在名字前面的选项的值当成名字：说出来，不去连一个叫 5 的 kernel。
    leading = following[0].split("=", 1)[0] if following else ""
    if given[at : at + 1] in (["cell"], ["look"], ["wait"]) and leading.startswith("-") and leading not in _LEAF_OPTIONS:
        return _fail(f"kernel 的名字写在选项前面，收到 {following[0]!r}", 2)
    if not said.connects:
        return said.run(said, url=URL, caller=None)
    url = _address(said)
    if url is None:
        return _fail(
            f"这个 kernel（{os.environ.get(NAME_VARIABLE)}）的守护者没有交出地址，不去猜 {URL}：那里可能是另一个守护者，"
            "也可能没人听。写 --url，或托管时把门的地址交给守护者（partial(kernel_wait.daemon, url=door.address)）",
            1,
        )
    return said.run(said, url=url, caller=said.caller or os.environ.get(NAME_VARIABLE) or None)
