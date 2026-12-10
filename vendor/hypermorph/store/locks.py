"""Coordinate managed store lifetimes without excluding ordinary SQLite readers."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from filelock import FileLock, Timeout

from .errors import StoreLockedError


@contextmanager
def store_lease(path: Path) -> Iterator[None]:
    """Hold the managed-service lease for a store until its owner exits.

    SQLite's database lock coordinates transactions. This sidecar lease instead
    prevents managed migrations or offline maintenance from changing a schema
    while a service still uses its in-memory projection.
    """

    path.parent.mkdir(parents=True, exist_ok=True)
    canonical_path = path.resolve()
    lock_path = canonical_path.with_name(f"{canonical_path.name}.hypermorph.lock")
    lock = FileLock(lock_path, timeout=0, preserve_lock_file=True)
    try:
        lock.acquire(blocking=False)
    except Timeout:
        raise StoreLockedError(path) from None

    try:
        yield
    finally:
        lock.release()
