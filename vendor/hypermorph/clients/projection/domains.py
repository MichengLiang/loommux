"""一份投影模块中的领域类集合与每个句柄的命令；生成的名字必须互不遮蔽。"""

from __future__ import annotations

from collections.abc import Collection, Sequence

from hypermorph.objects.descriptors import CommandDescriptor, ObjectDescriptor
from hypermorph.objects.live import LiveObject


def projected_domains(domains: Sequence[type[LiveObject]]) -> Sequence[type[LiveObject]]:
    """检查一份投影的领域类集合，并原样返回。

    Python 与 TypeScript 都用 ``{类名}State``、``{类名}Handle`` 命名生成的
    类型，TypeScript 另有 ``{类名}Contract``。两个同名类（哪怕来自不同模块，
    或同一个类传了两次）会在同一个模块里生成同名定义，后者静默覆盖前者，
    客户端拿到的契约就不再对应它以为的领域类，因此在生成前拒绝。

    :raises ValueError: 没有领域类，或两个领域类同名。
    """

    if not domains:
        raise ValueError("projection requires at least one domain class")
    seen: dict[str, type[LiveObject]] = {}
    for domain in domains:
        earlier = seen.setdefault(domain.__name__, domain)
        if earlier is not domain or domains.count(domain) > 1:
            raise ValueError(f"projection domains share the generated name {domain.__name__!r}: {earlier.__module__}.{earlier.__qualname__} and {domain.__module__}.{domain.__qualname__}")
    return domains


def handle_commands(descriptor: ObjectDescriptor, members: Collection[str], language: str) -> tuple[CommandDescriptor, ...]:
    """返回句柄要写成方法的命令；命令名与句柄自带成员相同时拒绝。

    同名时方法与辅助成员互相遮蔽：要么命令到不了，要么辅助入口失效，而具体
    句柄就是契约（见 :ref:`具体句柄就是契约`），被跳过的命令也会从契约里消失。

    :param members: 目标语言的句柄类自带的公开成员名。
    :param language: 报告里称呼目标语言的名字。
    :raises ValueError: 某条命令与句柄成员同名。
    """

    for command in descriptor.commands:
        if command.name in members:
            raise ValueError(f"{descriptor.module}.{descriptor.qualname}.{command.name} has the same name as the {language} ObjectHandle member {command.name!r}; rename the domain method")
    return descriptor.commands
