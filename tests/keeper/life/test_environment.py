"""每一生的环境：守护者交给它的号与地址，颜色与分页那几项，kernel 对象上它的版本、此刻的工作目录与起始目录。

见 :ref:`kernel 里的 Kernels：每一生知道自己是谁、守护者在哪`、:ref:`子进程的环境：上不上色由程序定，分页写明`、:ref:`kernel 对象只放此刻`。

起真实的守护者与 kernel。

证明的规格：:ref:`对象 daemon`、:ref:`kernel 进程 <loommux 规格::kernel 进程>`、:ref:`读者的翻译`。
"""

import json
import platform
from pathlib import Path

import IPython
import pytest
from becoming import becomes
from cells import ran
from keepers import DaemonFactory

import loommux

READ = "import os; print(os.environ.get('LOOMMUX_KERNEL'), os.environ.get('LOOMMUX_URL'))"

_COLORS = ("FORCE_COLOR", "CLICOLOR_FORCE", "CLICOLOR", "TERM", "PAGER", "GIT_PAGER")
READ_COLORS = f"import json, os; print(json.dumps({{name: os.environ.get(name) for name in {_COLORS!r}}}))"
# 经管道起的 Python 子进程写一条回溯：环境里强制了颜色，它就带 ESC。
PIPED_TRACEBACK = (
    "import subprocess, sys; print('\\x1b' in subprocess.run([sys.executable, '-c', '1/0'], capture_output=True, text=True).stderr)"
)


