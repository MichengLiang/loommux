"""kernel 这一侧的日志：经一根管道交给守护者，管道满了、断了都不碍使用者的事。

见 :ref:`日志：发生过什么，写给看守的人与复盘的人`。
"""

import contextlib
import json
import logging
import os
import threading

import anyio
import pytest
from becoming import becomes
from keepers import KernelFactory
from logbook import made, records

import loommux
from loommux.contract import delivery
from loommux.in_kernel import logs as in_kernel_logs


def _pipe_handler() -> tuple[int, int, logging.Handler]:
    reading, writing = os.pipe()
    os.set_blocking(writing, False)
    return reading, writing, in_kernel_logs._Pipe(writing, "kernel 7")


def test_a_full_pipe_drops_the_record_and_the_next_one_says_how_many() -> None:
    reading, writing, handler = _pipe_handler()
    os.set_blocking(reading, False)
    try:
        with contextlib.suppress(BlockingIOError):
            while True:
                os.write(writing, b"x" * 4096)
        handler.handle(made("丢掉的一条"))
        handler.handle(made("又丢一条"))
        with contextlib.suppress(BlockingIOError):
            while True:
                os.read(reading, 1 << 16)
        handler.handle(made("交到了"))
        written = json.loads(os.read(reading, 1 << 16))
        assert (written["message"], written["dropped"]) == ("交到了", 2)
    finally:
        os.close(reading)
        os.close(writing)


def test_a_record_longer_than_pipe_buf_arrives_whole() -> None:
    reading, writing, handler = _pipe_handler()
    received = bytearray()

    def drain() -> None:
        # 像守护者的读线程那样一直读：这一条比 PIPE_BUF 大，也比管道的 64 KiB 大。
        while not received.endswith(b"\n"):
            received.extend(os.read(reading, 1 << 16))

    try:
        reader = threading.Thread(target=drain)
        reader.start()
        handler.handle(made("长" * 100_000))
        reader.join(10)
        assert json.loads(received)["message"] == "长" * 100_000
    finally:
        os.close(reading)
        os.close(writing)


def test_a_pipe_nobody_reads_any_more_neither_raises_nor_blocks() -> None:
    reading, writing, handler = _pipe_handler()
    os.close(reading)
    try:
        handler.handle(made("守护者不在了"))
        handler.handle(made("之后的也只是丢掉"))
    finally:
        os.close(writing)


async def _relayed(caplog: pytest.LogCaptureFixture, where: str) -> logging.LogRecord:
    # kernel 的记录经管道与守护者的读线程异步到达。
    with anyio.fail_after(10):
        while True:
            for record in records(caplog, "crash"):
                if record.fields["where"] == where:  # pyright: ignore[reportAttributeAccessIssue]
                    return record
            await anyio.sleep(0.02)


async def test_the_kernel_side_reaches_the_daemon_log_and_leaves_the_user_alone(
    idle_kernel: KernelFactory, caplog: pytest.LogCaptureFixture
) -> None:
    source = (
        "import logging, os, threading\n"
        "def boom(): raise RuntimeError('loommux 的线程崩了')\n"
        "def mine(): raise RuntimeError('使用者的线程崩了')\n"
        "for name, target in (('loommux probe', boom), ('mine', mine)):\n"
        "    thread = threading.Thread(target=target, name=name); thread.start(); thread.join()\n"
        "logging.basicConfig(level=logging.INFO)\n"
        "logging.getLogger('user').info('使用者自己的日志')\n"
        "print(sorted(k for k in os.environ if k.startswith('LOOMMUX_LOG')))\n"
    )
    async with idle_kernel() as build:
        page = await loommux.cell(build, source, done_within=30)
        crashed = await _relayed(caplog, "线程 loommux probe")
        assert (crashed.origin, crashed.fields["kernel"], crashed.levelno) == ("kernel 1", "1", logging.ERROR)  # pyright: ignore[reportAttributeAccessIssue]
        assert "RuntimeError: loommux 的线程崩了" in str(crashed.exc_text)
        # 使用者的线程与日志是格子的内容：照旧在那一页上，不进守护者的日志。
        # 输出是终端原文：Python 3.13 给线程崩溃的回溯上不上色，看 kernel 进程的 fd 2 是不是终端（守护者在终端里起时就是）。
        # 比的是读的人看得见的字。
        seen = delivery.visible(page.output)
        assert "RuntimeError: 使用者的线程崩了" in seen
        assert "loommux 的线程崩了" not in seen
        assert "INFO:user:使用者自己的日志" in seen
        assert seen.rstrip().endswith("[]")
        assert not any("使用者" in record.getMessage() for record in caplog.records)

        # 重启是新的一生、新的一根管道。
        await build.restart()
        await becomes(build, loommux.is_idle)
        again = "import threading\ndef boom(): raise RuntimeError('又一生')\nt = threading.Thread(target=boom, name='loommux again'); t.start(); t.join()"
        await loommux.cell(build, again, done_within=30)
        assert "RuntimeError: 又一生" in str((await _relayed(caplog, "线程 loommux again")).exc_text)
