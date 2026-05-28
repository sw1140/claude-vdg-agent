"""Markdown table formatter — GFM (FR-005, NFR-007).

Format rules (Implementation Notes §7.2):
- GFM-compliant table with leading and trailing ``|`` on every row (the most
  portable variant — Pandoc, markdown-it, GitHub, VS Code preview, and most
  PDF-extraction tools agree on this shape).
- Header row + delimiter row are mandatory.
- Cells are escaped: ``\\`` → ``\\\\``, ``|`` → ``\\|``, ``\\n`` → ``<br>``,
  ``\\r`` → removed, ``\\t`` → single space. ``None`` becomes an empty cell,
  booleans become ``True`` / ``False``.
- Metadata is attached as an HTML comment at the top of the file (invisible
  to GFM renderers, human-readable in raw source, parser-friendly).
- The ``synthetic: true`` label (SEC-003) is encoded as the literal phrase
  ``VDG Synthetic Data`` at the head of the metadata comment.

Streaming caveat: Markdown output is single-file (no chunking) — splitting a
table breaks the header row. For huge datasets, choose CSV.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from pathlib import Path
from typing import Any

from vdg.errors import ErrorCode, OutputError
from vdg.formatters.base import Formatter
from vdg.schemas.output_metadata import OutputMetadata


# ---------------------------------------------------------------------------
# Cell / row rendering — pure helpers, no I/O
# ---------------------------------------------------------------------------


def _escape_cell(value: Any) -> str:
    """Render ``value`` as a GFM-safe table cell.

    Escape order matters: backslashes first so that the new backslashes we
    introduce when escaping ``|`` aren't themselves doubled.
    """
    if value is None:
        return ""
    if isinstance(value, bool):
        return "True" if value else "False"

    text = str(value)
    text = text.replace("\\", "\\\\")
    text = text.replace("|", "\\|")
    text = text.replace("\r", "")
    text = text.replace("\n", "<br>")
    text = text.replace("\t", " ")
    return text


def _render_row(values: Iterable[Any]) -> str:
    """Render one row of values into a GFM table line."""
    return "| " + " | ".join(_escape_cell(v) for v in values) + " |"


def _render_delimiter(column_count: int) -> str:
    """Render the GFM delimiter row (``| --- | --- | ...``)."""
    if column_count < 1:
        raise OutputError(
            "cannot render delimiter row for 0 columns",
            code=ErrorCode.UNKNOWN,
        )
    return "| " + " | ".join(["---"] * column_count) + " |"


def _render_metadata_comment(metadata: OutputMetadata) -> str:
    """HTML comment carrying the SEC-003 label and key metadata fields.

    HTML disallows ``--`` inside comments. We defensively replace ``--`` with
    ``__`` in the rendered payload so even an exotic input spec cannot break
    the comment boundary.
    """
    parts = [
        "VDG Synthetic Data",
        f"version={metadata.vdg_version}",
        f"seed={metadata.seed}",
        f"rows={metadata.row_count}",
        f"columns={metadata.column_count}",
        f"generated_at={metadata.generated_at.isoformat()}",
    ]
    payload = " | ".join(parts).replace("--", "__")
    return f"<!-- {payload} -->"


def render_markdown_table(
    rows: list[dict[str, Any]],
    *,
    fieldnames: list[str] | None = None,
    metadata: OutputMetadata | None = None,
) -> str:
    """Render rows as a complete GFM Markdown table string (no I/O).

    Used by the CLI ``preview`` command to render to stdout without touching
    disk. If ``fieldnames`` is omitted, the first row's keys are used.
    """
    if not rows and fieldnames is None:
        if metadata is not None:
            return _render_metadata_comment(metadata)
        return ""

    columns = fieldnames if fieldnames is not None else list(rows[0].keys())
    lines: list[str] = []
    if metadata is not None:
        lines.append(_render_metadata_comment(metadata))
        lines.append("")
    lines.append(_render_row(columns))
    lines.append(_render_delimiter(len(columns)))
    for row in rows:
        lines.append(_render_row(row.get(name) for name in columns))
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Streaming writer
# ---------------------------------------------------------------------------


class MarkdownFormatter(Formatter):
    """Streaming Markdown table writer (single-file output)."""

    def __init__(self, *, line_terminator: str = "\n", encoding: str = "utf-8") -> None:
        self.line_terminator = line_terminator
        self.encoding = encoding

    def write_rows(
        self,
        rows: Iterable[dict[str, Any]],
        output_path: Path,
        *,
        fieldnames: list[str] | None = None,
        metadata: OutputMetadata | None = None,
    ) -> int:
        """Stream ``rows`` to ``output_path``. Returns total rows written.

        Memory footprint: at most one row at a time plus the file buffer.
        For very large datasets prefer :class:`CSVFormatter` — Markdown tables
        cannot be split across files without breaking the header row.
        """
        iterator = iter(rows)
        first: dict[str, Any] | None = None

        # Peek the first row only if we need it to discover fieldnames.
        if fieldnames is None:
            try:
                first = next(iterator)
            except StopIteration:
                # No rows and no fieldnames — write metadata-only (if any) or empty file.
                self._write_empty(output_path, metadata)
                return 0
            fieldnames = list(first.keys())

        try:
            with open(
                output_path,
                "w",
                encoding=self.encoding,
                newline="",
            ) as fp:
                if metadata is not None:
                    fp.write(_render_metadata_comment(metadata))
                    fp.write(self.line_terminator * 2)

                fp.write(_render_row(fieldnames))
                fp.write(self.line_terminator)
                fp.write(_render_delimiter(len(fieldnames)))
                fp.write(self.line_terminator)

                total = 0
                if first is not None:
                    fp.write(_render_row(first.get(name) for name in fieldnames))
                    fp.write(self.line_terminator)
                    total += 1

                for row in iterator:
                    fp.write(_render_row(row.get(name) for name in fieldnames))
                    fp.write(self.line_terminator)
                    total += 1

                return total
        except OSError as exc:
            raise OutputError(
                f"failed to write Markdown at {output_path}: {exc}",
                code=ErrorCode.UNKNOWN,
            ) from exc

    def write(
        self,
        rows: Iterator[dict[str, Any]],
        output_path: Path,
        metadata: object = None,
    ) -> None:
        """:class:`Formatter` ABC entry point."""
        md_metadata = metadata if isinstance(metadata, OutputMetadata) else None
        self.write_rows(rows, output_path, metadata=md_metadata)

    # ------------------------------------------------------------------
    # internals
    # ------------------------------------------------------------------

    def _write_empty(self, output_path: Path, metadata: OutputMetadata | None) -> None:
        try:
            with open(output_path, "w", encoding=self.encoding, newline="") as fp:
                if metadata is not None:
                    fp.write(_render_metadata_comment(metadata))
                    fp.write(self.line_terminator)
        except OSError as exc:
            raise OutputError(
                f"failed to write Markdown at {output_path}: {exc}",
                code=ErrorCode.UNKNOWN,
            ) from exc


__all__ = ["MarkdownFormatter", "render_markdown_table"]
