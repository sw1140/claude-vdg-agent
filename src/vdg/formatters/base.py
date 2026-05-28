"""Formatter ABC (NFR-006).

All output backends implement the same minimal contract so the streaming
core stays format-agnostic. To add a new format, subclass ``Formatter`` and
register it in ``vdg.formatters.__init__``.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Iterator
from pathlib import Path


class Formatter(ABC):
    """Streaming output writer."""

    @abstractmethod
    def write(
        self,
        rows: Iterator[dict[str, object]],
        output_path: Path,
        metadata: object,
    ) -> None:
        """Consume the row stream and write it to disk, attaching metadata."""
