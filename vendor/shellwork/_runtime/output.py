"""Incremental subprocess output decoding and the snapshot type.

Each pipe has its own decoder, because decoding and line endings are properties
of one byte stream: a CR at the end of a stdout chunk can only be completed by
stdout's next chunk.  What the decoders publish goes to one log in the order the
Supervisor read it (design decisions D-023, D-029).

A decoder also owns line-ending normalization: CRLF becomes LF so Windows
command output reads the same as POSIX output, while a lone CR stays.  A lone
CR is how a progress bar refreshes in place; keeping it lets a terminal or the
loommux page show only the last refresh instead of one line per refresh
(design decision D-015).  The normalization state lives beside the UTF-8
decoder so both transformations remain ordered and chunk-safe.
"""

from __future__ import annotations

import codecs
from typing import Literal, Protocol, SupportsIndex

type Channel = Literal["stdout", "stderr"]
CHANNELS: tuple[Channel, Channel] = ("stdout", "stderr")


class _PrettyPrinter(Protocol):
    def text(self, value: str, /) -> None: ...


class OutputSnapshot(str):
    """Immutable output text with an optional multiline pretty display.

    The display hook is duck typed so Shellwork keeps ordinary ``str``
    behavior without importing IPython at runtime.
    """

    __slots__ = ()

    def __getitem__(self, key: SupportsIndex | slice, /) -> str:
        result = super().__getitem__(key)
        if isinstance(key, slice):
            return type(self)(result)
        return result

    def _repr_pretty_(self, printer: _PrettyPrinter, cycle: bool) -> None:
        del cycle
        printer.text(str(self))


class ChannelDecoder:
    """Turn one subprocess pipe's bytes into the text to publish."""

    __slots__ = ("_closed", "_decoder", "_pending_carriage_return")

    def __init__(self) -> None:
        self._decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        self._closed = False
        self._pending_carriage_return = False

    @property
    def closed(self) -> bool:
        return self._closed

    def append(self, data: bytes) -> str:
        """Decode one non-final byte chunk; return the text to publish."""

        if self._closed:
            raise RuntimeError("output is already finalized")
        if not isinstance(data, bytes):
            raise TypeError("output chunks must be bytes")

        text = self._decoder.decode(data, final=False)
        return self._publish_text(text, final=False)

    def finalize(self) -> str:
        """Close the decoder and return the text still held back."""

        if self._closed:
            return ""

        text = self._decoder.decode(b"", final=True)
        self._closed = True
        return self._publish_text(text, final=True)

    def _publish_text(self, text: str, *, final: bool) -> str:
        """Return text with CRLF folded to LF and every lone CR kept.

        A carriage return may be the last character of one pipe chunk and the
        first half of a later CRLF sequence.  Holding that one character until
        the next chunk tells the two apart without splitting a Windows line
        ending at an arbitrary read boundary.
        """

        if self._pending_carriage_return:
            text = "\r" + text
            self._pending_carriage_return = False

        if not final and text.endswith("\r"):
            self._pending_carriage_return = True
            text = text[:-1]

        if final and self._pending_carriage_return:
            text += "\r"
            self._pending_carriage_return = False

        return text.replace("\r\n", "\n")
