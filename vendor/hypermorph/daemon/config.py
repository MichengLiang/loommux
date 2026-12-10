"""完整启动意图与它的 JSON 交接；不读取文件、环境或当前目录。

配置在客户端、进程管道和活名片之间重复使用。容器若留在调用者手里，名片比较的意图便可能在拉起后被改写；
所以内部只持有序列化快照，取得关键字与线上对象时都交出新容器。宿主绑定的也是独立副本。
"""

from __future__ import annotations

import ipaddress
import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path
from typing import cast

from pydantic import ConfigDict, JsonValue, TypeAdapter, ValidationError

# 线上对象的四个字段，也是比较两份配置时逐项看的顺序。
_FIELDS = ("directory", "host", "port", "application_kwargs")


@cache
def _arguments_adapter() -> TypeAdapter[dict[str, JsonValue]]:
    # 第一次构造配置时才建：只导入、不拉起守护进程的使用者不付它（docs/explanation/infrastructure.rst 的“导入：包根是目录”）。
    return TypeAdapter(dict[str, JsonValue], config=ConfigDict(strict=True, allow_inf_nan=False))


def _arguments(arguments: Mapping[str, JsonValue] | None) -> dict[str, JsonValue]:
    if arguments is not None and not isinstance(arguments, Mapping):
        raise TypeError("application_kwargs must be a mapping of string keys to JSON values")
    try:
        return _arguments_adapter().validate_python({} if arguments is None else dict(arguments))
    except ValidationError as error:
        # 只在配置写错时才用得着对象层的翻译；只找守护进程、不出错的使用者不为它导入对象层。
        from hypermorph.objects.public_values import explained

        if any(detail["type"] == "finite_number" for detail in error.errors()):
            raise ValueError(f"application_kwargs must contain finite numbers: {explained(error)}") from error
        raise TypeError(f"application_kwargs must contain only JSON values: {explained(error)}") from error


def _comparison(value: JsonValue) -> object:
    # JSON 数字按值比较，但 Python 的 True == 1 不能把两个不同的配置意图合在一起。
    if isinstance(value, dict):
        return {key: _comparison(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_comparison(item) for item in value]
    return ("bool", value) if isinstance(value, bool) else value


@dataclass(frozen=True, init=False, eq=False)
class DaemonConfig:
    """不可变启动值；路径与地址规范化，应用关键字只接受有限的 JSON 数据。

    :param directory: claim、card.json 与 log 的绝对目录，不在这里创建。
    :param host: 数字 IPv4/IPv6 地址；通配绑定不作为客户端目标。
    :param port: 0 至 65535，0 请求系统分配，实际结果只写名片。
    :param application_kwargs: 原函数的装配关键字；构造时复制，读取时再次复制。
    """

    directory: Path
    host: str
    port: int
    _kwargs_json: str = field(repr=False)

    def __init__(
        self,
        *,
        directory: Path,
        host: str = "127.0.0.1",
        port: int = 0,
        application_kwargs: Mapping[str, JsonValue] | None = None,
    ) -> None:
        if not isinstance(directory, Path):
            raise TypeError("directory must be a Path")
        if not directory.is_absolute():
            raise ValueError("directory must be absolute")
        if not isinstance(host, str):
            raise TypeError("host must be a numeric IP address string")
        address = ipaddress.ip_address(host)
        if isinstance(address, ipaddress.IPv6Address) and address.scope_id is not None:
            raise ValueError("host must be an unscoped numeric IP address")
        if type(port) is not int:
            raise TypeError("port must be an integer, not a boolean")
        if not 0 <= port <= 65535:
            raise ValueError("port must be between 0 and 65535")
        keywords = _arguments(application_kwargs)
        object.__setattr__(self, "directory", directory.resolve(strict=False))
        object.__setattr__(self, "host", str(address))
        object.__setattr__(self, "port", port)
        object.__setattr__(self, "_kwargs_json", json.dumps(keywords, ensure_ascii=False, allow_nan=False))

    @property
    def application_kwargs(self) -> dict[str, JsonValue]:
        """应用关键字的独立副本；改变副本不影响配置、在途载荷或名片。"""

        return cast(dict[str, JsonValue], json.loads(self._kwargs_json))

    def to_dict(self) -> dict[str, JsonValue]:
        """用于配置管道与名片的完整四字段对象，每次交出新容器。"""

        return {"directory": str(self.directory), "host": self.host, "port": self.port, "application_kwargs": self.application_kwargs}

    @classmethod
    def from_dict(cls, fields: object) -> DaemonConfig:
        """从外部 JSON 对象恢复；缺失、未知或类型错误字段都拒绝。"""

        if not isinstance(fields, dict) or fields.keys() != set(_FIELDS):
            raise ValueError(f"daemon configuration must contain exactly {sorted(_FIELDS)}")
        if not isinstance(fields["directory"], str):
            raise TypeError("directory must be an absolute path string")
        if not isinstance(fields["application_kwargs"], dict):
            raise TypeError("application_kwargs must be a JSON object")
        return cls(directory=Path(fields["directory"]), host=fields["host"], port=fields["port"], application_kwargs=fields["application_kwargs"])

    def differences(self, running: DaemonConfig) -> list[str]:
        """与另一份配置差在哪：每个不同的字段一句 ``字段: requested …, running …``，按字段的顺序；相同时为空。

        :param running: 拿来比的那一份，例如活名片上写着的。
        """

        requested, actual = self.to_dict(), running.to_dict()
        return [f"{key}: requested {requested[key]!r}, running {actual[key]!r}" for key in _FIELDS if _comparison(requested[key]) != _comparison(actual[key])]

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, DaemonConfig):
            return NotImplemented
        return not self.differences(other)


__all__ = ["DaemonConfig"]
