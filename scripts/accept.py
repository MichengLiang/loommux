"""装好的 loommux 真的用得了：在这个环境里起守护进程，领一台 kernel，交一格，回收得干净。

用哪个环境的解释器跑它，验的就是那个环境里装着的那一份，不论它从 wheel 还是 PyPI 来::

    <那个环境>/bin/python scripts/accept.py --page
    <那个环境>/bin/python scripts/accept.py --page --boundary process_tree

每走成一步写一行 ``✓``；哪一步不成，写 ``✗``、原因与守护进程在 stderr 上说的话，以 1 退出，起了的守护进程照样停下。

走法只有这一份：门禁的冒烟（``tests/journeys/test_wheel.py``）、CI 的 ``linux``（``.github/workflows/ci.yml``）与发布的最后一步都用它
（:ref:`验收：装好的那一份真的用得了`）。所以只用标准库，不导入仓库里的东西：跑它的环境里只有装好的 loommux。
"""

from __future__ import annotations

import argparse
import json
import os
import signal
import subprocess
import sys
import sysconfig
import tempfile
import time
import urllib.error
import urllib.request
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

# 切一段说明，走到副本里的方言读者（quire.rest.notation 与圈点）；报出哪些包不是从这个环境的 site-packages 来的。
_PROBE = """
import importlib.metadata, json, sys, sysconfig
from pathlib import Path
import hypermorph, quire, quandian, shellwork, loommux
explained = hypermorph.explain("切一段说明。\\n\\n:param doc: 一段说明。", frozenset({"doc"}))
site = Path(sysconfig.get_paths()["purelib"])
modules = [hypermorph, quire, quandian, shellwork, loommux, sys.modules["quire.rest.notation"]]
print(json.dumps({
    "version": importlib.metadata.version("loommux"),
    "elsewhere": [module.__name__ for module in modules if not Path(module.__file__).is_relative_to(site)],
    "parameters": sorted(explained.parameters),
}))
"""

# README 教的开机文件：wheel 带着的 shellwork 在 kernel 里开机就在。
_STARTUP = "import shellwork\n%load_ext shellwork.ipython\n"

# 守护进程收到 Ctrl+C 以后停下的上界；平时不到一秒。
_STOP_SECONDS = 15

# sleep 在新的会话里，不在 kernel 的进程组里：回收要连它一起收掉。它的秒数是记号，凭小数部分认出这一个；整数部分只要比验收长，
# 回收真的漏了它时，它自己也很快走掉。
_CELL = """
import os, subprocess
subprocess.Popen(["sleep", "{mark}"], start_new_session=True)
print(6 * 7, "shellwork.ipython" in get_ipython().extension_manager.loaded, os.environ["LOOMMUX_BOUNDARY"])
"""


class RejectedError(Exception):
    """有一步不成；消息说是哪一步、看到了什么。"""


def _accept(holds: object, step: str, *, otherwise: str = "") -> None:
    if not holds:
        raise RejectedError(f"{step}：不成\n{otherwise}".rstrip())
    print(f"✓ {step}", flush=True)


def _environment() -> dict[str, str]:
    """装好的程序只认这个环境。

    在 loommux 的 kernel 里跑时，继承来的 ``LOOMMUX_URL`` 指着那一台的守护者，命令行先认它，验收的 kernel 会建到那里去；门禁量覆盖率时的
    ``PYTHONPATH`` 也不带过去。
    """

    return {
        name: value
        for name, value in os.environ.items()
        if not name.startswith(("PYTHON", "COVERAGE", "LOOMMUX_")) and name != "VIRTUAL_ENV"
    }


class Installed:
    """这个环境里装着的 loommux，在 ``place`` 里用它。"""

    def __init__(self, place: Path) -> None:
        self.place = place
        self.environment = _environment()
        self.program = str(Path(sysconfig.get_path("scripts")) / "loommux")

    def copies(self) -> None:
        """随包的副本导入得了，都出自这个环境。"""

        done = self._run([sys.executable, "-I", "-c", _PROBE])
        _accept(done.returncode == 0, "导入 loommux 与随包的副本", otherwise=done.stderr)
        told = json.loads(done.stdout.splitlines()[-1])
        fine = told["elsewhere"] == [] and told["parameters"] == ["doc"]
        _accept(fine, f"loommux {told['version']}：副本都出自这个环境，说明切得开", otherwise=str(told))

    @contextmanager
    def serving(self, boundary: str | None) -> Iterator[str]:
        """起守护进程，交回它的地址；离开时停下它。里面有一步不成时，把它在 stderr 上说的话接在原因后面。"""

        home = self.place / ".loommux"
        (home / "startup").mkdir(parents=True)
        settings = "port = 0\nlog_dir = None\n" + (f"boundary = {boundary!r}\n" if boundary else "")
        (home / "config.py").write_text(settings, encoding="utf-8")
        (home / "startup" / "shellwork.ipy").write_text(_STARTUP, encoding="utf-8")
        errors = self.place / "serve.stderr"
        with (
            errors.open("w", encoding="utf-8") as stderr,
            subprocess.Popen(
                [self.program, "serve", "--config", str(home), "--announce"],
                stdout=subprocess.PIPE,
                stderr=stderr,
                text=True,
                cwd=self.place,
                env=self.environment,
            ) as server,
        ):
            assert server.stdout is not None
            try:
                url = server.stdout.readline().strip()
                _accept(url, "守护进程起来，报出地址")
                yield url
            except RejectedError as error:
                raise RejectedError(f"{error}\n{_told(errors)}") from None
            except Exception as error:
                # 没料到的照样往外抛，栈照印；守护进程说的话跟在栈后面。
                error.add_note(_told(errors))
                raise
            finally:
                code = _stopped(server)
        _accept(code == 0, "守护进程停得下来", otherwise=f"退出码 {code}\n{errors.read_text(encoding='utf-8')}")

    def ask(self, url: str, *arguments: str, stdin: str | None = None) -> str:
        """一条命令，交回它的标准输出。"""

        done = self._run([self.program, "--url", url, *arguments], stdin=stdin)
        if done.returncode != 0:
            raise RejectedError(f"loommux {' '.join(arguments)}：退出码 {done.returncode}\n{done.stdout}{done.stderr}".rstrip())
        return done.stdout

    def _run(self, command: list[str], *, stdin: str | None = None) -> subprocess.CompletedProcess[str]:
        return subprocess.run(command, input=stdin, capture_output=True, text=True, check=False, cwd=self.place, env=self.environment)


