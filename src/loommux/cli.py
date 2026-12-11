"""命令行 ``loommux``：一位信使，每次调用一个请求。

守护者的每一样公共能力都有一条命令（:ref:`命令行：每一样公共能力一条命令`）。读的人里有只有
Bash 的 Agent：每次调用是一个新进程，什么都留不住，所以每次带上地址与 kernel 的号。命令行把这一次的话递到守护者的门上、
把回答带回来，自己不留也不等；等待与画页住在门里那位观察者身上。来路三种：

* 对象的命令（``daemon``、``board``、``presence``、``kernel KERNEL``）由 Hypermorph 的一次性终端投影挂上，命令树读随包的生成物
  ``oneshot.json``，帮助不连服务；
* 观察者那一侧的 ``cell``、``look``、``wait`` 打门上的三条路由，交回的那一页原样写到 stdout。帮助是同名函数的 docstring
  （随包的 ``help.json``）接上终端自己的那几句，程序的帮助是包的 docstring 接上那几句（:ref:`说明：一份正文，各扇门各自读`）；
  选项是格子头的语法（``header.parse``）；
* ``attend`` 按住门上的 ``attend`` 路由：常驻，连接开着就算有人在（在场的另一种踩法，点一下是 ``presence heartbeat``）；
* ``init`` 建配置目录（:func:`loommux.contract.config.init`），不连服务；
* ``serve`` 是宿主，走到它时才导入 ``loommux.serving``。

守护者听在哪里，命令行照最近的 ``.loommux/`` 读（:doc:`/explanation/config` 的“谁读它”）。

本模块顶层只导入标准库、运行器、格子头的解析器与配置的读法：它的导入闭包就是每次调用的启动成本。两份生成物由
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

from loommux.contract import config, header
from loommux.contract.header import Reader
from loommux.contract.names import BOARD_ID, DAEMON_ID, KERNEL_VARIABLE, PRESENCE_ID, URL_VARIABLE, kernel_id_problem

_HERE = Path(__file__).parent
_RAW = argparse.RawDescriptionHelpFormatter

# 根上的两个选项；写在子命令后面的选项交给那条命令自己，不在这里认。
_ROOT_OPTIONS = ("--url", "--caller")
# 观察者三条自己声明的选项：写在号前面也认得，不当成误写在号前面的格子头选项。
_LEAF_OPTIONS = ("-h", "--help", "--source")

# 终端自己的那几句，接在说明的正文后面：正文是 IPython 的样子（句柄与参数），这里说终端的命令与它怎样对应，并点明交进去的
# 格子就在 IPython 里，正文里 Python 的写法在格子里照样用（:ref:`进了格子就是 IPython`）。
_TERMINAL = {
    "loommux": """\
当前是终端：每次调用是一个新进程，什么都留不住，每条命令写上 kernel 的号（组里的写完整的号，例如 7/2）。在 loommux 的 kernel 里起的
命令行，连的就是托管它的守护者（环境里的 LOOMMUX_URL）；别处照最近的 .loommux/config.py 里的 host、port，没有时
连 http://127.0.0.1:8811；别的地址在子命令前面写 --url。

上面的 cell、look、wait 在这里是 loommux cell KERNEL、look KERNEL、wait KERNEL：源码从 stdin 送进去（heredoc 写
多行不用和引号较劲），一行的写 --source；stdout 就是醒来那一页，图在这里是一行占位符，要看图开 loommux 的页面。
闹钟定在 Bash 工具自己的超时以内：工具先到点，这一页就丢了，没跑完就再 wait。interrupt、restart、recycle 是
loommux kernel KERNEL interrupt 这样的命令。

进了格子就是 IPython：送进去的源码是一格 IPython，在那台 kernel 里跑。上面写在格子里的 Python 照样写：watches、
Outputs、display()，以及开子 kernel、等它、往别的 kernel 交一格的 Kernels 与 loommux.cell、look、wait（先
import loommux；句柄由 Kernels.get、Kernels.create 交回）。命令行是从外面进门的路；进了门，正文里 Python 的写法
都用得上。

退出码：0 拿到了那一页（格子里的错误是那一页的内容）；1 没有这个 kernel、此刻不能交、连不上守护者，原因在 stderr；
2 用法错；130 Ctrl+C，只是不等了，格子照常跑。

领 kernel、翻历史、看全局：loommux daemon create --description TEXT（stdout 交回发出的号）、loommux kernel KERNEL history、loommux board snapshot，
用法见各自的 --help。daemon create 不写 --cwd 时，kernel 开在守护者的工作目录，不是敲命令的这个目录；它按下就返回，
kernel 这时还在启动：接着 loommux wait KERNEL，醒来就能交格子。""",
    "cell": """\
