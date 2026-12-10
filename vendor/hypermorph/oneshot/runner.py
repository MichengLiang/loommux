"""一次性的终端投影的运行器：把生成物挂到应用的 argparse 树上，执行时一个请求（docs/reference/one-shot-terminal.rst）。

每次调用都在一个新进程里导入它，所以它只导入标准库，与几份同样只导入标准库的小模块：同一入口里的词法规则与终端名字、
长轮询的线上默认（docs/explanation/one-shot-terminal.rst 的“运行时只做这一次的事”）。输出、诊断与退出码照 Typer 投影的
终端合同（docs/reference/typer.rst），这里只换了媒介：
事实来自 HTTP 的回答与错误信封，不来自 SDK 的异常。
"""

from __future__ import annotations

import argparse
import http.client
import json
import math
import signal
import sys
from collections.abc import Callable, Iterator, Mapping
from contextlib import asynccontextmanager, contextmanager
from dataclasses import dataclass
from functools import partial
from types import FrameType
from typing import TYPE_CHECKING, Any, NamedTuple, TextIO
from urllib.parse import quote, urlencode, urlsplit

from hypermorph.protocol.long_poll import WAIT_DEFAULT_SECONDS, WAIT_LIMIT_SECONDS

from .inputs import input_mode, json_input
from .names import SNAPSHOT_HELP, WATCH_HELP, WATCH_TIMEOUT_HELP

if TYPE_CHECKING:
    from collections.abc import AsyncIterator

    from hypermorph.clients.handle import ObjectHandle

# 领域参数的值放在解析结果里自己的名字下：应用的根选项、分组的位置参数（例如 kernel 分组的 name）与领域参数同名时，
# argparse 按 dest 存值，同一个 dest 后写的覆盖先写的。
_PREFIX = "oneshot:"

_WAIT_HELP = "长轮询：等到出现没见过的一份、对象结束或到点，输出一行 {reason, cursor, snapshot}；三种醒来都以 0 退出，原因看 reason。要接着等，把 cursor 原样交给下一次的 --after。"
_AFTER_HELP = "上一次拿到的 cursor；不给时当场交回此刻。"
_WAIT_TIMEOUT_HELP = f"最多等多少秒；省略时由服务取默认（{WAIT_DEFAULT_SECONDS:g}），上界 {WAIT_LIMIT_SECONDS:g}。"


class Reply(NamedTuple):
    """一次请求拿到的回答：任何状态码都算拿到了。"""

    status: int
    content_type: str
    text: str


class Exit(Exception):  # noqa: N818 - 名字说的是“以这个码退出”，它不是一个错误的种类
    """诊断已经写到 stderr，以 ``code`` 退出。"""

    def __init__(self, code: int) -> None:
        super().__init__(code)
        self.code = code


class _Stopped(BaseException):
    # 继承 BaseException：信号要穿过 except Exception，一路回到装上处理器的那一层。
    def __init__(self, number: int) -> None:
        super().__init__(number)
        self.number = number


@dataclass
class _Attempt:
    """这一次调用到了哪一步、对领域命令知道什么。默认是还没按按钮：执行与提交都是已知的否。"""

    stage: str
    command: bool
    executed: bool | None = False
    committed: bool | None = False

    def __post_init__(self) -> None:
        if not self.command:
            # 不是领域命令（快照、应用自己的路由）：没有本次命令的事实可说。
            self.executed = self.committed = None

    def sending(self) -> None:
        self.stage = "call"
        if self.command:
            # 请求一旦开始发出，服务端可能已经接纳：回答没到以前，执行与提交都是不知道。
            self.executed = self.committed = None


