"""What a POSIX host runs a piece of shell source with when no engine is configured."""

from __future__ import annotations


def native_command(script: str) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """Return the argv a Job reports, and what the system is given: here the same."""

    args = ("/bin/bash", "-c", script)
    return args, args


__all__ = ["native_command"]
