"""观察者写下的日志：每次 ``cell``、``look``、``wait`` 一行，带着闹钟与结局；被拒的说为什么。

见 :ref:`日志：发生过什么，写给看守的人与复盘的人`。
"""

import logging
from datetime import UTC, datetime
from typing import Any

import pytest
from hypermorph import CommandUnavailableError
from keepers import KernelFactory
from logbook import requests

import loommux
from loommux.contract import header


def _without_times(fields: dict[str, Any]) -> dict[str, Any]:
    """三样时间每次都不同，先看它们在，再放到一边；这里没有睡过觉。"""

    assert isinstance(fields["seconds"], float) and fields["seconds"] >= 0
    assert datetime.fromisoformat(fields["started"]) <= datetime.now(UTC) and fields["asleep"] is None
    return {key: value for key, value in fields.items() if key not in ("started", "seconds", "asleep")}


async def test_every_request_leaves_one_line_with_its_outcome_and_alarms(
    idle_kernel: KernelFactory, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    async with idle_kernel() as build:
        # 夹具等它空闲的那一次 wait 也记了一行：只看这里起的请求。
        caplog.clear()
        await loommux.cell(build, "%%loommux --done-within 20 --longest-quiet 15\n1 + 1")
        assert (await loommux.cell(build, "import time\ntime.sleep(3)", done_within=0.5)).reason == "overdue"
        with pytest.raises(CommandUnavailableError):
            await loommux.cell(build, "2")
        await loommux.look(build, "3")
        assert (await loommux.wait(build, done_within=10)).reason == "reached"
        with pytest.raises(header.HeaderError):
            await loommux.cell(build, "%%loommux --done-within abc\n1")
        # 两处都说了的以参数为准，参数没说的取格子头：闹钟的有效值就在这一行里。
        await loommux.cell(build, "%%loommux --done-within 5 --longest-quiet 15 --watch theirs\n1", done_within=20, watches=("ours",))
        with pytest.raises(header.KernelMismatchError):
            await loommux.cell(build, "%%loommux --kernel 2\n1")
    seen = [(name, _without_times(fields)) for name, fields in requests(caplog)]
    on_build = {"kernel": "1", "door": "protocol"}
    assert seen == [
        (
            "cell.request",
            {
                **on_build,
                "lines": 2,
                "done_within": 20.0,
                "longest_quiet": 15.0,
                "written": ["done_within", "longest_quiet"],
                "watches": None,
                "full_output": None,
                "ticket": "cell-1",
                "outcome": "reached",
            },
        ),
        (
            "cell.request",
            {
                **on_build,
                "lines": 2,
                "done_within": 0.5,
                "longest_quiet": 10.0,
                "written": ["done_within"],
                "watches": None,
                "full_output": None,
                "ticket": "cell-2",
                "outcome": "overdue",
            },
        ),
        # 一次请求一行：被拒的不交，没有票号；拒收的那句话认回代码，忙着的是哪一格另记。
        (
            "cell.request",
            {
                **on_build,
                "lines": 1,
                "done_within": 10.0,
                "longest_quiet": 10.0,
                "written": None,
                "watches": None,
                "full_output": None,
                "outcome": "refused",
                "reason": "busy",
                "busy_with": "In [2]",
            },
        ),
        (
            "look.request",
            {
                **on_build,
                "lines": 1,
                "done_within": 10.0,
                "longest_quiet": 10.0,
                "written": None,
                "full_output": None,
                "ticket": "look-1",
                "outcome": "reached",
            },
        ),
        (
            "wait.request",
            {**on_build, "watches": None, "done_within": 10, "longest_quiet": 10, "written": ["done_within"], "outcome": "reached"},
        ),
        ("cell.request", {**on_build, "lines": 2, "outcome": "refused", "reason": "header_syntax"}),
        (
            "cell.request",
            {
                **on_build,
                "lines": 2,
                "done_within": 20,
                "longest_quiet": 15.0,
                "written": ["done_within", "longest_quiet"],
                "watches": ["ours"],
                "full_output": None,
                "ticket": "cell-3",
                "outcome": "reached",
            },
        ),
        (
            "cell.request",
            {
                **on_build,
                "lines": 2,
                "done_within": 10.0,
                "longest_quiet": 10.0,
                "written": None,
                "watches": None,
                "full_output": None,
                "outcome": "refused",
                "reason": "header_kernel",
            },
        ),
    ]
