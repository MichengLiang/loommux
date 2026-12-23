"""``subprocess.Popen`` for callers who hold the pipes themselves."""

from __future__ import annotations

import inspect
import os
import shlex
import signal
import subprocess
import time
from threading import Timer
from typing import TYPE_CHECKING, Any

from shellwork._runtime.process import ProcessTree, own_tree
from shellwork._runtime.session import get_default_session
from shellwork._runtime.task import _validate_timeout, not_ours_to_end
from shellwork.job import _duration


class Popen[AnyStr: (str, bytes)](subprocess.Popen[AnyStr]):
    """A real ``subprocess.Popen`` that Shellwork numbers, stops as a whole and clears at exit.

    Use it when one ``run()`` cannot express the work: talking back and forth with
    a language server, reading raw bytes, choosing where each stream goes.  Every
    parameter, method and exception is that of ``subprocess.Popen``; the pipes are
    the caller's, so Shellwork neither reads nor decodes them and ``stdout`` here
    is a pipe, not the text a Job has.

    What is added belongs to the process:

    * it leads its own process group, and ``terminate()``, ``kill()`` and
      ``send_signal()`` reach the whole group, including descendants that
      outlived it (on Windows ``terminate()`` and ``kill()`` end the whole tree,
      while ``send_signal()`` is the standard library's);
    * ``cancel(grace)`` asks it to end and kills what is left ``grace`` seconds later;
    * it is listed in ``jobs`` under a job number, and whatever is left of the
      group is stopped when this interpreter exits.

    Nobody reminds you of it: like ``run(..., done_within=0)``, the code that started it
    looks after it.
    """

    # An agent reads the signature to learn the parameters; they are Popen's own.
    __signature__ = inspect.signature(subprocess.Popen)

    number: int
    """The job number, the ``3`` in ``jobs["%3"]``."""
    _seen_ended: float | None = None

    # Type checkers keep Popen's overloads, which pick str or bytes from the options.
    if not TYPE_CHECKING:

        def __init__(self, args: Any, *positional: Any, **options: Any) -> None:  # noqa: ANN401
            own_tree(options)
            self._started = time.monotonic()
            with get_default_session().admission() as admit:
                super().__init__(args, *positional, **options)
                self._tree = ProcessTree(super(), self.pid)
                admit(self)

    else:
        _started: float
        _tree: ProcessTree[Any]

    @property
    def done(self) -> bool:
        """Return whether the leader has exited; the pipes are the caller's to finish."""

        return self.poll() is not None

    @property
    def _ended_at(self) -> float | None:
        # Nobody watches a Popen, so the moment it ended is the first look that finds it so.
        if self._seen_ended is None and self.done:
            self._seen_ended = time.monotonic()
        return self._seen_ended

    def cancel(self, grace: float = 3.0) -> None:
        """Ask the whole group to end, and kill what is left ``grace`` seconds later.

        Returns at once, like :meth:`shellwork.Job.cancel`.
        """

        # Checked before anything is sent: in the timer's thread nobody would hear of it.
        seconds = _validate_timeout(grace, name="grace")
        self._tree.request_termination()
        timer = Timer(seconds, self._end_the_rest)
        timer.daemon = True
        timer.start()

    def _end_the_rest(self) -> None:
        with not_ours_to_end():
            self._tree.force_termination()

    if os.name == "nt":

        def terminate(self) -> None:
            """End the whole process tree; Windows has no gentler standard meaning."""

            self._tree.force_termination()

        def kill(self) -> None:
            """End the whole process tree, the same as :meth:`terminate` on Windows."""

            self._tree.force_termination()

        def send_signal(self, sig: int) -> None:
            """Send ``sig`` as the standard library does, to the leader; SIGTERM ends the whole tree."""

            if sig == signal.SIGTERM:
                self._tree.force_termination()
            else:
                self._tree.signal(sig)

    else:

        def send_signal(self, sig: int) -> None:
            """Send ``sig`` to the whole process group; nothing left to receive it is no error."""

            self._tree.signal(sig)

    @property
    def _command(self) -> str:
        args = self.args
        if isinstance(args, (str, bytes, os.PathLike)):
            return os.fsdecode(args)
        return shlex.join(os.fsdecode(argument) for argument in args)

    def __repr__(self) -> str:
        code = self.poll()
        state = (
            f"running {_duration(time.monotonic() - self._started)}"
            if code is None
            else f"done returncode={code}"
        )
        command = self._command
        if len(command) > 80:
            command = f"{command[:77]}..."
        return f"<Popen %{self.number} {state} · command={command!r}>"
