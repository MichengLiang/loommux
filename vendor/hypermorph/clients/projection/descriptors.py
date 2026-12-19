"""类的描述：页面测试里交给假后端（``@hypermorph/world``）开对象用的那一份（:ref:`假后端：照协议说话的世界`）。

它就是 ``GET /object/descriptor`` 交回的那一份，只是身份与一生为空：Runtime 交出的描述正是类的描述再绑上身份与一生。
所以这里不另写一种序列化，只把类的描述照线上的编码交出；假后端不认识应用，靠这一份知道字段、默认值与命令。
"""

from __future__ import annotations

import json
from collections.abc import Sequence

from hypermorph.objects.live import LiveObject
from hypermorph.objects.reflection import describe_type
from hypermorph.protocol.codec import descriptor_to_dict

from .domains import projected_domains


def descriptor_projection(*domains: type[LiveObject]) -> str:
    """一个应用的类的描述：``{类名: 线上的类描述}``。

    同样的领域类总是交回逐字节相同的文本：键排序、两格缩进、非 ASCII 原样、末尾一个换行，与一次性终端的命令树同一种写法。

    :raises ValueError: 没有领域类，或两个领域类同名（生成的名字会互相遮蔽）。
    """

    chosen: Sequence[type[LiveObject]] = projected_domains(domains)
    described = {domain.__name__: descriptor_to_dict(describe_type(domain)) for domain in chosen}
    return json.dumps(described, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