def _line(record: Mapping[str, object], stream: TextIO) -> None:
    stream.write(json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n")
    stream.flush()


def _cause(identifier: str, message: str, phase: object = None, executed: object = None, committed: object = None) -> dict[str, object]:
    return {"identifier": identifier, "message": message, "phase": phase, "executed": executed, "committed": committed}


def _fail(attempt: _Attempt, cause: dict[str, object], code: int, *, facts: bool = False) -> Exit:
    """写一行诊断，交回以它的码退出的 ``Exit``。``facts`` 为真时命令事实取自这份原因（服务端的错误信封）。"""
    phase, executed, committed = (cause["phase"], cause["executed"], cause["committed"]) if facts and attempt.command else (None, attempt.executed, attempt.committed)
    _line(
        {
            "stage": attempt.stage,
            "identifier": cause["identifier"],
            "message": cause["message"],
            "phase": phase,
            "executed": executed,
            "committed": committed,
            "causes": [cause],
        },
        sys.stderr,
    )
    return Exit(code)


def _error(error: BaseException) -> dict[str, object]:
    kind = type(error)
    return _cause(f"{kind.__module__}.{kind.__qualname__}", str(error))


def _envelope(reply: Reply) -> dict[str, object]:
    """错误回答的信封；不是 Hypermorph 交的（例如中间的代理回了 502）时，就照状态码与正文说。"""
    try:
        body = json.loads(reply.text)
    except ValueError:
        body = None
    error = body.get("error") if isinstance(body, dict) else None
    if isinstance(error, dict) and isinstance(error.get("identifier"), str):
        return _cause(error["identifier"], str(error.get("message", "")), error.get("phase"), error.get("executed"), error.get("committed"))
    return _cause(f"http.{reply.status}", reply.text.strip())


@contextmanager
def _signals(attempt: _Attempt) -> Iterator[None]:
    """这一次执行期间，SIGINT 与 SIGTERM 结束等待，以 128 加信号号退出；执行完恢复原来的处理器。"""
    received: list[int] = []

    def stop(number: int, _frame: FrameType | None) -> None:
        # 第一个信号决定退出码；写诊断时再来的不打断它。
        if not received:
            received.append(number)
            raise _Stopped(number)

    numbers = (signal.SIGINT, signal.SIGTERM)
    previous = {number: signal.getsignal(number) for number in numbers}
    try:
        for number in numbers:
            signal.signal(number, stop)
    except ValueError:
        # 不在主线程（例如测试在线程里调用）时 Python 不让装处理器；信号照进程原来的规矩处理。
        previous = {}
    try:
        yield
    except _Stopped as stopped:
        name = signal.Signals(stopped.number).name
        received_cause = _cause(f"signal.{name}", f"received {name}")
        _line({**received_cause, "stage": "signal", "phase": None, "executed": attempt.executed, "committed": attempt.committed, "causes": [received_cause]}, sys.stderr)
        raise Exit(128 + stopped.number) from None
    finally:
        for number, handler in previous.items():
            signal.signal(number, handler)


class _Connection:
    """一条连接按顺序发这一次调用的几个请求。不重试：命令的回答丢了，提交可能已经完成。"""

    def __init__(self, url: str, attempt: _Attempt) -> None:
        parts = urlsplit(url)
        kind = http.client.HTTPSConnection if parts.scheme == "https" else http.client.HTTPConnection
        self._connection = kind(parts.hostname or "127.0.0.1", parts.port)
        self._base = parts.path.rstrip("/")
        self._attempt = attempt

    def close(self) -> None:
        self._connection.close()

    def request(self, method: str, path: str, *, body: object = None, query: Mapping[str, str] | None = None, call: bool = False) -> Reply:
        target = self._base + path + (f"?{urlencode(query)}" if query else "")
        payload = None if body is None else json.dumps(body, ensure_ascii=False, allow_nan=False).encode("utf-8")
        headers = {} if payload is None else {"Content-Type": "application/json"}
        if call:
            self._attempt.sending()
        try:
            self._connection.request(method, target, body=payload, headers=headers)
        except OSError as error:
            # 请求没有完整发出，服务端不会照半个请求执行：命令仍是已知的没有按。
            if call and self._attempt.command:
                self._attempt.executed = self._attempt.committed = False
            self._attempt.stage = "connection"
            raise _fail(self._attempt, _error(error), 1) from error
        try:
            response = self._connection.getresponse()
            text = response.read().decode("utf-8")
        except (OSError, http.client.HTTPException) as error:
            raise _fail(self._attempt, _error(error), 1) from error
        return Reply(response.status, response.getheader("Content-Type", ""), text)


def post(url: str, path: str, body: object = None, *, query: Mapping[str, str] | None = None) -> Reply:
    """给应用自己的路由发一次 ``POST``，连接、信号与诊断与投影的命令同一套。

    :param url: 服务的根地址。
    :param path: 根地址之后的路径，例如 ``/kernels/build/cell``。
    :param body: 不是 ``None`` 时编成 JSON 作请求体。
    :param query: 查询参数。
    :returns: 拿到的回答，任何状态码都交回；怎样写 stdout、以几退出由应用定。
    :raises Exit: 连不上、回答没到、收到 Ctrl+C 或 SIGTERM；诊断已经写到 stderr（没有领域命令事实，三项为 ``null``）。
    """
    attempt = _Attempt("connection", command=False)
    with _signals(attempt):
        connection = _Connection(url, attempt)
        try:
            return connection.request("POST", path, body=body, query=query, call=True)
        finally:
            connection.close()


def _finite(text: str) -> float:
    number = float(text)
    if not math.isfinite(number):
        raise ValueError("number must be finite")
    return number


def _seconds(text: str) -> float:
    seconds = _finite(text)
    if seconds <= 0:
        raise ValueError("timeout must be a finite positive number of seconds")
    return seconds


def _typed(convert: Callable[[str], object], name: str) -> Callable[[str], object]:
    def parse(text: str) -> object:
        try:
            return convert(text)
        except ValueError as error:
            raise argparse.ArgumentTypeError(str(error)) from error

    parse.__name__ = name
    return parse


def _escaped(text: str | None) -> str | None:
    # argparse 用 % 格式化参数与子命令的 help，原样的 % 要写成 %%；description 不经 % 格式化（只在其中出现 %(prog) 时才代入），
    # 原样交出，转义了反而显示成 %%。生成物里没话可说的说明是 null。
    return None if text is None else text.replace("%", "%%")


def _summary(text: str | None) -> str | None:
    return text.strip().splitlines()[0] if text and text.strip() else None


def _add_option(leaf: argparse.ArgumentParser, parameter: Mapping[str, Any]) -> None:
    common: dict[str, Any] = {
        "dest": _PREFIX + parameter["name"],
        # 没给的参数不进请求体：排位与默认值归服务端，SUPPRESS 让解析结果里根本没有这一项。
        "default": argparse.SUPPRESS,
        "required": parameter["required"],
        "help": _escaped(parameter["help"]),
    }
    mode = parameter["mode"]
    if mode == "boolean":
        leaf.add_argument(parameter["option"], action=argparse.BooleanOptionalAction, **common)
        return
    converters: dict[str, Callable[[str], object]] = {
        "string": str,
        "integer": _typed(int, "integer"),
        "number": _typed(_finite, "number"),
        "JSON": _typed(partial(json_input, parameter["kind"]), "JSON"),
    }
    leaf.add_argument(parameter["option"], type=converters[mode], metavar=mode.upper(), **common)


type ObjectId = str | Callable[[argparse.Namespace], str]


def _identity(object_id: ObjectId, arguments: argparse.Namespace) -> str:
    return object_id(arguments) if callable(object_id) else object_id


class OneShotProjection:
    """生成物里一个类的那一项，挂到应用的 argparse 树上（docs/reference/one-shot-terminal.rst 的“挂到应用的命令树上”）。"""

    def __init__(self, spec: Mapping[str, Any]) -> None:
        """
        :param spec: 生成物里这个类的一项（``oneshot_spec`` 写出的全文按类名取出的那一份）。
        """
        self._spec = spec

    def add_to(self, parser: argparse.ArgumentParser, *, object_id: ObjectId) -> None:
        """在 ``parser`` 下加每条领域命令、``snapshot``、``wait`` 与 ``watch``；每片叶子用 ``set_defaults`` 留下 ``run``。

        :param parser: 应用为这一组建的子解析器；它的帮助换成类说明。
        :param object_id: 这一组的对象身份，或者从解析结果取身份的函数（分组带位置参数时）。
        """
        parser.description = self._spec["help"]
        parser.formatter_class = argparse.RawTextHelpFormatter
        leaves = parser.add_subparsers(metavar="COMMAND", required=True)
        for command in self._spec["commands"]:
            leaf = leaves.add_parser(command["cli"], help=_escaped(_summary(command["help"])), description=command["help"], formatter_class=argparse.RawTextHelpFormatter)
            for parameter in command["parameters"]:
                _add_option(leaf, parameter)
            leaf.set_defaults(run=partial(self._invoke, command, object_id))
        leaf = leaves.add_parser("snapshot", help=SNAPSHOT_HELP, description=SNAPSHOT_HELP)
        leaf.set_defaults(run=partial(self._snapshot, object_id))
        leaf = leaves.add_parser("wait", help=_WAIT_HELP, description=_WAIT_HELP)
        leaf.add_argument("--after", dest=_PREFIX + "after", metavar="CURSOR", default=None, help=_AFTER_HELP)
        leaf.add_argument("--timeout", dest=_PREFIX + "timeout", type=_typed(_seconds, "seconds"), metavar="SECONDS", default=None, help=_WAIT_TIMEOUT_HELP)
        leaf.set_defaults(run=partial(self._wait, object_id))
        leaf = leaves.add_parser("watch", help=WATCH_HELP, description=WATCH_HELP)
        leaf.add_argument("--timeout", dest=_PREFIX + "timeout", type=_typed(_seconds, "seconds"), metavar="SECONDS", default=None, help=WATCH_TIMEOUT_HELP)
        leaf.set_defaults(run=partial(self._watch, object_id))

    def _checked(self, connection: _Connection, attempt: _Attempt, identity: str, command: Mapping[str, Any] | None) -> None:
        """取此刻的线上描述，核对契约标识与这条命令的词法模式；任一不符都在按按钮之前失败。"""
        reply = connection.request("GET", "/object/descriptor", query={"object_id": identity})
        if reply.status != 200:
            raise _fail(attempt, _envelope(reply), 1)
        try:
            descriptor = json.loads(reply.text)
        except ValueError as error:
            raise _fail(attempt, _error(error), 1) from error
        attempt.stage = "contract"
        mismatch = "hypermorph.clients.contracts.ContractMismatchError"
        if descriptor.get("contract") != self._spec["contract"]:
            raise _fail(attempt, _cause(mismatch, f"{identity!r} does not match the generated projection (contract {self._spec['contract']} != {descriptor.get('contract')})"), 1)
        if command is None:
            return
        # 契约相同时命令与参数的名字和种类都相同；词法模式另核：同名类型别名的定义可以变，契约标识却不变（docs/reference/typer.rst 的“词法输入模式”）。
        live = next(item for item in descriptor["commands"] if item["name"] == command["name"])
        parameters = {item["name"]: item for item in live["parameters"]}
        definitions = descriptor.get("schema_definitions")
        for expected in command["parameters"]:
            actual = parameters[expected["name"]]
            mode = input_mode(actual["kind"], actual.get("value_schema"), has_default="default" in actual, definitions=definitions)
            if mode != expected["mode"]:
                raise _fail(attempt, _cause(mismatch, f"{command['name']}.{expected['name']} CLI input mode changed from {expected['mode']} to {mode}"), 1)

    def _invoke(self, command: Mapping[str, Any], object_id: ObjectId, arguments: argparse.Namespace, *, url: str, caller: str | None) -> int:
        identity = _identity(object_id, arguments)
        values = {parameter["name"]: getattr(arguments, _PREFIX + parameter["name"]) for parameter in command["parameters"] if hasattr(arguments, _PREFIX + parameter["name"])}
        attempt = _Attempt("connection", command=True)
        path = f"/objects/{quote(identity, safe='')}/commands/{quote(command['name'], safe='')}"
        return self._run(attempt, url, identity, command, lambda connection: connection.request("POST", path, body=values or None, query={"caller": caller} if caller is not None else None, call=True))

    def _snapshot(self, object_id: ObjectId, arguments: argparse.Namespace, *, url: str, caller: str | None) -> int:
        del caller  # 读快照不按按钮，没有要署的名
        identity = _identity(object_id, arguments)
        attempt = _Attempt("connection", command=False)

        def read(connection: _Connection) -> Reply:
            attempt.stage = "observe"
            return connection.request("GET", f"/objects/{quote(identity, safe='')}/snapshot")

        return self._run(attempt, url, identity, None, read)

    def _wait(self, object_id: ObjectId, arguments: argparse.Namespace, *, url: str, caller: str | None) -> int:
        del caller  # 等待不按按钮，没有要署的名
        identity = _identity(object_id, arguments)
        attempt = _Attempt("connection", command=False)
        # 没给的不带：范围与默认是门的合同（docs/reference/http-protocol.rst 的长轮询），这里不另定一份。
        query = {name: str(value) for name in ("after", "timeout") if (value := getattr(arguments, _PREFIX + name)) is not None}

        def read(connection: _Connection) -> Reply:
            attempt.stage = "observe"
            return connection.request("GET", f"/objects/{quote(identity, safe='')}/wait", query=query or None)

        return self._run(attempt, url, identity, None, read)

    def _watch(self, object_id: ObjectId, arguments: argparse.Namespace, *, url: str, caller: str | None) -> int:
        # 一直开着看是常驻的会话，付得起完整客户端：走到这片叶子才导入它与 Typer 投影的观察实现，别的叶子不为它付钱
        # （docs/reference/one-shot-terminal.rst 的“watch”）。
        import httpx

        from hypermorph.clients.client import PythonClient
        from hypermorph.typer._execution import watch_by_contract

        identity = _identity(object_id, arguments)

        @asynccontextmanager
        async def open_object() -> AsyncIterator[ObjectHandle]:
            # 与一次性的叶子一样不读环境代理：http.client 本来不认它，HTTPX 默认认；同一个程序里两种连法，本机请求会因
            # NO_PROXY 缺回环地址而只在 watch 上误入代理（与木棉琴房命令行默认 trust_env=False 同一个理由）。
            async with httpx.AsyncClient(trust_env=False) as http, PythonClient.remote(url, client=http, caller=caller) as client:
                yield await client.get(identity)

        return watch_by_contract(self._spec["contract"], open_object, getattr(arguments, _PREFIX + "timeout"))

    def _run(self, attempt: _Attempt, url: str, identity: str, command: Mapping[str, Any] | None, send: Callable[[_Connection], Reply]) -> int:
        try:
            with _signals(attempt):
                connection = _Connection(url, attempt)
                try:
                    self._checked(connection, attempt, identity, command)
                    reply = send(connection)
                finally:
                    connection.close()
                if reply.status != 200:
                    # 400 是绑定、输入与调用者的拒绝：终端合同里的用法错（docs/reference/typer.rst 的“退出结果”）。
                    raise _fail(attempt, _envelope(reply), 2 if reply.status == 400 else 1, facts=True)
                if attempt.command:
                    attempt.executed = attempt.committed = True
                attempt.stage = "output"
                try:
                    sys.stdout.write(reply.text.rstrip("\n") + "\n")
                    sys.stdout.flush()
                except OSError as error:
                    raise _fail(attempt, _error(error), 1) from error
        except Exit as done:
            return done.code
        return 0
