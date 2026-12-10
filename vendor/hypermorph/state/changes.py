"""两份快照之间读得懂的净差异。

看对象的人自己记着上次看到的快照，再拿它和现在的比较：只比首尾两份，中间改过几遍
不出现，改回原样的什么都不报。这和观察流的补丁不是一回事：``diff_snapshots`` 产出的
``StateUpdate`` 给 ``apply_update`` 用，一段多行文字改了两行，它整段替换；这里给人与
模型读，同一处改动写成 unified diff（见 :ref:`共享状态：基线、变化与公开事务`）。

基线归看的人，不归对象：对象不保存任何变更记录，谁想知道“自从我上次看过以后变了
什么”，就留着自己上次的快照。
"""

from __future__ import annotations

import difflib
import json
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal

from .patch import json_compatible
from .paths import StatePath, path_text
from .snapshot import Snapshot
from .values import values_equal

type ChangeKind = Literal["added", "removed", "changed"]


@dataclass(frozen=True, slots=True)
class Change:
    """一个位置上的净变化。

    mapping 按键逐层比较，所以 ``path`` 指到发生变化的那一层；列表与字符串作为一个值比较。

    :ivar path: 状态里的位置，第一段是字段名。
    :ivar kind: ``added`` 是之前没有这个位置，``removed`` 是之后没有，``changed`` 是值不同。
    :ivar before: 之前的值；``added`` 时为 ``None``。
    :ivar after: 之后的值；``removed`` 时为 ``None``。
    """

    path: StatePath
    kind: ChangeKind
    before: object = None
    after: object = None

    def __str__(self) -> str:
        return _render(path_text(self.path)[1:], self)


@dataclass(frozen=True, slots=True)
class Changes:
    """两份快照之间的全部净变化：字段的、命令可用性的，以及冷不冷的。

    作为 IPython 单元格的最后一个表达式时显示成可读的文字；没有变化时写“没有变化”，
    ``bool`` 为假。

    :ivar fields: 状态字段的变化，按字段名排序，同一字段内按键排序。
    :ivar commands: 不可用表的变化：``path`` 是命令名，值是不能执行的原因，``None`` 是可以执行。
    :ivar before_version: 之前那份快照的版本。
    :ivar after_version: 之后那份快照的版本。
    :ivar cold: 冷不冷变了时是之后的值，没变为 ``None``。
    """

    fields: tuple[Change, ...]
    commands: tuple[Change, ...]
    before_version: int
    after_version: int
    cold: bool | None = None

    def __bool__(self) -> bool:
        return bool(self.fields or self.commands) or self.cold is not None

    def __str__(self) -> str:
        if not self:
            return "没有变化"
        lines = [str(change) for change in self.fields]
        lines.extend(_command_line(change) for change in self.commands)
        if self.cold is not None:
            lines.append("对象此刻冷了" if self.cold else "对象不再冷了")
        return "\n".join(lines)

    def __repr__(self) -> str:
        return str(self)


def changes_between(before: Snapshot, after: Snapshot) -> Changes:
    """比较两份快照，返回读得懂的净差异。

    相等与推导更新、比较快照是同一个 ``values_equal``：按值逐层比较，
    线上标量的类型也算，``True`` 与 ``1``、``1`` 与 ``1.0`` 不同。

    :param before: 看的人上次看到的快照。
    :param after: 现在的快照。
    :returns: 字段、命令可用性与冷不冷的净变化。
    """

    return Changes(
        fields=tuple(_mapping_changes((), before.to_dict(), after.to_dict())),
        commands=tuple(_mapping_changes((), dict(before.unavailable), dict(after.unavailable))),
        before_version=before.version,
        after_version=after.version,
        cold=None if before.cold == after.cold else after.cold,
    )


def _mapping_changes(prefix: StatePath, before: Mapping[str, object], after: Mapping[str, object]) -> list[Change]:
    changes: list[Change] = []
    for key in sorted(set(before) | set(after)):
        path = (*prefix, key)
        if key not in after:
            changes.append(Change(path, "removed", before=before[key]))
        elif key not in before:
            changes.append(Change(path, "added", after=after[key]))
        else:
            previous, current = before[key], after[key]
            if values_equal(previous, current):
                continue
            if isinstance(previous, Mapping) and isinstance(current, Mapping):
                changes.extend(_mapping_changes(path, previous, current))
            else:
                changes.append(Change(path, "changed", before=previous, after=current))
    return changes


def _value(value: object) -> str:
    if json_compatible(value):
        return json.dumps(value, ensure_ascii=False)
    return repr(value)


def _indented(lines: list[str]) -> str:
    return "\n".join(f"    {line}" for line in lines)


def _render(where: str, change: Change) -> str:
    match change.kind:
        case "added":
            return f"{where}: 新增 {_value(change.after)}"
        case "removed":
            return f"{where}: 删去 {_value(change.before)}"
        case "changed":
            before, after = change.before, change.after
            if isinstance(before, str) and isinstance(after, str) and ("\n" in before or "\n" in after):
                text = _text_diff(before, after)
                if text is not None:
                    return f"{where}:\n{text}"
            if isinstance(before, list) and isinstance(after, list):
                return f"{where}:\n{_list_diff(before, after)}"
            return f"{where}: {_value(before)} → {_value(after)}"


def _text_diff(before: str, after: str) -> str | None:
    """多行文字的 unified diff，前后各带两行上下文；只差行尾或换行符写法时返回 None，交给整值对照。"""

    lines = list(difflib.unified_diff(before.splitlines(), after.splitlines(), lineterm="", n=2))
    # 前两行是 ---/+++ 文件头，比较的是同一个字段，不写。
    return _indented(lines[2:]) if lines else None


def _list_diff(before: list[object], after: list[object]) -> str:
    """列表只在末尾长出新项时写“追加”，否则逐项写出删去与新增，保留下来的项不写。"""

    encoded_before = [_value(item) for item in before]
    encoded_after = [_value(item) for item in after]
    if encoded_after[: len(encoded_before)] == encoded_before:
        added = encoded_after[len(encoded_before) :]
        return _indented([f"追加 {len(added)} 项", *(f"+ {item}" for item in added)])
    lines: list[str] = []
    matcher = difflib.SequenceMatcher(a=encoded_before, b=encoded_after, autojunk=False)
    for tag, low, high, start, stop in matcher.get_opcodes():
        if tag in {"replace", "delete"}:
            lines.extend(f"- {item}" for item in encoded_before[low:high])
        if tag in {"replace", "insert"}:
            lines.extend(f"+ {item}" for item in encoded_after[start:stop])
    if not lines:
        # 编码相同、值不同：本地 Python 值按自己的相等判定为不同，整值对照。
        return _indented([f"{_value(before)} → {_value(after)}"])
    return _indented(lines)


def _command_line(change: Change) -> str:
    name = path_text(change.path)[1:]
    if change.after is None:
        return f"命令 {name}：现在可以执行（之前：{change.before}）"
    return f"命令 {name}：此刻不能执行（{change.after}）"
