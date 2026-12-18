"""Where a Job that outlives its foreground wait goes next (design decisions D-021, D-022).

Shellwork only knows that such a Job now needs someone to look after it.  In an
IPython kernel served by loommux, the extension ``shellwork.ipython``
installs a hand-off that registers the Job as a watch, and loommux's andon
reminds the reader until it is handled.  The core imports neither IPython nor
loommux; it presses only the two buttons a watch offers.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from shellwork.job import Job


class Watch(Protocol):
    """The part of a loommux watch the core uses."""

    @property
    def status(self) -> str: ...

    def background(self, done_within: float) -> object: ...

    def cancel(self) -> object: ...


# (job, remind, service): remind is the appointment in seconds, None for a service.
type HandOff = Callable[[Job, float | None, bool], Watch | None]

# One per interpreter, like the default Session: Jobs belong to the interpreter,
# and so does the IPython shell that reminds about them.
_installed: HandOff | None = None


def install(hand_off: HandOff) -> None:
    global _installed
    _installed = hand_off


def uninstall(hand_off: HandOff) -> None:
    global _installed
    if _installed is hand_off:
        _installed = None


def start_over() -> None:
    """In a forked child: the event loop the watches ran on stayed with the parent."""

    global _installed
    _installed = None


def hand_off(job: Job, *, remind: float | None, service: bool) -> Watch | None:
    """Give ``job`` to whoever looks after it; ``None`` when nobody is there."""

    return None if _installed is None else _installed(job, remind, service)