def _told(errors: Path) -> str:
    return f"守护进程的 stderr：\n{errors.read_text(encoding='utf-8')}".rstrip()


def _stopped(server: subprocess.Popen[str]) -> int:
    """照 Ctrl+C 停下守护进程，交回退出码；停不下来就收掉它，不留在机器上。"""

    # 走到这里只剩停下它，这一段有自己的上界。总的时限若在等它的时候到，异常会越过下面的 kill，离开 Popen 时就没有上界地等它。
    signal.alarm(0)
    server.send_signal(signal.SIGINT)
    try:
        return server.wait(timeout=_STOP_SECONDS)
    except subprocess.TimeoutExpired:
        server.kill()
        return server.wait()


def _opens_page(url: str) -> None:
    step = "页面打得开"
    try:
        # 回环地址直连，不读环境里的代理。
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(url, timeout=10) as answer:
            body = answer.read()
    except urllib.error.HTTPError as error:
        unbuilt = "：这一份分发物多半没有先建页面" if error.code == 404 else ""
        _accept(False, step, otherwise=f"{url} 回 {error.code}{unbuilt}")
    except OSError as error:
        # 连不上是 URLError，读到一半超时是 TimeoutError。
        _accept(False, step, otherwise=f"{url}：{error}")
    else:
        _accept(b"<html" in body, step, otherwise=repr(body[:500]))


def _uses_a_kernel(installed: Installed, url: str) -> None:
    """领一台，交一格，回收；格子派生的那个逃出进程组的进程，随回收一起没有。"""

    kernel = json.loads(installed.ask(url, "daemon", "create", "--description", "验收"))["value"]
    ready = installed.ask(url, "wait", kernel, "--done-within", "60", "--longest-quiet", "60")
    _accept(ready == "kernel 空闲，这一生还没交过格子\n", "kernel 起得来", otherwise=ready)
    mark = f"600.{os.getpid()}"
    page = installed.ask(url, "cell", kernel, stdin=_CELL.format(mark=mark))
    said = page.splitlines()[1:]
    _accept(len(said) == 1 and said[0].startswith("42 True "), "交得了一格，shellwork 开机就在", otherwise=page)
    print(f"  这一生的边界：{said[0].split()[-1]}", flush=True)
    _accept(_sleeps(mark), "格子派生了一个逃出进程组的进程")
    installed.ask(url, "kernel", kernel, "recycle")
    deadline = time.monotonic() + 10
    while _sleeps(mark) and time.monotonic() < deadline:
        time.sleep(0.05)
    _accept(not _sleeps(mark), "回收把它一起收掉")


def _sleeps(mark: str) -> bool:
    """命令行是 ``sleep <记号>`` 的进程还在不在。``ps`` 在 Linux 与 macOS 上都有。"""

    listed = subprocess.run(["ps", "-A", "-o", "args="], capture_output=True, text=True, check=True).stdout
    return f"sleep {mark}" in (line.strip() for line in listed.splitlines())


def _give_up(_number: int, _frame: object) -> None:
    raise RejectedError("到了时限还没有走完")


def main() -> None:
    parser = argparse.ArgumentParser(description="装好的 loommux 真的用得了：用哪个环境的解释器跑，验的就是那个环境里的那一份")
    parser.add_argument("--boundary", help="配置里写哪一种边界；不写用这个操作系统的默认")
    parser.add_argument("--page", action="store_true", help="页面也要打得开：这一份分发物是先建了页面再打的")
    parser.add_argument(
        "--within", type=int, default=120, metavar="SECONDS", help=f"走完的时限，只防挂住，停下守护进程另有 {_STOP_SECONDS} 秒；默认 120"
    )
    given = parser.parse_args()
    # 时限在这里面：由外面收掉这个进程的话，它起的守护进程没有人停。
    signal.signal(signal.SIGALRM, _give_up)
    signal.alarm(given.within)
    try:
        with tempfile.TemporaryDirectory(prefix="loommux-accept-") as place:
            installed = Installed(Path(place))
            installed.copies()
            with installed.serving(given.boundary) as url:
                if given.page:
                    _opens_page(url)
                _uses_a_kernel(installed, url)
    except RejectedError as error:
        sys.exit(f"✗ {error}")


if __name__ == "__main__":
    main()
