"""命令行（:ref:`命令行`）：一位信使，每次调用一个请求。

帮助与用法错不连服务。其余的起一个真守护进程，像只有 Bash 的 Agent 那样每次带上地址与 kernel 的号；交回的那一页写在
stdout。多数在进程内调用 ``cli.main``；Ctrl+C、kernel 里起的命令行、``python -m`` 与导入闭包要真的新进程。

见 :ref:`命令行：每一样公共能力一条命令`、:ref:`最后操作与回收`、:ref:`在场：有人一直踩，就别收`、:ref:`格子头：提交与等待写在一起`。
"""

import inspect
import io
import json
import os
import re
import runpy
import selectors
import signal
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from configs import config_dir
from gates import GateFactory
from project import ROOT
from testguards.tiers import tier

import loommux

# serving 在这里导入，不用它：serve 与生成帮助的脚本要导入守护进程的入口，它经 fastmcp → jsonref → requests 带进 urllib3，urllib3 导入时开一个 AF_INET6
# 套接字探 IPv6（urllib3/util/connection.py 的 HAS_IPV6）：在收集时导入，这个套接字不记在哪条单元测试头上。
from loommux import (
    cli,
    serving,  # noqa: F401
)
from loommux.contract import config, header
from loommux.contract.names import KERNEL_VARIABLE, URL_VARIABLE
from loommux.observer import waiting

COMMAND = [sys.executable, "-m", "loommux"]
# 这个地址上没有人听：帮助与用法错若去连它，测试就会挂住（WSL 里连没人听的回环端口要等约 127 秒）。
NOWHERE = "http://127.0.0.1:9"

type Ran = tuple[int, str, str]
type Run = Callable[..., Ran]


