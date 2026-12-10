"""一次性的终端投影的生成器：开发时从对象描述写出生成物的全文（docs/reference/one-shot-terminal.rst 的“生成物”）。

生成物只放数据；解析、核对、输出与退出的规则住在运行器一处。帮助文本与 Typer 投影同源（``terminal_help``、
``parameter_help``、``terminal_object_help``），名字的转换与冲突照 Typer 投影的同一条规则。
"""

from __future__ import annotations

import json
from typing import Any

from hypermorph.clients.contracts import contract_id
from hypermorph.clients.help import parameter_help, terminal_help, terminal_object_help
from hypermorph.objects.descriptors import CommandDescriptor, ObjectDescriptor

from .inputs import input_mode
from .names import check_names, cli_name


def _command(command: CommandDescriptor, descriptor: ObjectDescriptor) -> dict[str, Any]:
    definitions = descriptor.schema_definitions
    return {
        "name": command.name,
        "cli": cli_name(command.name),
        "help": terminal_help(command, definitions),
        "parameters": [
            {
                "name": parameter.name,
                "option": f"--{cli_name(parameter.name)}",
                "kind": parameter.kind,
                "mode": input_mode(parameter.kind, parameter.value_schema, has_default=parameter.has_default, definitions=definitions),
                "required": parameter.required,
                "help": parameter_help(parameter, definitions),
            }
            for parameter in command.parameters
        ],
    }


def oneshot_spec(*descriptors: ObjectDescriptor) -> str:
    """从对象描述写出一次性终端投影的生成物全文。

    顶层按领域类名索引；同样的描述总是交回逐字节相同的文本，应用的门禁据此与随包发出的文件比较。

    :param descriptors: 类描述（``describe_type``）或线上描述（``descriptor_from_dict``），两者写出同一份。
    :returns: JSON 文本：键排序、两格缩进、非 ASCII 原样、末尾一个换行。
    :raises ValueError: 两份描述同名，或某个类的终端名字冲突（:ref:`建树时的名字冲突`）。
    """
    specs: dict[str, Any] = {}
    for descriptor in descriptors:
        if descriptor.name in specs:
            raise ValueError(f"two descriptors are both named {descriptor.name!r}")
        check_names(descriptor)
        specs[descriptor.name] = {
            "contract": contract_id(descriptor),
            "help": terminal_object_help(descriptor),
            "commands": [_command(command, descriptor) for command in descriptor.commands],
        }
    # 门禁逐字节比较：序列化的每一项都固定，同样的描述在哪台机器上都写出同一份。
    return json.dumps(specs, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
