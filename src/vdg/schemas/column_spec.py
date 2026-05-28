"""Column spec model — describes one column in the output dataset (FR-002).

Supported types (Implementation Notes §8.2 / VDG-E003):
    integer | float | string | datetime | date | boolean | categorical

Each column carries:
- name           — column header in output (must be a valid identifier)
- dtype          — one of the supported types above
- numeric/date bounds (min_value, max_value)
- string bounds   (min_length, max_length, pattern)
- categorical    (categories, distribution)
- examples       — sample values to anchor LLM-assisted generation
- nullable / nullable_ratio  — fraction of NULL values
"""

from __future__ import annotations

import re
from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class ColumnDataType(str, Enum):
    """Supported column data types (see VDG-E003).

    The string value (e.g. ``"integer"``) is what users write in YAML/JSON specs.
    """

    INTEGER = "integer"
    FLOAT = "float"
    STRING = "string"
    DATETIME = "datetime"
    DATE = "date"
    BOOLEAN = "boolean"
    CATEGORICAL = "categorical"


_COLUMN_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_DISTRIBUTION_TOLERANCE = 1e-3  # accept sums within ±0.001 of 1.0


class ColumnSpec(BaseModel):
    """One column's definition.

    Validation invariants (model_validator):
    - ``min_value <= max_value`` when both are set
    - ``min_length <= max_length`` when both are set
    - categorical columns must declare at least one of ``categories`` or ``distribution``
    - ``distribution`` weights must sum to 1.0 (±0.001) and be non-negative
    - ``distribution`` keys must equal ``categories`` if both are provided
    - ``pattern`` is only valid for string columns
    """

    model_config = ConfigDict(
        extra="forbid",
        str_strip_whitespace=True,
        use_enum_values=False,
    )

    name: str = Field(..., min_length=1, max_length=128)
    dtype: ColumnDataType

    # Numeric / datetime bounds. ``None`` means unbounded.
    min_value: float | int | None = None
    max_value: float | int | None = None

    # String bounds.
    min_length: int | None = Field(default=None, ge=0)
    max_length: int | None = Field(default=None, ge=1)
    pattern: str | None = None

    # Categorical configuration.
    categories: list[str] | None = Field(default=None, min_length=1)
    distribution: dict[str, float] | None = None

    # Cross-column / time-series constraints (validated by SemanticValidator — FR-010).
    references: str | None = Field(default=None, min_length=1, max_length=128)
    monotonic: Literal["increasing", "decreasing"] | None = None

    # Optional extras.
    examples: list[Any] | None = None
    nullable: bool = True
    nullable_ratio: float = Field(default=0.0, ge=0.0, le=1.0)

    @field_validator("name")
    @classmethod
    def _validate_name(cls, value: str) -> str:
        if not _COLUMN_NAME_RE.match(value):
            raise ValueError(
                "invalid column name: must match [A-Za-z_][A-Za-z0-9_]* "
                f"(got {value!r})"
            )
        return value

    @field_validator("pattern")
    @classmethod
    def _validate_pattern(cls, value: str | None) -> str | None:
        if value is None:
            return None
        try:
            re.compile(value)
        except re.error as exc:
            raise ValueError(f"invalid regex pattern: {exc}") from exc
        return value

    @model_validator(mode="after")
    def _validate_consistency(self) -> ColumnSpec:
        # 1) Numeric / length bounds.
        if (
            self.min_value is not None
            and self.max_value is not None
            and self.min_value > self.max_value
        ):
            raise ValueError(
                f"min_value ({self.min_value}) cannot exceed max_value ({self.max_value})"
            )
        if (
            self.min_length is not None
            and self.max_length is not None
            and self.min_length > self.max_length
        ):
            raise ValueError(
                f"min_length ({self.min_length}) cannot exceed max_length ({self.max_length})"
            )

        # 2) Categorical-specific checks.
        if self.dtype == ColumnDataType.CATEGORICAL:
            if not self.categories and not self.distribution:
                raise ValueError(
                    "categorical column requires at least one of "
                    "'categories' or 'distribution'"
                )
            if self.distribution is not None:
                if any(weight < 0 for weight in self.distribution.values()):
                    raise ValueError("distribution weights must be non-negative")
                total = sum(self.distribution.values())
                if abs(total - 1.0) > _DISTRIBUTION_TOLERANCE:
                    raise ValueError(
                        f"distribution must sum to 1.0 within ±{_DISTRIBUTION_TOLERANCE} "
                        f"(got {total:.6f})"
                    )
                if self.categories is not None and set(self.distribution) != set(self.categories):
                    raise ValueError(
                        "distribution keys must match categories exactly"
                    )

        # 3) Pattern is string-only.
        if self.pattern is not None and self.dtype != ColumnDataType.STRING:
            raise ValueError("pattern is only valid for string columns")

        # 4) String-only length bounds.
        string_only_fields = self.dtype != ColumnDataType.STRING
        if string_only_fields and (self.min_length is not None or self.max_length is not None):
            raise ValueError("min_length / max_length are only valid for string columns")

        return self


__all__ = ["ColumnDataType", "ColumnSpec"]
