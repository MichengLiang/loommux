"""What a Windows host runs a piece of shell source with when no engine is configured."""

from __future__ import annotations

import os


def native_command(script: str) -> tuple[tuple[str, ...], str]:
    """Return the argv a Job reports, and the one line Windows is given for it.

    The two are not each other's spelling: ``subprocess`` joins an argv by the C
    runtime's rules and writes ``"`` as ``\\"``, which ``cmd.exe`` does not read.  In
    the line the source stays as it is, and ``/s`` makes ``cmd.exe`` take off just the
    outermost pair of quotes (design decision D-039).
    """

    shell = os.environ.get("COMSPEC", "cmd.exe")
    return (shell, "/d", "/s", "/c", script), f'"{shell}" /d /s /c "{script}"'


__all__ = ["native_command"]
