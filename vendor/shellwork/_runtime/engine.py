"""Runtime selection of the host-platform default execution engine."""

from __future__ import annotations

import os

from shellwork.engine import ExecutionEngine

if os.name == "nt":
    from shellwork._runtime.engine_windows import native_engine
else:
    from shellwork._runtime.engine_posix import native_engine

__all__ = ["ExecutionEngine", "native_engine"]
