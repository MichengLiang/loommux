"""Platform-selected task supervision boundary."""

from __future__ import annotations

import os

if os.name == "nt":
    from shellwork._runtime.supervisor_windows import Supervisor
else:
    from shellwork._runtime.supervisor_posix import Supervisor

__all__ = ["Supervisor"]
