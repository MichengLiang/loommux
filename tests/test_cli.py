"""命令行（docs/reference/spec.rst 的“命令行”）：每一样公共能力一条命令。

帮助与用法错不连服务。其余的起一个真守护进程，只用 ``kernel-wait`` 命令干活，像只有 Bash 的 Agent 那样：每次一个新进程，
带上地址与 kernel 的名字；交回的那一页写在 stdout。
"""

import json
import os
import re
import signal
import subprocess
import sys
import time
from collections.abc import Iterator
from pathlib import Path

import pytest
import typer
from typer.testing import CliRunner

from kernel_wait import cli, header, waiting
from kernel_wait.cli import app, reachable
from kernel_wait.kernels import NAME_VARIABLE, URL_VARIABLE

COMMAND = [sys.executable, "-m", "kernel_wait"]
# 这个地址上没有人听：帮助与用法错若去连它，测试就会挂住（WSL 里连没人听的回环端口要等约 127 秒）。
NOWHERE = "http://127.0.0.1:9"


def kernel_wait(*args: str, url: str = NOWHERE, stdin: str | None = None, timeout: float = 90) -> subprocess.CompletedProcess[str]:
    return subprocess.run([*COMMAND, "--url", url, *args], input=stdin, capture_output=True, text=True, timeout=timeout, check=False)


@pytest.mark.parametrize(
    "args",
    [
        ["daemon", "--help"],
        ["daemon", "set-recycle-when", "--help"],
        ["board", "--help"],
        ["board", "select", "--help"],
        ["kernel", "build", "--help"],
        ["kernel", "build", "submit", "--help"],
    ],
)
def test_the_projected_groups_answer_help_without_connecting(args: list[str]) -> None:
    result = CliRunner().invoke(app, ["--url", NOWHERE, *args])
    assert result.exit_code == 0, result.output


def test_serve_needs_a_time_to_say_how_running_ones_are_recycled() -> None:
    # 没有时间的筛选存不成自动回收：用法错，在绑端口之前就说出来。
    result = CliRunner().invoke(app, ["serve", "--port", "0", "--recycle-running", "include"])
    assert result.exit_code == 2 and "--recycle-after" in result.output, result.output


@pytest.mark.parametrize(
    ("host", "url"),
    [
        ("127.0.0.1", "http://127.0.0.1:8811"),
        ("0.0.0.0", "http://127.0.0.1:8811"),
        ("::", "http://[::1]:8811"),
        ("::1", "http://[::1]:8811"),
        ("192.168.1.5", "http://192.168.1.5:8811"),
    ],
)
def test_kernels_reach_a_wildcard_listener_on_loopback(host: str, url: str) -> None:
    # kernel 与守护者在同一台电脑上：听着通配地址的守护进程，交给 kernel 的是回环地址。
    assert reachable(host, 8811) == url


def test_the_address_and_the_signature_default_to_what_the_daemon_wrote_into_the_life() -> None:
    # 守护者拉起每一生时写的两个变量（design.rst 的“kernel 里的 Kernels”）：在 kernel 里起的命令行照它们连、照它们署名。
    options = {parameter.name: parameter for parameter in typer.main.get_command(app).params}
    assert options["url"].envvar == URL_VARIABLE and options["caller"].envvar == NAME_VARIABLE


@pytest.mark.parametrize(
    ("command", "function", "reader"), [("cell", waiting.cell, "cell"), ("look", waiting.look, "look"), ("wait", waiting.wait, "wait")]
)
def test_the_page_commands_borrow_their_words(command: str, function: object, reader: header.Reader) -> None:
    result = CliRunner().invoke(app, [command, "--help"], terminal_width=200)
    assert result.exit_code == 0, result.output
    first = (function.__doc__ or "").strip().splitlines()[0]
    assert first in result.output
    for line in header.options_help(reader).splitlines():
        assert line in result.output


@pytest.mark.parametrize(
    ("args", "stdin", "problem"),
    [
        (["cell", "build", "--wai", "5", "--source", "x"], None, "--wai"),
        (["cell", "--wait", "5", "build", "--source", "x"], None, "名字写在选项前面"),
        (["wait", "build", "--full-output"], None, "wait 不认 --full-output"),
        (["look", "build", "--watch", "t", "--source", "x"], None, "一眼不认 --watch"),
        (["cell", "build"], "  \n", "没有要交的代码"),
    ],
)
def test_usage_errors_exit_2_before_connecting(args: list[str], stdin: str | None, problem: str) -> None:
    result = kernel_wait(*args, stdin=stdin, timeout=30)
    assert result.returncode == 2 and result.stdout == "" and problem in result.stderr, result


