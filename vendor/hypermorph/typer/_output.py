"""管道每行取得一个完整的公开 JSON 值，写入与刷新都属于 output 阶段。"""

from typing import TextIO

from hypermorph.objects.public_values import wire_json

from ._diagnostics import Execution


def emit(payload: dict[str, object], output: TextIO, execution: Execution) -> None:
    execution.stage = "output"
    output.write(wire_json(payload).decode("utf-8") + "\n")
    output.flush()
