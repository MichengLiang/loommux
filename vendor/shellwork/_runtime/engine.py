"""Runtime selection of what runs shell source when no engine is configured."""

from __future__ import annotations

import os

if os.name == "nt":
    from shellwork._runtime.engine_windows import native_command
else:
    from shellwork._runtime.engine_posix import native_command

__all__ = ["native_command"]
