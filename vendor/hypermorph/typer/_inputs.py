"""从描述读出参数的词法模式；规则本身在 ``hypermorph.oneshot.inputs``，不复写 Runtime 的注解约束或执行方的默认值排位。"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from hypermorph.clients.contracts import ContractMismatchError
from hypermorph.objects.descriptors import ObjectDescriptor, ParameterDescriptor
from hypermorph.oneshot import inputs


def input_mode(parameter: ParameterDescriptor, definitions: Mapping[str, Any] | None) -> inputs.Mode:
    return inputs.input_mode(parameter.kind, parameter.value_schema, has_default=parameter.has_default, definitions=definitions)


def require_input_modes(expected: ObjectDescriptor, actual: ObjectDescriptor) -> None:
    # 通用契约已核对命令名、参数名与种类；这里仅核对 CLI 另行依赖的词法方式。
    for before, after in zip(expected.commands, actual.commands, strict=True):
        for old, new in zip(before.parameters, after.parameters, strict=True):
            left, right = input_mode(old, expected.schema_definitions), input_mode(new, actual.schema_definitions)
            if left != right:
                raise ContractMismatchError(f"{before.name}.{old.name} CLI input mode changed from {left} to {right}")
