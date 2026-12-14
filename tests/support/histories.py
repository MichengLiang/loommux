"""这一生的历史库：照 IPython 的表写一个，或等 kernel 里的记录线程写下一格（:ref:`这一生的历史`）。"""

import json
import sqlite3
from collections.abc import Sequence
from contextlib import closing
from pathlib import Path
from typing import Any

import anyio
from hypermorph import ObjectHandle
from IPython.core.history import HistoryAccessor


def write_library(path: Path, rows: Sequence[tuple[int, str, list[Any] | None]]) -> Path:
    """在 ``path`` 写一个只有一个会话的历史库：每行（格子号, 输入, 输出）。输出是一串分段；为 None 时那一格的输出还没写下。"""

    with HistoryAccessor(hist_file=str(path)):
        pass  # 建出 IPython 的三张表
    with closing(sqlite3.connect(path)) as connection, connection:
        connection.execute("INSERT INTO sessions VALUES (1, '2026-11-27 00:00:00', NULL, NULL, '')")
        connection.executemany("INSERT INTO history VALUES (1, ?, ?, ?)", [(number, source, source) for number, source, _ in rows])
    for number, _, output in rows:
        if output is not None:
            write_output(path, number, output)
    return path


def write_output(path: Path, number: int, output: list[Any]) -> None:
    """记录线程写下第 ``number`` 格的输出。"""

    with closing(sqlite3.connect(path)) as connection, connection:
        connection.execute("INSERT INTO output_history VALUES (1, ?, ?)", (number, json.dumps(output)))


async def recorded(kernel: ObjectHandle[Any], number: int) -> list[Any]:
    """等真 kernel 的记录线程写下第 ``number`` 格的输出，交回它：记录线程与守护者的读者各自收尾，没有先后。"""

    with anyio.fail_after(30):
        # 等的是 kernel 里另一个线程写下的文件，没有可以等的事件。
        while (output := (await kernel.history(number, number))[0]["output"]) is None:  # noqa: ASYNC110
            await anyio.sleep(0.05)
    return output