当前是终端：KERNEL 是这一格交给的那台的号，写在选项前面；源码第一行的格子头写了 --kernel，只核对是不是同一台。源码从
stdin 送进去，或写 --source。格子头的选项也可以写在命令行上（loommux cell build --wait 52 --silence 35 <<'EOF'），
同一个说法两处只写一处。上面格子里的写法（watches.start、Kernels.create、await loommux.wait(build)）原样写进
送去的源码。""",
    "look": """\
当前是终端：KERNEL 是看哪台，写在选项前面；源码第一行的格子头写了 --kernel，只核对是不是同一台。源码写 --source，
或从 stdin 送进去。格子头的选项也可以写在命令行上，同一个说法两处只写一处。送去的也是 IPython 源码，在子壳里跑：
查变量、反射、Outputs[n] 照写。""",
    "wait": """\
当前是终端：KERNEL 是等哪台，写在选项前面。上面 Python 的 watches、timeout、silence 在这里是 --watch、--wait、--silence。
按条件等（until、on）写在交进去的格子里：import loommux 以后
await loommux.wait(await Kernels.get("<号>"), loommux.is_idle)。""",
}


def _told(words: dict[str, str], command: str) -> str:
    """一条命令的帮助：说明的正文接上终端自己的那几句。"""

    return f"{words[command]}\n\n{_TERMINAL[command]}"


def _summary(text: str | None) -> str | None:
    return text.strip().splitlines()[0] if text and text.strip() else None


def _fail(message: str, code: int) -> int:
    print(message, file=sys.stderr)
    return code


def _address(said: argparse.Namespace) -> str | None:
    """守护者的地址：``--url``，环境里的地址，最近的 ``.loommux/`` 说的，最后是默认（:doc:`/explanation/config` 的“谁读它”）。

    在 loommux 的 kernel 里起的命令行，环境里有守护者交给那一生的地址与号：不带 --url 就连托管它的守护者
    （:ref:`kernel 里的 Kernels：每一生知道自己是谁、守护者在哪`）。环境里有号没有地址，是“我在一个 kernel 里，它的守护者没有
    交出地址”：默认的 8811 与配置里的地址上都可能是另一个守护者，按下的命令会落在别人的 kernel 上（实测），所以不往下退，
    交回 None。空的环境变量当作没设。

    :raises ConfigError: 最近的 ``config.py`` 写错了，或它的端口是 0（由系统挑，命令行不知道是几号）。
    """

    url = said.url or os.environ.get(URL_VARIABLE) or None
    if url is not None or os.environ.get(KERNEL_VARIABLE):
        return url
    directory = config.find(Path.cwd())
    if directory is None:
        return config.URL
    settings = config.load(directory)
    if settings.port == 0:
        raise config.ConfigError(f"{directory / 'config.py'} 的端口是 0，由系统挑，命令行不知道是几号：写 --url")
    return config.reachable(settings.host, settings.port)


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
        header.same_kernel(options, said.kernel, named_by="KERNEL ")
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
        reply = post(url, f"/kernels/{quote(said.kernel, safe='')}/{reader}", body)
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
    from loommux import serving

    return serving.main(said.passed)


def _init(said: argparse.Namespace, *, url: str, caller: str | None) -> int:
    del url, caller
    print(config.init(said.directory))
    return 0


def _attend(said: argparse.Namespace, *, url: str, caller: str | None) -> int:
    """按住一个 kernel：连接开着，它所在的一家就算有人在，断开就算走了。

    在场的常驻踩法（点一下是 presence heartbeat）：挂在后台（loommux attend KERNEL &），或交给 MCP 门这样常驻的
    参与者。在场是给管理员按组回收时看的信号：管理员的策略可以收掉“离开超过多少分钟”的一家，按住着的不靠时间合上。
    开始按住时 stdout 写一行；一直开着，直到 Ctrl+C（130）、被杀，或 kernel 被回收、守护者断开（原因写 stderr，以 1 退出）。
    没有这个 kernel 或它正在回收时以 1 退出。
    """

    del caller
    parts = urlsplit(url)
    kind = http.client.HTTPSConnection if parts.scheme == "https" else http.client.HTTPConnection
    connection = kind(parts.hostname or "127.0.0.1", parts.port)
    path = parts.path.rstrip("/") + f"/kernels/{quote(said.kernel, safe='')}/attend"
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


def _kernel_id(said: argparse.Namespace) -> str:
    return said.kernel


def _identity(value: str) -> str:
    """位置参数 ``KERNEL``：写的不是号就是用法错，当场说出号怎样写，不去连门。"""

    if (problem := kernel_id_problem(value)) is not None:
        raise argparse.ArgumentTypeError(problem)
    return value


def parser() -> argparse.ArgumentParser:
    """命令行的整棵树：生成物里四个类的投影、观察者的三条、``attend``、``serve``。

    见 :ref:`命令行：每一样公共能力一条命令`。
    """

    specs = json.loads((_HERE / "oneshot.json").read_text(encoding="utf-8"))
    words = json.loads((_HERE / "help.json").read_text(encoding="utf-8"))
    root = argparse.ArgumentParser(prog="loommux", description=_told(words, "loommux"), formatter_class=_RAW)
    root.add_argument(
        "--url",
        help=f"守护者的地址（默认取 {URL_VARIABLE}，没有时照最近的 .loommux/config.py，再没有是 {config.URL}）；"
        "在守护者没有交出地址的 kernel 里不往下退；serve 与 init 不读它。",
    )
    root.add_argument(
        "--caller", help=f"连接的署名：一个关联用的标签，人、程序或一次运行都行，不写也照常（默认取 {KERNEL_VARIABLE}）；serve 不读它。"
    )
    root.set_defaults(passes=False, connects=True)
    commands = root.add_subparsers(metavar="COMMAND", required=True)

    serve = commands.add_parser("serve", help=_summary(words["serve"]), add_help=False)
    serve.set_defaults(run=_serve, passes=True, connects=False)
    init = commands.add_parser("init", help=_summary(words["init"]), description=words["init"], formatter_class=_RAW)
    init.add_argument("directory", metavar="DIR", nargs="?", default=".", help="在哪里建 .loommux/；默认是此刻的工作目录。")
    init.set_defaults(run=_init, connects=False)
    for reader in ("cell", "look", "wait"):
        # 选项不由命令声明，原样交给格子头的解析器：一个语法一份。argparse 因此写不出它们，usage 行照选项表写，KERNEL 在前：
        # 与 main 拒收写在号前面的选项一致（argparse 自己写的 usage 把位置参数排在选项后面）。
        epilog = "选项与源码第一行的 %%loommux 是同一个语法：\n\n" + header.options_help(reader)
        source = "" if reader == "wait" else " [--source TEXT]"
        usage = f"%(prog)s [-h] KERNEL{source} {header.usage(reader)}"
        leaf = commands.add_parser(
            reader, help=_summary(words[reader]), usage=usage, description=_told(words, reader), epilog=epilog, formatter_class=_RAW
        )
        leaf.add_argument("kernel", metavar="KERNEL", type=_identity, help="kernel 的号（组里的写完整的号，例如 7/2）；写在选项前面。")
        if reader != "wait":
            leaf.add_argument("--source", metavar="TEXT", help="要交的代码；不给时从 stdin 读到底。")
        leaf.set_defaults(run=partial(_page, reader), passes=True)
    attend = commands.add_parser("attend", help=_summary(_attend.__doc__), description=_attend.__doc__, formatter_class=_RAW)
    attend.add_argument("kernel", metavar="KERNEL", type=_identity, help="kernel 的号（组里的写完整的号，例如 7/2）。")
    attend.set_defaults(run=_attend)
    for group, kind, identity in (("daemon", "Daemon", DAEMON_ID), ("board", "Board", BOARD_ID), ("presence", "Presence", PRESENCE_ID)):
        OneShotProjection(specs[kind]).add_to(commands.add_parser(group, help=_summary(specs[kind]["help"])), object_id=identity)
    kernel = commands.add_parser("kernel", help=_summary(specs["Kernel"]["help"]))
    kernel.add_argument("kernel", metavar="KERNEL", type=_identity, help="kernel 的号，也就是它的对象身份（组里的写完整的号）。")
    OneShotProjection(specs["Kernel"]).add_to(kernel, object_id=_kernel_id)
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
    # argparse 会把写在号前面的选项的值当成号：--wait 5 的 5 本身就是一个合法的号，不拦下就交给了 5 号。
    leading = following[0].split("=", 1)[0] if following else ""
    if given[at : at + 1] in (["cell"], ["look"], ["wait"]) and leading.startswith("-") and leading not in _LEAF_OPTIONS:
        return _fail(f"kernel 的号写在选项前面，收到 {following[0]!r}", 2)
    if not said.connects:
        return said.run(said, url=config.URL, caller=None)
    try:
        url = _address(said)
    except config.ConfigError as wrong:
        return _fail(f"读不出守护者的地址：{wrong}", 1)
    if url is None:
        return _fail(
            f"这个 kernel（{os.environ.get(KERNEL_VARIABLE)}）的守护者没有交出地址，不去猜别的地址：那里可能是另一个守护者，"
            "也可能没人听。写 --url，或托管时把门的地址交给守护者（partial(loommux.daemon, url=door.address)）",
            1,
        )
    return said.run(said, url=url, caller=said.caller or os.environ.get(KERNEL_VARIABLE) or None)
