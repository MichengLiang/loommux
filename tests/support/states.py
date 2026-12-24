"""手写的一台 kernel 的状态：唤醒的条件与醒来那一页都是状态的纯函数，测它们不必有 kernel。"""

from collections.abc import Iterable, Mapping
from datetime import UTC, datetime
from typing import Any

T0 = datetime(2026, 11, 28, 12, 0, tzinfo=UTC)
ROWS = "row 1\n" * 3000  # 12,000 个 o200k token：3,000 行、18,000 字


def kernel_state(
    *,
    status: str = "busy",
    ticket: str = "cell-1",
    cell_status: str = "running",
    watches: dict[str, Any] | None = None,
    full_output: bool = False,
) -> dict[str, Any]:
    """主壳上有一格、登记着 ``watches`` 的状态。"""

    return {
        "status": status,
        "cell": {
            "ticket": ticket,
            "number": None,
            "source": "x",
            "status": cell_status,
            "error": None,
            "full_output": full_output,
        },
        "output": ["a\nb\n"],
        "watches": watches or {},
        "notices": [],
        "mailbox": [],
        "heard": 0,
    }


def words(*texts: str, first: int = 1, wakes: bool = True) -> list[dict[str, Any]]:
    """几句环境的话，号从 ``first`` 起（``loommux.keeper.kernel_object.state.Word``）。"""

    return [{"number": number, "text": text, "wakes": wakes} for number, text in enumerate(texts, first)]


def said(words: Iterable[Mapping[str, Any]]) -> list[str]:
    """状态里的几句话，只看写了什么。"""

    return [word["text"] for word in words]


def watch(status: str = "running", *, ticket: str | None = "cell-1", output: str = "", full_output: bool = False) -> dict[str, Any]:
    """一个监视的槽位；约定、结局归谁这些，用的人再并进去。"""

    return {"status": status, "output": [output] if output else [], "error": None, "ticket": ticket, "full_output": full_output}
