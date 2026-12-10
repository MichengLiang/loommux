"""状态路径保留 Python 字符串键，线上路径由 JSON Pointer 编码。"""

from collections.abc import Sequence

from jsonpointer import JsonPointer

type StatePath = tuple[str, ...]


def normalize_path(path: str | Sequence[str]) -> StatePath:
    """规范字段路径；字符串是点分形式，元组保留任意键的原样。"""
    parts = tuple(path.split(".")) if isinstance(path, str) else tuple(path)
    if not parts or any(not isinstance(part, str) for part in parts):
        raise ValueError("state paths must contain string segments")
    if isinstance(path, str) and not path:
        raise ValueError("state paths cannot be empty")
    return parts


def path_text(path: StatePath) -> str:
    """编码路径；空键、斜线和波浪号由标准组件处理。"""
    return JsonPointer.from_parts(path).path
