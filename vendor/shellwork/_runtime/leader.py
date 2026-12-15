"""The part of a ``subprocess.Popen`` that stopping a process tree needs."""

from __future__ import annotations

from typing import Protocol


class Leader(Protocol):
    """``shellwork.Popen`` hands over ``super()`` here rather than itself.

    Its own ``terminate`` and ``send_signal`` go to the tree; the tree falling
    back to them would come round again.
    """

    def poll(self) -> int | None: ...
    def send_signal(self, sig: int, /) -> None: ...
    def terminate(self) -> None: ...
