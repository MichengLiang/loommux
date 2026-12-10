"""约定的地方、认领与名片：楼与客户端之间只靠文件与 ``flock`` 说话。

# 约定

一座楼由作者写明的名字与装配时确定的目录认出，默认放在账户状态目录：
``$XDG_STATE_HOME/hypermorph/<名字>/``（``XDG_STATE_HOME`` 不设或不是绝对路径时是 ``~/.local/state``）。
配置文件所在项目不自动决定实例；显式目录可以改变认领位置。目录下三样东西：

* ``claim``：认领锁。楼启动时对它取排他的 ``flock``、不等待，取到了就攥到进程结束，内核在进程不论怎样结束时替它
  松开；取不到就是已有一座楼认领了这个名字。只有楼去取：客户端若也去试，试的那一刻自己就攥着它，一座正在启动的楼
  会误以为名字已被占。
* ``card.json``：名片，楼开门以后写下的地址。楼先写临时文件、对它取排他锁、再改名放到位，所以名片一出现就已经被
  攥着。客户端以共享锁试它、不等待：取不到，楼攥着它，名片是真的；取得到，没有人攥着，那是一座死掉的楼留下的，
  当作没有。客户端之间是共享锁，互不冲突；楼在名片出现之前已经攥着，客户端挡不住楼。客户端因此只连被攥着的
  名片上的地址，从不连一个死掉的端口——WSL 上连没人监听的本机端口要白等约 127 秒。
* ``log``：楼的标准输出与标准错误，追加写入。

约定只靠文件与 ``flock``，任何语言的客户端读同一张名片就能找到同一座楼。``flock`` 锁的是打开的文件描述，同一个进程
里两次打开同一个文件也互相排斥，所以楼与客户端在同一个进程里（测试）结论不变。

推导与否掉的路见 :ref:`有人用时才在的楼：木棉琴房与用户级守护进程的设计` 的“找到楼”。
"""

from __future__ import annotations

import json
import os
import re
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from urllib.parse import urlsplit

from .config import DaemonConfig

try:
    import fcntl
except ImportError:  # pragma: no cover - 只在没有 flock 的平台上走到
    raise ImportError("hypermorph.daemon needs flock, fork and setsid (Linux, macOS); this platform has none of them") from None

_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
_CARD = "card.json"


class DaemonTakenError(RuntimeError):
    """认领失败：已有一座楼攥着这个名字。"""


class DaemonStartError(RuntimeError):
    """拉起的楼在报告就绪之前就结束了；原因在 ``log`` 里。"""

    def __init__(self, message: str, *, log: Path) -> None:
        super().__init__(message)
        self.log = log


class DaemonConflictError(RuntimeError):
    """活名片无法核对，或其名字、应用与完整启动值不同；不忽略意图、不停止别人的楼。"""


@dataclass(frozen=True)
class Card:
    """活名片：实际地址、进程号、应用、该进程接收的启动快照，与它对外服务的装配。"""

    name: str
    url: str
    pid: int
    application: str
    config: DaemonConfig
    #: 对外服务的装配（``模块:限定名``，收 Runtime、交回 ASGI 应用）；``None`` 是带检查器的默认应用。
    app: str | None = None

    def to_dict(self) -> dict[str, object]:
        """名片的六字段线上对象；容器独立于持有者。"""

        return {"name": self.name, "url": self.url, "pid": self.pid, "application": self.application, "config": self.config.to_dict(), "app": self.app}


def daemon_directory(name: str) -> Path:
    """名字为 ``name`` 的楼放东西的地方；只推出路径，不创建。

    :raises ValueError: 名字不是字母或数字开头、只含字母、数字、``.``、``_``、``-`` 的一节路径。
    """

    validate_name(name)
    # XDG Base Directory：值不是绝对路径时视为无效，用缺省值。
    state = os.environ.get("XDG_STATE_HOME", "")
    root = Path(state) if os.path.isabs(state) else Path.home() / ".local" / "state"
    return root / "hypermorph" / name


def validate_name(name: str) -> None:
    if not isinstance(name, str) or not _NAME.fullmatch(name):
        raise ValueError(f"daemon name {name!r} must start with a letter or digit and contain only letters, digits, '.', '_' and '-'")


def application_path(application: Callable[..., object]) -> str:
    """应用（或对外服务的装配）的导入路径 ``模块:限定名``：被拉起的进程照它导入，名片上也写着它。

    :raises TypeError: ``partial`` 这类没有自己的模块与限定名的可调用对象。
    :raises ValueError: 住在 ``__main__`` 里，或定义在函数里的应用：被拉起的进程导入不到它。
    """

    if isinstance(application, partial):
        raise TypeError("a partial cannot be imported by path in the spawned daemon; bind its configuration in a module-level function")
    module = getattr(application, "__module__", None)
    qualname = getattr(application, "__qualname__", None)
    if not isinstance(module, str) or not isinstance(qualname, str):
        raise TypeError(f"{application!r} has no module and qualified name to import it by")
    if module == "__main__":
        raise ValueError(f"{qualname} lives in __main__; the spawned daemon cannot import it, move it into an importable module")
    if "<" in qualname:
        raise ValueError(f"{module}.{qualname} is defined inside a function; the spawned daemon cannot import it, define it at module level")
    return f"{module}:{qualname}"


def _prepare(directory: Path) -> None:
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)


