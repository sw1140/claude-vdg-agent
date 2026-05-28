"""Output formatters (FR-005, NFR-007).

Pluggable via a common ABC in ``base.py`` so new formats (Parquet, JSON Lines, ...)
can be added without modifying the streaming core (NFR-006).

Provided formatters:
- ``csv_formatter``      — RFC 4180, UTF-8 no BOM. Metadata as sidecar .meta.json.
- ``markdown_formatter`` — GFM table. Metadata as HTML comment header.
"""

from vdg.formatters.base import Formatter
from vdg.formatters.csv_formatter import CSVFormatter
from vdg.formatters.markdown_formatter import MarkdownFormatter, render_markdown_table

__all__ = ["Formatter", "CSVFormatter", "MarkdownFormatter", "render_markdown_table"]
