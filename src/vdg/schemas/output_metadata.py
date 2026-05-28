"""Output metadata schema (FR-006, SEC-003).

Shape (Implementation Notes §7.3)::

    {
      "vdg_version":      str,
      "generated_at":     ISO-8601 UTC timestamp,
      "seed":             int (FR-008),
      "row_count":        int,
      "column_count":     int,
      "output_format":    "csv" | "markdown",
      "synthetic":        true,                 # SEC-003 — always true
      "chunks":           [ChunkInfo, ...],     # FR-011
      "input_spec":       InputSpec snapshot,
      "duration_seconds": float,
    }

The metadata is persisted as a sidecar ``<name>.meta.json`` file for CSV
outputs or as an HTML comment header for Markdown outputs.

SEC-003 invariant: the ``synthetic`` flag is ``Literal[True]``. There is no
path to write metadata with ``synthetic=False`` — Pydantic will reject it.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from vdg.schemas.input_spec import InputSpec


def _now_utc() -> datetime:
    """Timezone-aware UTC ``datetime`` (Implementation Notes §9.1)."""
    return datetime.now(tz=timezone.utc)


class ChunkInfo(BaseModel):
    """Per-chunk summary recorded in the run metadata (FR-011, NFR-004)."""

    model_config = ConfigDict(extra="forbid")

    part: int = Field(..., ge=0)
    rows: int = Field(..., ge=0)
    path: str = Field(..., min_length=1)
    sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")


class OutputMetadata(BaseModel):
    """Per-run metadata document.

    The ``synthetic`` field is hardcoded to ``True`` and cannot be overridden
    (SEC-003 — every VDG artifact must be labelled synthetic).
    """

    model_config = ConfigDict(extra="forbid")

    vdg_version: str = Field(..., min_length=1)
    generated_at: datetime = Field(default_factory=_now_utc)
    seed: int = Field(..., ge=0)
    row_count: int = Field(..., ge=0)
    column_count: int = Field(..., ge=1)
    output_format: Literal["csv", "markdown"]
    synthetic: Literal[True] = True  # SEC-003 — cannot be False
    chunks: list[ChunkInfo] = Field(default_factory=list)
    input_spec: InputSpec
    duration_seconds: float = Field(default=0.0, ge=0.0)


__all__ = ["ChunkInfo", "OutputMetadata"]
