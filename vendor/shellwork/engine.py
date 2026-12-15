"""Public descriptions of script execution programs.

An ``ExecutionEngine`` only describes how shell source becomes argv.  It does
not own a process, choose a POSIX or Windows control backend, or search for
replacement executables.  Those responsibilities stay below the public
execution API.
"""

from __future__ import annotations

import os
from collections.abc import Sequence
from dataclasses import dataclass


def _normalize_argument(value: str | os.PathLike[str], *, name: str) -> str:
    if not isinstance(value, (str, os.PathLike)):
        raise TypeError(f"{name} must be str or os.PathLike[str]")
    text = os.fspath(value)
    if not isinstance(text, str):
        raise TypeError(f"{name} must resolve to text, not bytes")
    return text


def _normalize_arguments(
    values: Sequence[str | os.PathLike[str]] | str | os.PathLike[str],
    *,
    name: str,
) -> tuple[str, ...]:
    if isinstance(values, (str, os.PathLike)):
        values = (values,)
    elif isinstance(values, bytes) or not isinstance(values, Sequence):
        raise TypeError(f"{name} must be a sequence of str or os.PathLike[str]")
    return tuple(_normalize_argument(value, name=f"{name} item") for value in values)


@dataclass(frozen=True, slots=True, init=False)
class ExecutionEngine:
    """Describe an executable and literal argv placement for one script.

    ``executable`` may be a PATH-resolved command name or an absolute/relative
    path.  ``command_prefix`` and ``command_suffix`` are literal argv elements
    placed around the script.  Shellwork does not inspect the executable name,
    infer its language, search for alternatives, or silently fall back when
    process creation cannot locate it.
    """

    executable: str
    command_prefix: tuple[str, ...]
    command_suffix: tuple[str, ...]

    def __init__(
        self,
        executable: str | os.PathLike[str],
        command_prefix: Sequence[str | os.PathLike[str]] | str | os.PathLike[str] = (),
        command_suffix: Sequence[str | os.PathLike[str]] | str | os.PathLike[str] = (),
    ) -> None:
        """Create an execution description from literal argv parts."""

        object.__setattr__(self, "executable", _normalize_argument(executable, name="executable"))
        object.__setattr__(
            self,
            "command_prefix",
            _normalize_arguments(command_prefix, name="command_prefix"),
        )
        object.__setattr__(
            self,
            "command_suffix",
            _normalize_arguments(command_suffix, name="command_suffix"),
        )

    def argv(self, script: str) -> tuple[str, ...]:
        """Return the complete argv tuple for one script without starting it."""

        if not isinstance(script, str):
            raise TypeError("script must be str")
        return (self.executable, *self.command_prefix, script, *self.command_suffix)

    def __repr__(self) -> str:
        return (
            f"{type(self).__name__}("
            f"executable={self.executable!r}, "
            f"command_prefix={self.command_prefix!r}, "
            f"command_suffix={self.command_suffix!r})"
        )


__all__ = ["ExecutionEngine"]
