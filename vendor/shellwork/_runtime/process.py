"""Platform-selected subprocess creation and control boundary."""

from __future__ import annotations

import os

if os.name == "nt":
    from shellwork._runtime.process_windows import (
        Launch,
        ProcessHandle,
        ProcessTree,
        create_process,
        own_tree,
    )
else:
    from shellwork._runtime.process_posix import (
        Launch,
        ProcessHandle,
        ProcessTree,
        create_process,
        own_tree,
    )

__all__ = ["Launch", "ProcessHandle", "ProcessTree", "create_process", "own_tree"]
