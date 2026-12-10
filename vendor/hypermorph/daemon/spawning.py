"""拉起与找到或拉起：只消费本次已确定的启动快照。

子进程先读配置、再 fork。父进程必须先创建读取者、再异步写配置、最后等待中间进程；
反过来先写或先等退出，大于管道容量的载荷会死锁。拉起者只拥有中间进程与自己的管道端点，
已经脱离的楼不属于它的取消作用域。
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from collections.abc import Callable, Iterator
from contextlib import ExitStack, contextmanager
from pathlib import Path
from typing import BinaryIO, Literal, cast

import anyio

from .config import DaemonConfig
from .convention import Card, DaemonConflictError, DaemonStartError, application_path, read_card, validate_name

# taken 只影响再次尝试的频率，正确性来自每轮重读活名片与进程独占 claim。
_TAKEN_POLL = 0.05
_TAKEN_WAIT = 1.0


@contextmanager
def _pipe() -> Iterator[tuple[BinaryIO, BinaryIO]]:
    read_end, write_end = os.pipe()
    with os.fdopen(read_end, "rb", buffering=0) as reader, os.fdopen(write_end, "wb", buffering=0) as writer:
        yield reader, writer


async def spawn(name: str, application: Callable[..., object], *, config: DaemonConfig, app: Callable[..., object] | None = None) -> Literal["ready", "taken"]:
    """交接完整配置后拉起；返回 ready/taken，失败交付确定目录的日志。

    ``app`` 是楼对外服务的装配（见 :func:`~hypermorph.daemon.serve.serve_daemon`），按导入路径交给子进程。
    取消会关闭全部自有端点、回收中间进程；已 fork 脱离的服务照常存在。
    """

    validate_name(name)
    path = application_path(application)
    assembly = [] if app is None else ["--app", application_path(app)]
    await anyio.lowlevel.checkpoint_if_cancelled()
    payload = json.dumps(config.to_dict(), ensure_ascii=False, allow_nan=False).encode()
    config.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    log = config.directory / "log"
    with ExitStack() as owned:
        config_read, config_write = owned.enter_context(_pipe())
        ready_read, ready_write = owned.enter_context(_pipe())
        output = owned.enter_context(log.open("ab"))
        command = [sys.executable, "-m", "hypermorph.daemon", name, path, *assembly, "--config-fd", str(config_read.fileno()), "--ready-fd", str(ready_write.fileno())]
        # 创建必须把进程句柄交到手里；取消随后可以回收中间进程，不能遗落一个刚创建的子进程。
        process = None
        with anyio.CancelScope(shield=True):
            process = await anyio.open_process(command, stdin=subprocess.DEVNULL, stdout=output, stderr=output, pass_fds=(config_read.fileno(), ready_write.fileno()), start_new_session=True)
        assert process is not None
        config_read.close()
        ready_write.close()
        try:
            try:
                await _write_all(config_write.fileno(), payload)
            finally:
                config_write.close()  # EOF 属于载荷协议；父进程多留一个写端就永远读不完。
            returncode = await process.wait()
            answer = await _read_to_end(ready_read.fileno())
            return _answer(name, path, answer, returncode, log)
        except BrokenPipeError as error:
            raise DaemonStartError(f"daemon {name!r} stopped while receiving configuration; see {log}", log=log) from error
        finally:
            # 中间进程在收到完整配置之前仍可能活着；不要为取消而等一个不再接收的管道。
            if process.returncode is None:
                try:
                    process.kill()
                except ProcessLookupError:
                    pass
            with anyio.CancelScope(shield=True):
                await process.aclose()


def _answer(name: str, path: str, answer: bytes, returncode: int, log: Path) -> Literal["ready", "taken"]:
    if returncode != 0:
        raise DaemonStartError(f"python -m hypermorph.daemon exited with status {returncode} before it could start {name!r}; see {log}", log=log)
    word = answer.decode(errors="replace").strip()
    if word in ("ready", "taken"):
        return cast(Literal["ready", "taken"], word)
    raise DaemonStartError(f"daemon {name!r} ({path}) ended before it was ready; see {log}", log=log)


async def _write_all(descriptor: int, content: bytes) -> None:
    os.set_blocking(descriptor, False)
    remaining = memoryview(content)
    while remaining:
        await anyio.wait_writable(descriptor)
        try:
            remaining = remaining[os.write(descriptor, remaining) :]
        except BlockingIOError:
            continue


async def _read_to_end(descriptor: int) -> bytes:
    os.set_blocking(descriptor, False)
    chunks: list[bytes] = []
    while True:
        await anyio.wait_readable(descriptor)
        try:
            chunk = os.read(descriptor, 65536)
        except BlockingIOError:
            continue
        if not chunk:
            return b"".join(chunks)
        chunks.append(chunk)


def _check_card(card: Card, name: str, path: str, assembly: str | None, config: DaemonConfig) -> Card:
    differences = []
    if card.name != name:
        differences.append(f"name: requested {name!r}, running {card.name!r}")
    if card.application != path:
        differences.append(f"held by {card.application} (pid {card.pid}), not {path}")
    if card.app != assembly:
        differences.append(f"app: requested {assembly!r}, running {card.app!r}")
    differences.extend(config.differences(card.config))
    if differences:
        raise DaemonConflictError(f"daemon in {config.directory} at {config.directory / 'card.json'} (pid {card.pid}, application {card.application}): " + "; ".join(differences))
    return card


async def find_or_spawn(name: str, application: Callable[..., object], *, config: DaemonConfig, app: Callable[..., object] | None = None) -> Card:
    """从确定目录读活名片；名字、应用、对外服务的装配与完整启动意图必须相符，不符不重启、不改投别处。"""

    validate_name(name)
    path = application_path(application)
    assembly = None if app is None else application_path(app)
    while True:
        card = read_card(config.directory)
        if card is not None:
            return _check_card(card, name, path, assembly, config)
        if await spawn(name, application, config=config, app=app) == "ready":
            continue
        with anyio.move_on_after(_TAKEN_WAIT):
            while read_card(config.directory) is None:
                await anyio.sleep(_TAKEN_POLL)


__all__ = ["find_or_spawn", "spawn"]