@contextmanager
def claim(directory: Path) -> Iterator[None]:
    """认领这个目录代表的名字，攥到退出；目录不在时建立（只给本账户）。

    :raises DaemonTakenError: 已有一座楼攥着它。
    """

    _prepare(directory)
    descriptor = os.open(directory / "claim", os.O_RDWR | os.O_CREAT | os.O_CLOEXEC, 0o600)
    try:
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise DaemonTakenError(f"another daemon holds {directory}") from None
        yield
    finally:
        # 关闭即松开；进程不论怎样结束，内核都会这样做。
        os.close(descriptor)


class PublishedCard:
    """楼写下并攥着的一张名片；``withdraw()`` 收回它，锁攥到 :func:`publish_card` 退出。"""

    def __init__(self, card: Card, path: Path, identity: tuple[int, int]) -> None:
        self.card = card
        self._path = path
        self._identity = identity

    def withdraw(self) -> None:
        """删掉名片；只在它还是自己写的那一张时删。重复调用什么也不做。"""

        try:
            current = os.stat(self._path)
        except FileNotFoundError:
            return
        # 下一座楼可能已经改名放上了自己的名片：那一张不归这里删。
        if (current.st_dev, current.st_ino) == self._identity:
            self._path.unlink(missing_ok=True)


@contextmanager
def publish_card(directory: Path, card: Card) -> Iterator[PublishedCard]:
    """写下名片并攥着它，退出时收回；交出的句柄可以提前 ``withdraw()``（楼开始停止的那一刻）。"""

    _prepare(directory)
    path = directory / _CARD
    temporary = directory / f"{_CARD}.{os.getpid()}.tmp"
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_CLOEXEC, 0o600)
    placed = False
    try:
        # 临时文件是新建的，没有别人打开它；先攥住再改名，名片一出现就已经被攥着。
        fcntl.flock(descriptor, fcntl.LOCK_EX)
        # 名片的读者是程序，偶尔也是人：cat 一眼要读得懂，所以缩进两格、以换行结尾；对程序都是同一份 JSON。
        content = (json.dumps(card.to_dict(), ensure_ascii=False, allow_nan=False, indent=2) + "\n").encode()
        while content:
            content = content[os.write(descriptor, content) :]
        os.fsync(descriptor)
        written = os.fstat(descriptor)
        os.replace(temporary, path)
        placed = True
        published = PublishedCard(card, path, (written.st_dev, written.st_ino))
        try:
            yield published
        finally:
            published.withdraw()
    finally:
        if not placed:
            temporary.unlink(missing_ok=True)
        os.close(descriptor)


def read_card(directory: Path) -> Card | None:
    """读名片：没有文件或未被攥住时为 ``None``，只读、不删陈旧文件。

    :raises DaemonConflictError: 被攥住的文件无法解析成完整名片，不能把未知活实例当成不存在。
    """

    try:
        descriptor = os.open(directory / _CARD, os.O_RDONLY | os.O_CLOEXEC)
    except FileNotFoundError:
        return None
    try:
        try:
            fcntl.flock(descriptor, fcntl.LOCK_SH | fcntl.LOCK_NB)
        except BlockingIOError:
            chunks: list[bytes] = []
            while chunk := os.read(descriptor, 65536):
                chunks.append(chunk)
            return _read_fields(b"".join(chunks), directory)
        # 取得到：没有楼攥着它。共享锁随关闭松开。
        return None
    finally:
        os.close(descriptor)


def _read_fields(content: bytes, directory: Path) -> Card:
    fields: object = None
    try:
        fields = json.loads(content)
        if not isinstance(fields, dict) or fields.keys() != {"name", "url", "pid", "application", "config", "app"}:
            raise ValueError("expected exactly name, url, pid, application, config and app")
        if not all(isinstance(fields[key], str) and fields[key] for key in ("name", "url", "application")):
            raise TypeError("name, url and application must be nonempty strings")
        validate_name(fields["name"])
        if type(fields["pid"]) is not int or fields["pid"] <= 0:
            raise ValueError("pid must be a positive integer")
        address = urlsplit(fields["url"])
        if address.scheme != "http" or not address.hostname or not address.port or address.username is not None or address.query or address.fragment:
            raise ValueError("url must be an absolute HTTP address with an actual port")
        application = _import_path(fields["application"], "application")
        app = None if fields["app"] is None else _import_path(fields["app"], "app")
        return Card(name=fields["name"], url=fields["url"], pid=fields["pid"], application=application, config=DaemonConfig.from_dict(fields["config"]), app=app)
    except (ValueError, TypeError) as error:
        identity = f"pid {fields.get('pid')}, application {fields.get('application')!r}" if isinstance(fields, dict) else "unknown pid/application"
        raise DaemonConflictError(f"cannot verify live daemon in {directory} at {directory / _CARD} ({identity}): {error}") from error


def _import_path(value: object, field: str) -> str:
    """名片上的应用与装配都是 ``模块:限定名``：拉起的进程照它导入。"""

    if not isinstance(value, str):
        raise TypeError(f"{field} must be a module:qualname string")
    module, separator, qualified = value.partition(":")
    if not separator or not module or not qualified:
        raise ValueError(f"{field} must be module:qualname")
    return value


__all__ = [
    "Card",
    "DaemonConflictError",
    "DaemonStartError",
    "DaemonTakenError",
    "PublishedCard",
    "application_path",
    "claim",
    "daemon_directory",
    "publish_card",
    "read_card",
]
