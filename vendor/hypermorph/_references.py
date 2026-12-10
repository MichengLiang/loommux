"""``模块:名字`` 写法的解析：命令行用它接上写在应用模块里的一份说明（存储说明、投影说明）。

说明只写一处、写在应用模块里（:ref:`跨版本：库活过程序的版本` 的“存储说明：只写一处”）；命令行拿到的是它的地址，
按地址导入那个模块、取那个名字，再核对取到的确实是要的那种说明。
"""

from __future__ import annotations

import importlib


def resolve[T](reference: str, kind: type[T], *, what: str, example: str) -> T:
    """按 ``模块:名字`` 找到一份 ``kind`` 的说明；名字可以带点，逐级取属性。

    :param what: 说明叫什么，写进报错，例如 ``store spec``。
    :param example: 一个写对了的例子，写进报错。
    :raises ValueError: 写法不对、模块或名字取不到，或取到的不是 ``kind``。
    """

    module, separator, name = reference.partition(":")
    if not separator or not module or not name:
        raise ValueError(f"{reference!r}: write the {what} as module:name, e.g. {example}")
    try:
        found: object = importlib.import_module(module)
        for part in name.split("."):
            found = getattr(found, part)
    except (ImportError, AttributeError) as error:
        raise ValueError(f"{reference}: {error}") from error
    if not isinstance(found, kind):
        raise ValueError(f"{reference} is a {type(found).__qualname__}, not a {kind.__qualname__}")
    return found
