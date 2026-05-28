"""Input spec model — the 6 required user inputs (FR-001).

Fields map directly to the data requirements DR-001 ~ DR-006:

    purpose, usage          (DR-001, DR-002 — free-form natural language)
    column_count            (DR-003 — int >= 1)
    column_definitions      (DR-004 — list[ColumnSpec])
    data_context            (DR-005 — free-form natural language)
    row_count               (DR-006 — int >= 1)

Optional fields:

    seed                    (DR-007 — auto-generated if absent)
    output_format           (DR-009 — 'csv' | 'markdown', default 'csv')
    chunk_size              (DR-010 — Phase 2)
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from vdg.schemas.column_spec import ColumnSpec

# Sanity ceiling. Streaming is theoretically unlimited (FR-004) but a single
# job above 10B rows is almost certainly a user error and worth rejecting
# at the input boundary.
_MAX_ROW_COUNT = 10_000_000_000
_MAX_SEED = 2**64 - 1


class InputSpec(BaseModel):
    """User-supplied generation specification.

    Cross-field invariants (model_validator):
    - ``column_count`` must equal ``len(column_definitions)``
    - column names must be unique
    """

    model_config = ConfigDict(
        extra="forbid",
        str_strip_whitespace=True,
        use_enum_values=False,
    )

    purpose: str = Field(..., min_length=1, max_length=1000)
    usage: str = Field(..., min_length=1, max_length=1000)
    column_count: int = Field(..., ge=1)
    column_definitions: list[ColumnSpec] = Field(..., min_length=1)
    data_context: str = Field(..., min_length=1, max_length=5000)
    row_count: int = Field(..., ge=1, le=_MAX_ROW_COUNT)

    # Optional fields.
    seed: int | None = Field(default=None, ge=0, le=_MAX_SEED)
    output_format: Literal["csv", "markdown"] = "csv"
    chunk_size: int | None = Field(default=None, ge=1)

    @model_validator(mode="after")
    def _validate_columns(self) -> InputSpec:
        # 1) Count consistency.
        defined = len(self.column_definitions)
        if defined != self.column_count:
            raise ValueError(
                f"column_count ({self.column_count}) does not match "
                f"len(column_definitions) ({defined})"
            )

        # 2) Uniqueness of column names.
        seen: set[str] = set()
        duplicates: list[str] = []
        for col in self.column_definitions:
            if col.name in seen:
                duplicates.append(col.name)
            seen.add(col.name)
        if duplicates:
            unique_dups = sorted(set(duplicates))
            raise ValueError(
                f"duplicate column name(s): {', '.join(unique_dups)}"
            )

        return self


__all__ = ["InputSpec"]
