"""SDK 进程入口：完整读取启动值后再 fork，子进程不发现配置。

配置读端在 fork 前关闭，服务只继承就绪写端。导入与启动失败也由同一个外层作用域关闭就绪端，
否则父进程会把“失败但仍有人攥着管道”误认为还在启动。原函数在进入时接收 JSON 关键字，
不序列化闭包或 partial。
"""

from __future__ import annotations

import argparse
import importlib
import json
import logging
import os
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager, ExitStack
from functools import partial, reduce
from typing import Any, BinaryIO, cast

from .config import DaemonConfig
from .convention import DaemonTakenError, validate_name


def _load(path: str) -> object:
    module, separator, qualname = path.partition(":")
    if not separator or not module or not qualname:
        raise ValueError("write the application as module:qualname")
    return reduce(getattr, qualname.split("."), importlib.import_module(module))


def _configuration(options: argparse.Namespace) -> DaemonConfig:
    if options.config_fd is not None:
        with os.fdopen(options.config_fd, "rb", buffering=0) as stream:
            fields = json.load(stream)
    else:
        fields = json.loads(options.config_json)
    return DaemonConfig.from_dict(fields)


def _report(answer: BinaryIO | None, word: bytes) -> None:
    if answer is None:
        return
    try:
        answer.write(word)
    except BrokenPipeError:
        pass  # 拉起者不再等待，已经脱离的服务仍归自己。
    finally:
        answer.close()


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m hypermorph.daemon", description="Run an explicitly configured local daemon.")
    parser.add_argument("name")
    parser.add_argument("application", help="import path module:qualname")
    parser.add_argument("--app", default=None, help="import path module:qualname of the served assembly (runtime -> ASGI app); omitted: the inspector application")
    configuration = parser.add_mutually_exclusive_group(required=True)
    configuration.add_argument("--config-fd", type=int, help="read the complete JSON configuration through EOF")
    configuration.add_argument("--config-json", help="complete JSON configuration for a manual launch")
    parser.add_argument("--ready-fd", type=int, default=None, help="pipe to write 'ready' or 'taken' to")
    options = parser.parse_args()

    with ExitStack() as owned:
        answer = None if options.ready_fd is None else owned.enter_context(os.fdopen(options.ready_fd, "wb", buffering=0))
        try:
            validate_name(options.name)
            config = _configuration(options)
        except (OSError, ValueError, TypeError) as error:
            parser.error(str(error))
        config.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        with (config.directory / "log").open("ab") as output:
            os.dup2(output.fileno(), 1)
            os.dup2(output.fileno(), 2)
        # 配置已读完，尚未运行异步后端或起线程；中间进程退出后，服务不再是拉起者的子进程。
        if os.fork():
            os._exit(0)
        logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

        import anyio

        from .serve import serve_daemon

        try:
            application = cast("Callable[..., AbstractAsyncContextManager[object]]", _load(options.application))
            app = None if options.app is None else cast("Callable[..., Any]", _load(options.app))
            anyio.run(partial(serve_daemon, options.name, application, config=config, app=app, ready=partial(_report, answer, b"ready\n"), signals=True), backend="trio")
        except DaemonTakenError:
            _report(answer, b"taken\n")
        except (Exception, BaseExceptionGroup):
            # EOF 是拉起者取得失败的时刻；原因必须先落进日志，不能等退出作用域后的 sys.excepthook。
            logging.getLogger(__name__).exception("daemon %s failed", options.name)
            raise SystemExit(1) from None


if __name__ == "__main__":
    main()