@pytest.fixture
def run(capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> Run:
    """在进程内运行一次命令行，交回退出码、stdout 与 stderr；``stdin`` 给时替换标准输入。"""

    def invoke(*args: str, stdin: str | None = None) -> Ran:
        if stdin is not None:
            monkeypatch.setattr(sys, "stdin", io.StringIO(stdin))
        capsys.readouterr()
        try:
            code = cli.main(list(args))
        except SystemExit as exited:
            code = exited.code if isinstance(exited.code, int) else 1
        out, err = capsys.readouterr()
        return code, out, err

    return invoke


@pytest.fixture
def never_connect(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("这一次不该连任何地址")

    monkeypatch.setattr(cli, "post", refuse)


@pytest.mark.parametrize(
    "args",
    [
        ["--help"],
        ["daemon", "--help"],
        ["daemon", "set-recycle-when", "--help"],
        ["board", "--help"],
        ["board", "select", "--help"],
        ["presence", "heartbeat", "--help"],
        ["attend", "--help"],
        ["kernel", "7", "--help"],
        ["kernel", "7", "submit", "--help"],
        ["serve", "--help"],
    ],
)
def test_help_needs_no_service(args: list[str], run: Run, never_connect: None) -> None:
    code, out, _ = run("--url", NOWHERE, *args)
    assert code == 0 and out, out


@pytest.mark.parametrize(
    ("settings", "problem"),
    [
        # 没有时间的筛选存不成自动回收。
        ({"recycle_when": {"undeclared": {"idle_minutes": None, "away_minutes": None, "running": "include"}}}, "要写时间"),
        ({"prot": 8812}, "不认识的设置 'prot'"),
        # 名字的形状对，这台机器上却没有这一种边界：同样是配置不成立，说出有哪几种。
        ({"boundary": "cgroup"}, "boundary = 'cgroup' 不对，这台机器上没有 'cgroup' 这一种边界；有的是 systemd_scope、process_tree"),
    ],
)
def test_serve_refuses_a_config_that_does_not_hold(settings: dict[str, object], problem: str, run: Run, tmp_path: Path) -> None:
    # 写错的配置不带着默认值跑上一天：在绑端口之前说出来，以 2 退出。
    code, _, err = run("serve", "--config", str(config_dir(tmp_path, **settings)))
    assert code == 2 and "配置不成立" in err and problem in err, err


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
    assert config.reachable(host, 8811) == url


@pytest.mark.parametrize(
    ("command", "function", "reader"), [("cell", waiting.cell, "cell"), ("look", waiting.look, "look"), ("wait", waiting.wait, "wait")]
)
def test_the_page_commands_borrow_their_words(command: str, function: object, reader: header.Reader, run: Run) -> None:
    # 说明一份正文（:ref:`说明：一份正文，各扇门各自读`）：帮助是同名函数的 docstring 整段，字段在内（交进去的格子在 IPython
    # 里，Python 的写法在格子里照样用），终端自己的那几句接在后面；usage 行把格子头的选项写在 KERNEL 后面。
    code, out, _ = run(command, "--help")
    assert code == 0, out
    body = inspect.getdoc(function) or ""
    assert ":param" in body and body in out
    assert out.index(body) + len(body) < out.index("当前是终端：")
    for line in header.options_help(reader).splitlines():
        assert line in out
    usage = out[: out.index("\n\n")]
    assert usage.startswith(f"usage: loommux {command} [-h] KERNEL"), usage
    assert header.usage(reader) in " ".join(usage.split()), usage


def test_the_program_help_is_the_package_docstring_then_the_terminal(run: Run) -> None:
    code, out, _ = run("--help")
    assert code == 0, out
    body = inspect.getdoc(loommux) or ""
    assert body.startswith("loommux：IPython 的 Agent 前端。")
    assert body in out
    assert out.index(body) + len(body) < out.index("当前是终端：")


def test_the_generated_files_are_what_the_source_writes() -> None:
    # 命令行看帮助、挂命令树时不导入守护者与观察者，读随包的两份生成物；页面读的类型与浏览器测试开对象用的类的描述是页面与
    # 守护者之间的契约。改了源码忘了重写，这里拦下：领域类变了，Python 的测试先红，不靠人记得去改页面与夹具。
    generated = runpy.run_path(str(ROOT / "scripts/export_generated.py"))
    stale = [path.name for path in generated["PROJECTION"].stale()]
    if (ROOT / "src/loommux/help.json").read_text(encoding="utf-8") != generated["help_text"]():
        stale.append("help.json")
    # 只说该做什么，不把两份原文摊开比：几十行 JSON 会把这一句淹掉。
    if stale:
        pytest.fail(f"{'、'.join(stale)} 过时了：跑 just generated", pytrace=False)


@pytest.mark.integration
def test_one_call_loads_no_daemon_or_observer() -> None:
    # 命令行的导入闭包就是每次调用的启动成本：标准库、Hypermorph 的一次性运行器与几个轻模块。
    program = """
import sys
import loommux.cli
heavy = {"httpx", "typer", "anyio", "pydantic", "IPython", "jupyter_client", "tiktoken", "fastapi", "asyncio"}
print(sorted(heavy & {name.split(".")[0] for name in sys.modules}))
"""
    result = subprocess.run([sys.executable, "-c", program], capture_output=True, text=True, timeout=30, check=True)
    assert result.stdout.strip() == "[]", result.stdout


@pytest.mark.parametrize(
    ("args", "stdin", "problem"),
    [
        (["cell", "7", "--wai", "5", "--source", "x"], None, "--wai"),
        (["cell", "--done-within", "5", "7", "--source", "x"], None, "号写在选项前面"),
        (["wait", "7", "--full-output"], None, "wait 不认 --full-output"),
        (["look", "7", "--watch", "t", "--source", "x"], None, "一眼不认 --watch"),
        (["cell", "7"], "  \n", "没有要交的代码"),
        (["cell", "build", "--source", "x"], None, "'build' 不是 kernel 的号"),
        (["kernel", "小汤/build", "interrupt"], None, "不是 kernel 的号"),
        (["board", "snapshot", "--done-within", "5"], None, "--done-within"),
    ],
)
def test_usage_errors_exit_2_before_connecting(args: list[str], stdin: str | None, problem: str, run: Run, never_connect: None) -> None:
    code, out, err = run("--url", NOWHERE, *args, stdin=stdin)
    assert code == 2 and out == "" and problem in err, (code, out, err)


@pytest.fixture(scope="module")
@tier("integration")
def daemon_url(tmp_path_factory: pytest.TempPathFactory) -> Iterator[str]:
    home = config_dir(tmp_path_factory.mktemp("daemon"))
    with subprocess.Popen(
        [*COMMAND, "serve", "--config", str(home), "--announce"],
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
        cwd=home.parent,
    ) as server:
        assert server.stdout is not None
        url = server.stdout.readline().strip()
        try:
            yield url
        finally:
            server.send_signal(signal.SIGINT)
            server.wait(timeout=60)


def _create(run: Run, url: str, description: str) -> str:
    """申请一台、等它空闲，交回守护者发的号：几条测试共用一个守护者、先后随机，号由交回的值说。"""

    code, out, err = run("--url", url, "daemon", "create", "--description", description)
    assert code == 0, (code, out, err)
    kernel = json.loads(out)["value"]
    assert re.fullmatch(r"[1-9][0-9]*", kernel), out
    # 申请以后接着等：wait 等过启动，醒来就能交格子。
    code, out, err = run("--url", url, "wait", kernel, "--done-within", "60", "--longest-quiet", "60")
    assert code == 0 and out == "kernel 空闲，这一生还没交过格子\n", (code, out, err)
    return kernel


def test_a_bash_agent_selects_with_the_same_filter(daemon_url: str, run: Run) -> None:
    # 看板的 select 是投影出来的命令：参数写一段 JSON，就是页面上那个筛选。
    kernel = _create(run, daemon_url, "picked")
    code, out, err = run(
        "--url",
        daemon_url,
        "board",
        "select",
        "--group",
        "undeclared",
        "--condition",
        '{"idle_minutes": null, "away_minutes": null, "running": "exclude"}',
    )
    assert code == 0, err
    assert kernel in {pick["kernel"] for pick in json.loads(out)["value"]}, out
    code, out, err = run(
        "--url",
        daemon_url,
        "board",
        "select",
        "--group",
        "undeclared",
        "--condition",
        '{"idle_minutes": 60, "away_minutes": null, "running": "include"}',
    )
    assert code == 0 and kernel not in {pick["kernel"] for pick in json.loads(out)["value"]}, (out, err)
    # 点一下（在场簿的 heartbeat）：它这一家搬进有声明的一组。
    code, out, err = run("--url", daemon_url, "presence", "heartbeat", "--kernel", kernel)
    assert code == 0, err
    code, out, err = run(
        "--url",
        daemon_url,
        "board",
        "select",
        "--group",
        "declared",
        "--condition",
        '{"idle_minutes": null, "away_minutes": null, "running": "exclude"}',
    )
    assert code == 0 and kernel in {pick["kernel"] for pick in json.loads(out)["value"]}, (out, err)
    code, _, err = run("--url", daemon_url, "presence", "heartbeat", "--kernel", "999999")
    assert code == 1 and "999999" in err, err


def test_a_refused_projected_command_keeps_the_terminal_contract(daemon_url: str, run: Run) -> None:
    # 投影的命令照 Hypermorph 的终端合同：守卫拒收以 1 退出，stderr 一行诊断，stdout 不写。
    kernel = _create(run, daemon_url, "idle")
    code, out, err = run("--url", daemon_url, "kernel", kernel, "interrupt")
    assert code == 1 and out == "", (code, out)
    assert json.loads(err)["identifier"].endswith("CommandUnavailableError"), err


def took(coordinate: str, *rest: str) -> str:
    """一段第一行的样子：坐标、kernel 打下的耗时（每次不同），再接 rest；末尾的冒号由调用的一方写。"""

    return " · ".join([re.escape(coordinate), r"(\d+ ms|\d+\.\d s)", *map(re.escape, rest)])


def test_a_cell_from_stdin_and_a_glance(daemon_url: str, run: Run) -> None:
    kernel = _create(run, daemon_url, "stdin")
    code, out, err = run("--url", daemon_url, "cell", kernel, stdin="for i in range(3):\n    print(i * 21)\n")
    assert code == 0, err
    lines = out.splitlines()
    assert re.fullmatch(took("Out[1]") + ":", lines[0]) and lines[1:] == ["0", "21", "42"], out
    code, out, err = run("--url", daemon_url, "look", kernel, "--source", "40 + 2")
    assert code == 0 and re.fullmatch(took("看一眼") + ":", out.splitlines()[0]), (out, err)
    assert out.splitlines()[1:] == ["42"], out


def test_keep_waiting_on_the_main_shell_then_on_a_watch(daemon_url: str, run: Run, gate: GateFactory) -> None:
    kernel = _create(run, daemon_url, "loop")
    # 格子停在闸门上：闹钟一定先响，第二格一定撞上它还在跑；之后才放它走。
    held = gate("loop")
    code, out, _ = run("--url", daemon_url, "cell", kernel, "--done-within", "0.5", "--source", held.holds + "print('done')")
    # 闹钟先响也是一页：以 0 退出，第一行说为什么醒。
    assert code == 0 and re.fullmatch(took("Out[1]", "还在跑 · 过了预计的 0.5 s · 接着等用 wait"), out.splitlines()[0]), out
    code, out, err = run("--url", daemon_url, "cell", kernel, "--source", "1")
    assert code == 1 and out == "" and "In [1] 还没跑完" in err, (code, out, err)
    held.open()
    # 预估照实际写：放开以后几百毫秒就完，差不出 10 秒，第一行不写对账那一项。
    code, out, _ = run("--url", daemon_url, "wait", kernel, "--done-within", "5", "--longest-quiet", "5")
    assert code == 0 and re.fullmatch(took("Out[1]") + ":", out.splitlines()[0]), out
    assert out.splitlines()[1:] == ["done"], out

    source = "import anyio\nasync def run():\n    await anyio.sleep(1)\n    print('3 passed')\nwatches.start('test', run())"
    code, out, _ = run(
        "--url", daemon_url, "cell", kernel, "--watch", "test", "--done-within", "5", "--longest-quiet", "5", "--source", source
    )
    assert code == 0 and re.fullmatch(took("watch test") + ":", out.splitlines()[-2]), out
    assert out.splitlines()[-1] == "3 passed", out
    code, out, _ = run("--url", daemon_url, "wait", kernel, "--watch", "test")
    # 点名监视的 wait 只画监视。
    assert code == 0 and re.fullmatch(took("watch test") + ":", out.splitlines()[0]), out


def test_an_alarm_on_the_command_line_outweighs_the_header(daemon_url: str, run: Run) -> None:
    kernel = _create(run, daemon_url, "twice")
    source = "%%loommux --done-within 0.1\nimport time; time.sleep(1); print('waited')"
    code, out, err = run("--url", daemon_url, "cell", kernel, "--done-within", "20", "--source", source)
    assert code == 0 and out.splitlines()[1:] == ["waited"], (code, out, err)


def test_a_kernel_named_twice_must_be_the_same_one(daemon_url: str, run: Run) -> None:
    # KERNEL 与选项、与源码格子头里的 --kernel 指同一台照常；指向另一台是用法错。
    kernel = _create(run, daemon_url, "named")
    code, out, err = run("--url", daemon_url, "cell", kernel, "--kernel", "999999", "--source", "1")
    assert code == 2 and out == "" and f"--kernel 写的是 999999，KERNEL 是 {kernel}" in err, (code, out, err)
    code, out, err = run("--url", daemon_url, "cell", kernel, "--source", "%%loommux --kernel 999999\n1")
    assert code == 2 and out == "" and "两处指的不是同一台" in err, (code, out, err)
    code, out, _ = run("--url", daemon_url, "cell", kernel, "--kernel", kernel, "--source", f"%%loommux --kernel {kernel}\nprint(1)")
    assert code == 0 and out.splitlines()[1:] == ["1"], out


def test_a_kernel_that_is_not_there(daemon_url: str, run: Run) -> None:
    # 写的不是号（一句描述、守护者别的对象）：用法错，本地就说出号怎样写；写的是号而没有那一台，门回 404。
    for written in ("nobody", "board"):
        code, out, err = run("--url", daemon_url, "cell", written, "--source", "1")
        assert code == 2 and out == "" and f"{written!r} 不是 kernel 的号" in err, (code, out, err)
    code, out, err = run("--url", daemon_url, "cell", "999999", "--source", "1")
    assert code == 1 and out == "" and "没有号为 999999 的 kernel" in err, (code, out, err)


def test_board_watch_ends_at_its_timeout(daemon_url: str, run: Run) -> None:
    # 一直开着看的 watch 是投影挂上的叶子，走到它时才导入完整客户端；到点以 0 退出，每行一份快照。
    code, out, err = run("--url", daemon_url, "board", "watch", "--timeout", "1")
    assert code == 0, err
    assert "kernels" in json.loads(out.splitlines()[0])["state"], out


def _status_becomes(run: Run, url: str, name: str, status: str) -> None:
    """等看板上这一台的状态变成 ``status``，最多 10 秒。"""

    deadline = time.monotonic() + 10
    while True:
        code, out, err = run("--url", url, "board", "snapshot")
        assert code == 0, err
        if json.loads(out)["state"]["kernels"].get(name, {}).get("status") == status:
            return
        assert time.monotonic() < deadline, f"{name} 没有变成 {status}"
        time.sleep(0.05)


def test_ctrl_c_walks_away_and_the_cell_runs_on(daemon_url: str, run: Run, gate: GateFactory) -> None:
    kernel = _create(run, daemon_url, "walk")
    held = gate("walk")
    source = held.holds + "print('finished')"
    with subprocess.Popen(
        [*COMMAND, "--url", daemon_url, "cell", kernel, "--done-within", "30", "--longest-quiet", "30", "--source", source],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    ) as waiting_process:
        # 这一格已经交上去、命令行正在等：这时 Ctrl+C，才是“等的时候走开”。不靠睡一段时间赌它已经交上去。
        _status_becomes(run, daemon_url, kernel, "busy")
        waiting_process.send_signal(signal.SIGINT)
        stdout, _ = waiting_process.communicate(timeout=30)
    held.open()
    assert waiting_process.returncode == 130 and stdout == "", (waiting_process.returncode, stdout)
    # 走开的只是观察者：格子照常跑完。
    code, out, _ = run("--url", daemon_url, "wait", kernel, "--done-within", "30", "--longest-quiet", "30")
    assert code == 0 and out.splitlines()[1:] == ["finished"], out


def _attendees(run: Run, url: str, name: str) -> int | None:
    code, out, err = run("--url", url, "presence", "snapshot")
    assert code == 0, err
    entry = json.loads(out)["state"]["kernels"].get(name)
    return None if entry is None else entry["attendees"]


def _attendees_become(run: Run, url: str, name: str, count: int) -> None:
    deadline = time.monotonic() + 10
    while _attendees(run, url, name) != count:
        assert time.monotonic() < deadline, f"{name} 的按住没有变成 {count}"
        time.sleep(0.05)


def _first_line(process: subprocess.Popen[str], seconds: float = 10) -> str:
    """读子进程 stdout 的第一行，最多等 ``seconds`` 秒：没等到就杀掉它、以说明失败，不让测试无界地等。"""

    assert process.stdout is not None
    with selectors.DefaultSelector() as ready:
        ready.register(process.stdout, selectors.EVENT_READ)
        if not ready.select(seconds):
            process.kill()
            pytest.fail(f"{seconds} 秒内没有读到 {process.args} 的第一行")
    return process.stdout.readline()


def test_attend_holds_until_killed_and_ends_when_the_kernel_is_recycled(daemon_url: str, run: Run) -> None:
    # 在场的常驻踩法：挂在后台的 attend 被 kill -9，连接随之关闭，门当场摘掉它。
    kernel = _create(run, daemon_url, "held")
    attend = [*COMMAND, "--url", daemon_url, "attend", kernel]
    with subprocess.Popen(attend, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) as holder:
        assert _first_line(holder).startswith(f"按住 {kernel}")
        _attendees_become(run, daemon_url, kernel, 1)
        holder.kill()
    _attendees_become(run, daemon_url, kernel, 0)

    with subprocess.Popen(attend, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) as holder:
        _first_line(holder)
        _attendees_become(run, daemon_url, kernel, 1)
        code, _, err = run("--url", daemon_url, "kernel", kernel, "recycle")
        assert code == 0, err
        _, stderr = holder.communicate(timeout=30)
    assert holder.returncode == 1 and f"kernel {kernel} 被回收了" in stderr, (holder.returncode, stderr)

    code, out, err = run("--url", daemon_url, "attend", "999999")
    assert code == 1 and out == "" and "没有号为 999999 的 kernel" in err, (code, out, err)


def test_inside_a_kernel_the_command_line_reaches_its_own_daemon(daemon_url: str, run: Run) -> None:
    # 格子里起的命令行不带 --url：它读的是守护者写进这一生的地址，看板上就有这个 kernel 自己。
    kernel = _create(run, daemon_url, "inside")
    source = (
        "import json, os, subprocess, sys\n"
        "r = subprocess.run([sys.executable, '-m', 'loommux', 'board', 'snapshot'], capture_output=True, text=True, timeout=60)\n"
        "print(r.returncode, os.environ['LOOMMUX_KERNEL'] in json.loads(r.stdout)['state']['kernels'])\n"
    )
    code, out, _ = run("--url", daemon_url, "cell", kernel, "--done-within", "90", "--longest-quiet", "90", stdin=source)
    assert code == 0 and out.splitlines()[1:] == ["0 True"], out


def test_the_address_comes_from_the_environment(daemon_url: str, run: Run, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(URL_VARIABLE, daemon_url)
    code, out, err = run("board", "snapshot")
    assert code == 0 and "kernels" in out, err


def test_an_explicit_url_wins_over_the_environment(daemon_url: str, run: Run, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(URL_VARIABLE, NOWHERE)
    code, out, err = run("--url", daemon_url, "board", "snapshot")
    assert code == 0 and "kernels" in out, err


@pytest.mark.parametrize("args", [["board", "snapshot"], ["kernel", "7", "interrupt"], ["cell", "7", "--source", "1"], ["attend", "7"]])
def test_inside_a_kernel_without_an_address_it_does_not_guess_the_default(
    args: list[str], run: Run, never_connect: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    # 环境里有名字没有地址：守护者没有交出地址。退回 8811 会连上那里的另一个守护者（实测过）；
    # 命令行在挑出任何一片叶子去连之前就停下。
    monkeypatch.delenv(URL_VARIABLE, raising=False)
    monkeypatch.setenv(KERNEL_VARIABLE, "7")
    code, _, err = run(*args)
    assert code == 1, err
    assert "这个 kernel（7）" in err and "没有交出地址" in err and "--url" in err, err


def test_inside_a_kernel_without_an_address_an_explicit_url_still_counts(
    daemon_url: str, run: Run, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv(URL_VARIABLE, raising=False)
    monkeypatch.setenv(KERNEL_VARIABLE, "orphan")
    code, out, err = run("--url", daemon_url, "board", "snapshot")
    assert code == 0 and "kernels" in out, err


def test_the_address_comes_from_the_nearest_config(daemon_url: str, run: Run, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    # 这棵树里敲哪一条命令，都从最近的 .loommux/ 读守护者听在哪里：在它下面的子目录里也一样（:ref:`谁读它`）。
    monkeypatch.delenv(URL_VARIABLE, raising=False)
    monkeypatch.delenv(KERNEL_VARIABLE, raising=False)
    config_dir(tmp_path, port=int(daemon_url.rsplit(":", 1)[1]))
    (deeper := tmp_path / "project" / "src").mkdir(parents=True)
    monkeypatch.chdir(deeper)
    code, out, err = run("board", "snapshot")
    assert code == 0 and "kernels" in out, err


def test_a_config_whose_port_the_system_picks_is_no_address(
    run: Run, never_connect: None, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # 端口 0 由系统挑，命令行不知道是几号：说出来，不去连一个叫 :0 的地址。
    monkeypatch.delenv(URL_VARIABLE, raising=False)
    monkeypatch.delenv(KERNEL_VARIABLE, raising=False)
    config_dir(tmp_path, port=0)
    monkeypatch.chdir(tmp_path)
    code, _, err = run("board", "snapshot")
    assert code == 1 and "端口是 0" in err and "--url" in err, err


def test_init_writes_a_commented_directory_and_keeps_what_is_there(run: Run, never_connect: None, tmp_path: Path) -> None:
    code, out, _ = run("init", str(tmp_path))
    home = tmp_path / ".loommux"
    assert code == 0 and f"新建 {home / 'config.py'}" in out and (home / "startup").is_dir(), out
    (home / "config.py").write_text("port = 8812\n", encoding="utf-8")
    code, out, _ = run("init", str(tmp_path))
    assert code == 0 and f"原来就在 {home / 'config.py'}" in out, out
    assert config.load(home).port == 8812


@pytest.mark.integration
def test_python_m_runs_the_same_commands() -> None:
    result = subprocess.run(
        [*COMMAND, "--help"], capture_output=True, text=True, timeout=30, check=False, env={**os.environ, "COLUMNS": "200"}
    )
    assert result.returncode == 0 and all(name in result.stdout for name in ("serve", "cell", "look", "wait", "daemon", "board", "kernel"))
