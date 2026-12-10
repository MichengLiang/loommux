"""终端名字：命令与参数在终端里叫什么，以及建树之前核对转换以后的名字（docs/reference/typer.rst 的“建树时的名字冲突”）。

SDK 自带的叶子 ``snapshot``、``watch`` 叫什么、说什么也写在这里。Typer 投影、一次性投影的生成器与运行器都从这里取，
两种终端的名字与自带叶子的说明是同一份。只导入标准库，与 ``inputs`` 住在一处。
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from .inputs import input_mode

if TYPE_CHECKING:
    from hypermorph.objects.descriptors import ObjectDescriptor

SNAPSHOT_HELP = "读取一份完整当前快照。"
WATCH_HELP = "逐行输出完整当前快照，直到对象结束、到点或停止。"
WATCH_TIMEOUT_HELP = "最多观察多少秒，包括首帧等待；省略时持续观察。"


def cli_name(name: str) -> str:
    """Python 名字在终端里的写法：小写，``_`` 换成 ``-``。

    :raises ValueError: 转换以后不是可用的命令名或长选项名。
    """
    result = name.lower().replace("_", "-")
    if re.fullmatch(r"\w[\w-]*", result) is None:
        raise ValueError(f"{name!r} becomes unusable CLI name {result!r}")
    return result


def _claim(used: dict[str, str], name: str, owner: str) -> None:
    if name in used:
        raise ValueError(f"{owner} collides at {name!r} with {used[name]}")
    used[name] = owner


def check_names(descriptor: ObjectDescriptor) -> None:
    """核对一个类转换以后的全部名字：命令之间、命令与 ``snapshot``/``watch``、同一命令的选项、布尔的反旗与帮助旗。

    :raises ValueError: 两样东西落到同一个终端名字上，消息写出双方。
    """
    commands = {"snapshot": "SDK snapshot", "watch": "SDK watch"}
    for command in descriptor.commands:
        _claim(commands, cli_name(command.name), f"command {command.name!r}")
        # 每条叶子命令只有自动帮助旗；补全安装旗位于无业务参数的根组。
        options = {"--help": "help"}
        for parameter in command.parameters:
            name = cli_name(parameter.name)
            owner = f"{command.name}.{parameter.name}"
            _claim(options, f"--{name}", owner)
            mode = input_mode(parameter.kind, parameter.value_schema, has_default=parameter.has_default, definitions=descriptor.schema_definitions)
            if mode == "boolean":
                _claim(options, f"--no-{name}", f"{owner} negative flag")
