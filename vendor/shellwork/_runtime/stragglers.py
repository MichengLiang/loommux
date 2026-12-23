"""Whoever is left of a task's group after the task itself is done (design decision D-040).

A cancel or a ``timeout`` promises that the whole group ends by a deadline, while the
task is done as soon as its leader is gone and its pipes are closed.  In between, the
Supervisor keeps the task here and the deadline with it.  A task that ended by itself
never comes here: what it left running is its own.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator

from shellwork._runtime.task import TaskRecord


class Stragglers:
    """The done tasks whose group still has a deadline to meet; used by the Supervisor thread alone."""

    __slots__ = ("_let_go", "_records")

    def __init__(self, let_go: Callable[[TaskRecord], None]) -> None:
        self._let_go = let_go
        self._records: set[TaskRecord] = set()

    def __iter__(self) -> Iterator[TaskRecord]:
        return iter(tuple(self._records))

    def take(self, record: TaskRecord) -> None:
        """Take a task that has just become done; let it go at once when nobody is owed anything."""

        if record.rest_is_owed():
            self._records.add(record)
        else:
            self._let_go(record)

    def advance(self, now: float) -> None:
        """End the groups whose deadline has come, and let go of every group that is gone."""

        for record in self:
            record.kill_if_due(now)
            if not record.rest_is_owed():
                self._records.discard(record)
                self._let_go(record)

    def clear(self) -> None:
        """Let everybody go: the Supervisor is leaving, and the Session has already ended them."""

        for record in self:
            self._let_go(record)
        self._records.clear()


__all__ = ["Stragglers"]