@pytest.fixture(scope="module")
def daemon_url(tmp_path_factory: pytest.TempPathFactory) -> Iterator[str]:
    with subprocess.Popen(
        [*COMMAND, "serve", "--port", "0", "--announce"],
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
        cwd=tmp_path_factory.mktemp("daemon"),
    ) as server:
        assert server.stdout is not None
        url = server.stdout.readline().strip()
        try:
            yield url
        finally:
            server.send_signal(signal.SIGINT)
            server.wait(timeout=60)


def _create(url: str, name: str) -> None:
    created = kernel_wait("daemon", "create", "--name", name, url=url)
    assert created.returncode == 0 and json.loads(created.stdout) == {"value": None}, created
    # 申请以后接着等：wait 等过启动，醒来就能交格子。
    ready = kernel_wait("wait", name, "--wait", "60", "--silence", "60", url=url)
    assert ready.returncode == 0 and ready.stdout == "kernel 空闲，这一生还没交过格子\n", ready


def test_a_bash_agent_selects_with_the_same_filter(daemon_url: str) -> None:
    # 看板的 select 是投影出来的命令：参数写一段 JSON，就是页面上那个筛选（design.rst 的“最后操作与回收”）。
    _create(daemon_url, "picked")
    result = kernel_wait("board", "select", "--condition", '{"idle_minutes": null, "running": "exclude"}', url=daemon_url)
    assert result.returncode == 0, result
    assert "picked" in {pick["name"] for pick in json.loads(result.stdout)["value"]}, result.stdout
    later = kernel_wait("board", "select", "--condition", '{"idle_minutes": 60, "running": "include"}', url=daemon_url)
    assert later.returncode == 0 and "picked" not in later.stdout, later


def took(coordinate: str, *rest: str) -> str:
    """一段第一行的样子：坐标、kernel 打下的耗时（每次不同），再接 rest；末尾的冒号由调用的一方写。"""

    return " · ".join([re.escape(coordinate), r"(\d+ ms|\d+\.\d s)", *map(re.escape, rest)])


def test_a_cell_from_stdin_and_a_glance(daemon_url: str) -> None:
    _create(daemon_url, "stdin")
    result = kernel_wait("cell", "stdin", url=daemon_url, stdin="for i in range(3):\n    print(i * 21)\n")
    assert result.returncode == 0, result
    lines = result.stdout.splitlines()
    assert re.fullmatch(took("In [1]") + ":", lines[0]) and lines[1:] == ["0", "21", "42"], result.stdout
    glance = kernel_wait("look", "stdin", "--source", "40 + 2", url=daemon_url)
    assert glance.returncode == 0 and re.fullmatch(took("看一眼") + ":", glance.stdout.splitlines()[0]), glance
    assert glance.stdout.splitlines()[1:] == ["42"], glance


def test_keep_waiting_on_the_main_shell_then_on_a_watch(daemon_url: str) -> None:
    _create(daemon_url, "loop")
    early = kernel_wait("cell", "loop", "--wait", "0.5", "--source", "import time\ntime.sleep(2)\nprint('done')", url=daemon_url)
    # 闹钟先响也是一页：以 0 退出，第一行说为什么醒。
    assert early.returncode == 0 and re.fullmatch(took("In [1]", "还在跑"), early.stdout.splitlines()[0]), early
    busy = kernel_wait("cell", "loop", "--source", "1", url=daemon_url)
    assert busy.returncode == 1 and busy.stdout == "" and "cell-1" in busy.stderr, busy
    later = kernel_wait("wait", "loop", "--wait", "30", "--silence", "30", url=daemon_url)
    assert later.returncode == 0 and re.fullmatch(took("In [1]") + ":", later.stdout.splitlines()[0]), later
    assert later.stdout.splitlines()[1:] == ["done"], later

    source = "import anyio\nasync def run():\n    await anyio.sleep(1)\n    print('3 passed')\nwatches.start('test', run())"
    registered = kernel_wait("cell", "loop", "--watch", "test", "--wait", "30", "--silence", "30", "--source", source, url=daemon_url)
    assert registered.returncode == 0 and re.fullmatch(took("watch test") + ":", registered.stdout.splitlines()[-2]), registered
    assert registered.stdout.splitlines()[-1] == "3 passed", registered
    again = kernel_wait("wait", "loop", "--watch", "test", url=daemon_url)
    # 点名监视的 wait 只画监视。
    assert again.returncode == 0 and re.fullmatch(took("watch test") + ":", again.stdout.splitlines()[0]), again