def _plain_host(monkeypatch: pytest.MonkeyPatch) -> None:
    # 跑测试的进程自己可能就在一个 kernel 里，带着 ipykernel 设的那几项；守护者从它继承，就分不出是谁设的。
    for name in (*_COLORS, "NO_COLOR", "PYTHON_COLORS"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("TERM", "xterm-256color")


async def test_each_life_is_told_its_number_and_the_daemon_address(daemon: DaemonFactory) -> None:
    # 这里只读环境，不连：地址上有没有人听无关紧要。
    url = "http://127.0.0.1:9"
    async with daemon(url=url) as hosted:
        assert (await hosted.runtime.snapshot("daemon"))["url"] == url
        build = await hosted.kernel()
        assert (await loommux.cell(build, READ, done_within=30)).output == f"1 {url}\n"

        # 重启是新的一生，同样拿到这两样。
        await build.restart()
        await becomes(build, loommux.is_idle)
        assert (await loommux.cell(build, READ, done_within=30)).output == f"1 {url}\n"


async def test_without_an_address_an_inherited_one_does_not_reach_the_kernel(
    monkeypatch: pytest.MonkeyPatch, daemon: DaemonFactory
) -> None:
    # 守护者开在另一个守护者的 kernel 里时，它自己的环境里就有祖辈的地址。
    monkeypatch.setenv("LOOMMUX_URL", "http://127.0.0.1:9")
    async with daemon() as hosted:
        assert (await hosted.runtime.snapshot("daemon"))["url"] is None
        build = await hosted.kernel()
        assert (await loommux.cell(build, READ, done_within=30)).output == "1 None\n"


async def test_children_get_the_daemons_colors_and_no_pager(monkeypatch: pytest.MonkeyPatch, daemon: DaemonFactory) -> None:
    # ipykernel 构造 shell 时设了 FORCE_COLOR、CLICOLOR_FORCE、CLICOLOR=1、TERM=xterm-color；kernel 里改回守护者交来的样子。
    _plain_host(monkeypatch)
    async with daemon() as hosted:
        build = await hosted.kernel()
        seen = json.loads((await loommux.cell(build, READ_COLORS, done_within=30)).output)
        assert seen == dict.fromkeys(_COLORS) | {"TERM": "xterm-256color", "PAGER": "cat", "GIT_PAGER": "cat"}
        assert (await loommux.cell(build, PIPED_TRACEBACK, done_within=30)).output == "False\n"
        # 不赋值的 !cmd 跑在 pty 里：程序看见终端，自己上色，检查器照样画得出来。
        in_pty = await loommux.cell(build, "import sys\n!{sys.executable} -c '1/0'", done_within=30)
        assert "\x1b[" in in_pty.output and "ZeroDivisionError" in in_pty.output, in_pty

        # 重启是新的一生，ipykernel 又写一遍，同样改回。
        await build.restart()
        await becomes(build, loommux.is_idle)
        assert json.loads((await loommux.cell(build, READ_COLORS, done_within=30)).output) == seen


async def test_colors_said_by_the_host_or_a_startup_file_stand(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, daemon: DaemonFactory
) -> None:
    # 还原的是守护者交来的那一份，不是一律去掉；开机文件在扩展之后执行，有意设的照旧作数。
    _plain_host(monkeypatch)
    monkeypatch.setenv("CLICOLOR_FORCE", "1")
    startup = tmp_path / "colors.py"
    startup.write_text("import os\nos.environ['FORCE_COLOR'] = '1'\n")
    async with daemon(startup=[startup]) as hosted:
        build = await hosted.kernel()
        seen = json.loads((await loommux.cell(build, READ_COLORS, done_within=30)).output)
        assert (seen["CLICOLOR_FORCE"], seen["FORCE_COLOR"], seen["CLICOLOR"]) == ("1", "1", None)


async def test_where_a_kernel_stands_and_that_it_prints_unbuffered(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, daemon: DaemonFactory
) -> None:
    # create 不给工作目录时取守护者此刻的，相对路径按它解析：命令行、门与 MCP 不写 cwd 时走的就是这条路（kernel 里的
    # Kernels.create 在客户端先解析好，另有测试）。环境带 PYTHONUNBUFFERED：格子里起的 Python 子进程不块缓冲输出，
    # 静默闹钟看得见它的进度。
    (tmp_path / "sub").mkdir()
    monkeypatch.chdir(tmp_path)
    # 跑测试的进程自己常带着它（kernel 里的 Python 就是这样），继承下去就分不出是不是守护者设的。
    monkeypatch.delenv("PYTHONUNBUFFERED", raising=False)
    async with daemon() as hosted:
        for name, cwd, expected in (("plain", None, tmp_path), ("nested", "sub", tmp_path / "sub")):
            identity = (await hosted.runtime.submit(hosted.keeper.create, name, *(() if cwd is None else (cwd,)))).value
            handle = await hosted.client.get(identity)
            await becomes(handle, loommux.is_idle)
            assert (await handle.snapshot())["cwd"] == str(expected)
            woke = await loommux.cell(handle, "import os; print(os.getcwd(), os.environ.get('PYTHONUNBUFFERED'))", done_within=30)
            assert woke.output == f"{expected} 1\n"


async def test_each_life_knows_its_versions_and_where_it_stands_now(tmp_path: Path, daemon: DaemonFactory) -> None:
    # 版本是这一生答的 kernel_info；工作目录是此刻的，格子里的 %cd、一眼里的 os.chdir 之后读者在结束时读 /proc 跟上，
    # 起始目录不动；重启回到起始目录。工作目录排在结束事件前面：格子、一眼交回的那一刻读到的就已经是此刻的。
    for sub in ("a", "b"):
        (tmp_path / sub).mkdir()

    async with daemon() as hosted:
        build = await hosted.kernel(cwd=tmp_path)
        state = await build.snapshot()
        assert (state["python"], state["ipython"]) == (platform.python_version(), IPython.__version__)
        assert state["cwd"] == state["start_dir"] == str(tmp_path)

        await ran(build, f"%cd {tmp_path / 'a'}")
        assert (await build.snapshot())["cwd"] == str(tmp_path / "a")
        await loommux.look(build, f"import os; os.chdir({str(tmp_path / 'b')!r})", done_within=30)
        state = await build.snapshot()
        assert (state["cwd"], state["start_dir"]) == (str(tmp_path / "b"), str(tmp_path))

        await build.restart()
        await becomes(build, loommux.is_idle)
        state = await build.snapshot()
        assert (state["launch"], state["cwd"], state["python"]) == (2, str(tmp_path), platform.python_version())
