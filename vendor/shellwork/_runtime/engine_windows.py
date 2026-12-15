"""Windows host-default execution engine."""

from __future__ import annotations

import os

from shellwork.engine import ExecutionEngine


def native_engine() -> ExecutionEngine:
    """Return the current COMSPEC command interpreter as the native engine."""

    return ExecutionEngine(os.environ.get("COMSPEC", "cmd.exe"), ("/d", "/s", "/c"))


__all__ = ["native_engine"]