def test_a_kernel_that_is_not_there(daemon_url: str) -> None:
    for name in ("nobody", "board"):
        result = kernel_wait("cell", name, "--source", "1", url=daemon_url)
        assert result.returncode == 1 and result.stdout == "" and f"没有叫 {name} 的 kernel" in result.stderr, result


def test_ctrl_c_walks_away_and_the_cell_runs_on(daemon_url: str) -> None:
    _create(daemon_url, "walk")
    source = "import time\ntime.sleep(3)\nprint('finished')"
    with subprocess.Popen(
        [*COMMAND, "--url", daemon_url, "cell", "walk", "--wait", "30", "--silence", "30", "--source", source],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    ) as waiting_process:
        time.sleep(1.5)
        waiting_process.send_signal(signal.SIGINT)
        stdout, _ = waiting_process.communicate(timeout=30)
    assert waiting_process.returncode == 130 and stdout == "", (waiting_process.returncode, stdout)
    # 走开的只是观察者：格子照常跑完。
    later = kernel_wait("wait", "walk", "--wait", "30", "--silence", "30", url=daemon_url)
    assert later.returncode == 0 and later.stdout.splitlines()[1:] == ["finished"], later


def test_inside_a_kernel_the_command_line_reaches_its_own_daemon(daemon_url: str) -> None:
    # 格子里起的命令行不带 --url：它读的是守护者写进这一生的地址，看板上就有这个 kernel 自己。
    _create(daemon_url, "inside")
    source = (
        "import subprocess, sys\n"
        "r = subprocess.run([sys.executable, '-m', 'kernel_wait', 'board', 'snapshot'], capture_output=True, text=True, timeout=60)\n"
        "print(r.returncode, 'inside' in r.stdout)\n"
    )
    result = kernel_wait("cell", "inside", "--wait", "90", "--silence", "90", url=daemon_url, stdin=source)
    assert result.returncode == 0 and result.stdout.splitlines()[1:] == ["0 True"], result


def test_an_explicit_url_wins_over_the_environment(daemon_url: str) -> None:
    environment = {**os.environ, URL_VARIABLE: NOWHERE}
    result = subprocess.run(
        [*COMMAND, "--url", daemon_url, "board", "snapshot"], env=environment, capture_output=True, text=True, timeout=60, check=False
    )
    assert result.returncode == 0 and "kernels" in result.stdout, result


def _must_not_connect(*_args: object, **_kwargs: object) -> None:
    raise AssertionError("在守护者没有交出地址的 kernel 里，命令行不该去连任何地址")


@pytest.mark.parametrize("args", [["board", "snapshot"], ["kernel", "build", "interrupt"], ["cell", "build", "--source", "1"]])
def test_inside_a_kernel_without_an_address_it_does_not_guess_the_default(args: list[str], monkeypatch: pytest.MonkeyPatch) -> None:
    # 环境里有名字没有地址：守护者没有交出地址。退回 8811 会连上那里的另一个守护者（design.rst 的“命令行”，实测过）；
    # 连的入口被换成断言，任何一次连都会让测试失败，所以这里不会碰到任何端口。
    monkeypatch.delenv(URL_VARIABLE, raising=False)
    monkeypatch.setenv(NAME_VARIABLE, "orphan")
    monkeypatch.setattr(cli.PythonClient, "remote", _must_not_connect)
    result = CliRunner().invoke(app, args)
    assert result.exit_code == 1, result.output
    assert "orphan" in result.output and "没有交出地址" in result.output and "--url" in result.output, result.output


def test_inside_a_kernel_without_an_address_an_explicit_url_still_counts(daemon_url: str) -> None:
    environment = {key: value for key, value in os.environ.items() if key != URL_VARIABLE} | {NAME_VARIABLE: "orphan"}
    result = subprocess.run(
        [*COMMAND, "--url", daemon_url, "board", "snapshot"], env=environment, capture_output=True, text=True, timeout=60, check=False
    )
    assert result.returncode == 0 and "kernels" in result.stdout, result


def test_python_m_runs_the_same_commands() -> None:
    assert Path(sys.executable).exists()
    result = subprocess.run(
        [*COMMAND, "--help"], capture_output=True, text=True, timeout=30, check=False, env={**os.environ, "COLUMNS": "200"}
    )
    assert result.returncode == 0 and all(name in result.stdout for name in ("serve", "cell", "look", "wait", "daemon", "board", "kernel"))
