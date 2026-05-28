"""Chunk-level slicer (FR-011, NFR-003).

Wraps a row generator and yields fixed-size row batches. Each batch becomes
one output write — the formatter decides whether they land in the same file
(append) or in numbered part files.

Memory contract
---------------
At any moment only **one chunk** is held in memory. The previous chunk's
list is unreferenced by this function once it is yielded; the consumer
controls how long it lives. With ``chunk_size=1_000_000`` and ~10 columns,
peak memory is on the order of 100 MB — well below the 1 GB NFR-003 budget.

Markdown caveat (Implementation Notes §4.3)
-------------------------------------------
Markdown table outputs are written as a single file (no chunking) — splitting
a table breaks the header row. Chunking is therefore CSV-only.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from typing import Any

from vdg.errors import ErrorCode, GenerationError

_DEFAULT_CHUNK_SIZE = 1_000_000


def chunk_rows(
    rows: Iterable[dict[str, Any]],
    chunk_size: int = _DEFAULT_CHUNK_SIZE,
) -> Iterator[list[dict[str, Any]]]:
    """Yield successive chunks of ``chunk_size`` rows.

    The final chunk may be shorter than ``chunk_size`` if the upstream
    iterator is exhausted mid-chunk. If the iterator is empty no chunks are
    yielded at all.

    Raises :class:`vdg.errors.GenerationError` if ``chunk_size`` is not a
    positive integer — this is a programmer error, not a user error, so it
    surfaces synchronously rather than waiting for the first ``next()`` call.
    """
    if not isinstance(chunk_size, int) or isinstance(chunk_size, bool):
        raise GenerationError(
            f"chunk_size must be an int, got {type(chunk_size).__name__}",
            code=ErrorCode.INVALID_TYPE,
        )
    if chunk_size < 1:
        raise GenerationError(
            f"chunk_size must be >= 1, got {chunk_size}",
            code=ErrorCode.VALUE_OUT_OF_RANGE,
        )

    buffer: list[dict[str, Any]] = []
    for row in rows:
        buffer.append(row)
        if len(buffer) >= chunk_size:
            yield buffer
            # Rebind to a fresh list — do not call ``.clear()``, which would
            # mutate the list the consumer is still iterating over.
            buffer = []
    if buffer:
        yield buffer


__all__ = ["chunk_rows"]
