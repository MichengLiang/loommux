"""每一生的环境：守护者交给它的名字与地址，kernel 对象上它的版本、此刻的工作目录与起始目录。

见 :ref:`kernel 里的 Kernels：每一生知道自己是谁、守护者在哪`、:ref:`kernel 对象只放此刻`。

起真实的守护者与 kernel。

证明的规格：:ref:`对象 daemon`、:ref:`kernel 进程 <kernel-wait 规格::kernel 进程>`、:ref:`读者的翻译`。
"""

import platform
from typing import Any

import IPython
import pytest

import kernel_wait

READ = "import os; print(os.environ.get('KERNEL_WAIT_NAME'), os.environ.get('KERNEL_WAIT_URL'))"


async def test_each_life_is_told_its_name_and_the_daemon_address(daemon) -> None:
    # 这里只读环境，不连：地址上有没有人听无关紧要。
    url = "http://127.0.0.1:9"
    async with daemon(url=url) as hosted:
        assert (await hosted.runtime.snapshot("daemon"))["url"] == url
        build = await hosted.kernel()
        assert (await kernel_wait.cell(build, READ, timeout=30)).output == f"build {url}\n"

        # 重启是新的一生，同样拿到这两样。
        await build.restart()
        assert (await kernel_wait.wait(build, kernel_wait.is_idle, timeout=30)).reason == "reached"
        assert (await kernel_wait.cell(build, READ, timeout=30)).output == f"build {url}\n"


async def test_without_an_address_an_inherited_one_does_not_reach_the_kernel(monkeypatch: pytest.MonkeyPatch, daemon) -> None:
    # 守护者开在另一个守护者的 kernel 里时，它自己的环境里就有祖辈的地址。
    monkeypatch.setenv("KERNEL_WAIT_URL", "http://127.0.0.1:9")
    async with daemon() as hosted:
        assert (await hosted.runtime.snapshot("daemon"))["url"] is None
        build = await hosted.kernel()
        assert (await kernel_wait.cell(build, READ, timeout=30)).output == "build None\n"


async def test_where_a_kernel_stands_and_that_it_prints_unbuffered(monkeypatch: pytest.MonkeyPatch, tmp_path, daemon) -> None:
    # create 不给工作目录时取守护者此刻的，相对路径按它解析：命令行、门与 MCP 不写 cwd 时走的就是这条路（kernel 里的
    # Kernels.create 在客户端先解析好，另有测试）。环境带 PYTHONUNBUFFERED：格子里起的 Python 子进程不块缓冲输出，
    # 静默闹钟看得见它的进度。
    (tmp_path / "sub").mkdir()
    monkeypatch.chdir(tmp_path)
    # 跑测试的进程自己常带着它（kernel 里的 Python 就是这样），继承下去就分不出是不是守护者设的。
    monkeypatch.delenv("PYTHONUNBUFFERED", raising=False)
    async with daemon() as hosted:
        for name, cwd, expected in (("plain", None, tmp_path), ("nested", "sub", tmp_path / "sub")):
            await hosted.runtime.submit(hosted.keeper.create, name, *(() if cwd is None else (cwd,)))
            handle = await hosted.client.get(name)
            assert (await kernel_wait.wait(handle, kernel_wait.is_idle, timeout=30)).reason == "reached"
            assert (await handle.snapshot())["cwd"] == str(expected)
            woke = await kernel_wait.cell(handle, "import os; print(os.getcwd(), os.environ.get('PYTHONUNBUFFERED'))", timeout=30)
            assert woke.output == f"{expected} 1\n"


async def test_each_life_knows_its_versions_and_where_it_stands_now(tmp_path, daemon) -> None:
    # 版本是这一生答的 kernel_info；工作目录是此刻的，格子里的 %cd、一眼里的 os.chdir 之后读者在结束时读 /proc 跟上，
    # 起始目录不动；重启回到起始目录。工作目录的事件接在结束事件后面，所以等它落下，不在格子醒来的那一刻读。
    for sub in ("a", "b"):
        (tmp_path / sub).mkdir()

    def at(path: object) -> Any:
        return lambda state: state["cwd"] == str(path)

    async with daemon() as hosted:
        build = await hosted.kernel(cwd=tmp_path)
        state = await build.snapshot()
        assert (state["python"], state["ipython"]) == (platform.python_version(), IPython.__version__)
        assert state["cwd"] == state["start_dir"] == str(tmp_path)

        await kernel_wait.cell(build, f"%cd {tmp_path / 'a'}", timeout=30)
        assert (await kernel_wait.wait(build, at(tmp_path / "a"), timeout=10)).reason == "reached"
        await kernel_wait.look(build, f"import os; os.chdir({str(tmp_path / 'b')!r})", timeout=30)
        assert (await kernel_wait.wait(build, at(tmp_path / "b"), timeout=10)).reason == "reached"
        assert (await build.snapshot())["start_dir"] == str(tmp_path)

        await build.restart()
        assert (await kernel_wait.wait(build, kernel_wait.is_idle, timeout=30)).reason == "reached"
        state = await build.snapshot()
        assert (state["launch"], state["cwd"], state["python"]) == (2, str(tmp_path), platform.python_version())
