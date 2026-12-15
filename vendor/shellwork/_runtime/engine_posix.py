"""POSIX host-default execution engine."""

from __future__ import annotations

from shellwork.engine import ExecutionEngine


def native_engine() -> ExecutionEngine:
    """Return the POSIX default Bash engine used when no engine is configured."""

    return ExecutionEngine("/bin/bash", ("-c",))


__all__ = ["native_engine"]
