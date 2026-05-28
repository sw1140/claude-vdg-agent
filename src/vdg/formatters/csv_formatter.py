"""CSV formatter — RFC 4180 (FR-005, NFR-007).

Format rules (Implementation Notes §7.1):
- UTF-8, no BOM.
- Newline: ``\\n`` (LF). Windows-style ``\\r\\n`` is opt-in via the constructor.
- Quote rule: ``"…"`` when the value contains the delimiter, a quote, or a
  newline; embedded quotes are escaped as ``""`` (``csv.QUOTE_MINIMAL``).
- Header row is mandatory and is written exactly once per output file.
- Metadata is written to a SEPARATE ``<name>.meta.json`` — never inside the
  CSV. That keeps Pandas / Polars happy (NFR-007).

Public API
----------
- :meth:`append_chunk` — the low-level primitive. Caller decides per chunk
  whether to emit the header.
- :meth:`write_rows`   — convenience wrapper around the streaming pipeline
  for the common single-file case. Auto-chunks internally so the caller does
  not need to wire :func:`vdg.streaming.chunker.chunk_rows`.
- :meth:`write`        — :class:`Formatter` ABC implementation; thin wrapper
  around :meth:`write_rows`.

Compatibility regression (NFR-007): Pandas + Polars must read the output
without loss. The unit tests pin this; do not change quoting / encoding
without updating those tests.
"""

from __future__ import annotations

import csv
import io
from collections.abc import Iterable, Iterator
from pathlib import Path
from typing import Any

from vdg.errors import ErrorCode, OutputError
from vdg.formatters.base import Formatter
from vdg.streaming.chunker import chunk_rows

_DEFAULT_CHUNK_SIZE = 50_000


class CSVFormatter(Formatter):
    """Streaming CSV writer."""

    def __init__(
        self,
        *,
        line_terminator: str = "\n",
        delimiter: str = ",",
        quoting: int = csv.QUOTE_MINIMAL,
        encoding: str = "utf-8",
    ) -> None:
        self.line_terminator = line_terminator
        self.delimiter = delimiter
        self.quoting = quoting
        self.encoding = encoding

    # ------------------------------------------------------------------
    # Primitive — one chunk → one open/close
    # ------------------------------------------------------------------

    def append_chunk(
        self,
        chunk: list[dict[str, Any]] | Iterable[dict[str, Any]],
        output_path: Path,
        *,
        write_header: bool,
        fieldnames: list[str] | None = None,
    ) -> int:
        """Append ``chunk`` to ``output_path``. Returns rows written.

        ``write_header`` MUST be ``True`` exactly once per output file — on
        the first append. On every subsequent call set it to ``False`` so the
        file gets the header row exactly once.

        If ``fieldnames`` is omitted, the field order is taken from the first
        row of the chunk. Pass an explicit ``fieldnames`` when the chunk may
        be empty but a header still needs to be written.
        """
        materialized = list(chunk)

        if not materialized and fieldnames is None:
            # Nothing to write and no schema to write a header for.
            return 0

        if fieldnames is None:
            fieldnames = list(materialized[0].keys())

        mode = "w" if write_header else "a"
        try:
            with open(
                output_path,
                mode,
                newline="",  # let csv module own line termination
                encoding=self.encoding,
            ) as fp:
                writer = csv.DictWriter(
                    fp,
                    fieldnames=fieldnames,
                    delimiter=self.delimiter,
                    quoting=self.quoting,
                    lineterminator=self.line_terminator,
                    extrasaction="raise",
                )
                if write_header:
                    writer.writeheader()
                if materialized:
                    writer.writerows(materialized)
        except OSError as exc:
            raise OutputError(
                f"failed to write CSV at {output_path}: {exc}",
                code=ErrorCode.UNKNOWN,
            ) from exc

        return len(materialized)

    # ------------------------------------------------------------------
    # Primitive — chunk → bytes (in memory). Caller decides what to do with
    # them (hash, write, ship across a wire). Used by the streaming /
    # checkpoint pipeline so each chunk can be hashed once before it lands
    # on disk, without re-reading the file.
    # ------------------------------------------------------------------

    def serialize_chunk(
        self,
        chunk: list[dict[str, Any]] | Iterable[dict[str, Any]],
        *,
        write_header: bool,
        fieldnames: list[str] | None = None,
    ) -> bytes:
        """Render ``chunk`` to CSV bytes using this formatter's settings.

        Mirrors :meth:`append_chunk` line-for-line — same delimiter, quoting,
        line terminator, and encoding — so the bytes returned here are
        byte-identical to what :meth:`append_chunk` would have written.
        """
        materialized = list(chunk)
        if not materialized and fieldnames is None:
            return b""

        if fieldnames is None:
            fieldnames = list(materialized[0].keys())

        buf = io.StringIO()
        writer = csv.DictWriter(
            buf,
            fieldnames=fieldnames,
            delimiter=self.delimiter,
            quoting=self.quoting,
            lineterminator=self.line_terminator,
            extrasaction="raise",
        )
        if write_header:
            writer.writeheader()
        if materialized:
            writer.writerows(materialized)
        return buf.getvalue().encode(self.encoding)

    # ------------------------------------------------------------------
    # Convenience — full stream → single file (header handled automatically)
    # ------------------------------------------------------------------

    def write_rows(
        self,
        rows: Iterable[dict[str, Any]],
        output_path: Path,
        *,
        chunk_size: int = _DEFAULT_CHUNK_SIZE,
        fieldnames: list[str] | None = None,
    ) -> int:
        """Stream ``rows`` to one CSV file. Returns total rows written.

        Internally batches via :func:`vdg.streaming.chunker.chunk_rows` so
        memory stays bounded by ``chunk_size`` rows at any moment (NFR-003).
        """
        total = 0
        write_header = True
        for chunk in chunk_rows(rows, chunk_size=chunk_size):
            total += self.append_chunk(
                chunk,
                output_path,
                write_header=write_header,
                fieldnames=fieldnames,
            )
            write_header = False

        if write_header:
            # Empty input — produce an empty file (or header-only if fieldnames given).
            if fieldnames is not None:
                self.append_chunk([], output_path, write_header=True, fieldnames=fieldnames)
            else:
                # Create an empty file so callers can detect "produced nothing"
                # without dealing with a missing file.
                output_path.touch()
        return total

    # ------------------------------------------------------------------
    # ABC implementation
    # ------------------------------------------------------------------

    def write(
        self,
        rows: Iterator[dict[str, Any]],
        output_path: Path,
        metadata: object = None,  # noqa: ARG002  — sidecar handled by MetadataRecorder
    ) -> None:
        """:class:`Formatter` ABC entry point. Delegates to :meth:`write_rows`."""
        self.write_rows(rows, output_path)


__all__ = ["CSVFormatter"]
