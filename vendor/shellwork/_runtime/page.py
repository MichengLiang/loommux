"""The few lines a letter or another cell gets about a task whose output it did not see (design decision D-033)."""

from __future__ import annotations

from collections.abc import Callable

# Enough to say why a command failed or where a server listens.
_TAIL_LINES = 20
# A single line can carry a whole document: minified code, a compared string.
_WIDTH = 300
_LATEST_WIDTH = 120


def tail(text: str, *, more: bool, whole: str) -> tuple[str, bool]:
    """Return the last lines of ``text`` as a terminal shows them, and whether they are all of it.

    ``more`` says output came before ``text``; ``whole`` is where to read everything.
    """

    lines = [visible(line) for line in text.rstrip("\n").split("\n")] if text.strip() else []
    kept = [f"{line[:_WIDTH]}……" if len(line) > _WIDTH else line for line in lines[-_TAIL_LINES:]]
    everything = not more and kept == lines
    if not everything:
        kept.insert(0, f"……末尾 {len(kept)} 行，全文在 {whole}")
    return "\n".join(kept), everything


def latest_line(text: str) -> str:
    """Return the last line with something on it, its end when it is long."""

    for line in reversed(text.split("\n")):
        if shown := visible(line).strip():
            return "…" + shown[-(_LATEST_WIDTH - 1) :] if len(shown) > _LATEST_WIDTH else shown
    return ""


def shown(show: Callable[[], str]) -> str:
    """Return what ``show`` gives, or one line saying it failed.

    A broken ``show`` must not hide the ending beside it, so an ordinary
    exception becomes a line; ``KeyboardInterrupt`` still belongs to the caller.
    """

    try:
        return str(show()).rstrip("\n")
    except Exception as error:
        return f"show 出错：{type(error).__name__}: {error}"


def one_line(text: str) -> str:
    """Return one line to stand inside a line of our own, cut when it carries a whole document."""

    line = text.strip()
    return f"{line[:_WIDTH]}……" if len(line) > _WIDTH else line


def visible(line: str) -> str:
    """Return what a terminal leaves standing of a line: a progress bar rewrites it after each CR."""

    return next((piece for piece in reversed(line.split("\r")) if piece.strip()), "")
