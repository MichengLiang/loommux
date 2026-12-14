"""手写的一台 kernel 的状态：唤醒的条件与醒来那一页都是状态的纯函数，测它们不必有 kernel。"""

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
    }


def watch(status: str = "running", *, ticket: str | None = "cell-1", output: str = "", full_output: bool = False) -> dict[str, Any]:
    """一个监视的槽位；约定、结局归谁这些，用的人再并进去。"""

    return {"status": status, "output": [output] if output else [], "error": None, "ticket": ticket, "full_output": full_output}
