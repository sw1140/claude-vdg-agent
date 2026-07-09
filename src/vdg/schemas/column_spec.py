"""Column spec model — describes one column in the output dataset (FR-002).

Supported types (Implementation Notes §8.2 / VDG-E003):
    integer | float | string | datetime | date | boolean | categorical | faker | month_key

Each column carries:
- name              — column header in output (must be a valid identifier)
- dtype             — one of the supported types above
- description       — optional data-dictionary annotation for AI agents / documentation
- numeric/date bounds (min_value, max_value)
- string bounds     (min_length, max_length, pattern)
- categorical       (categories, distribution)
- faker_provider    — Faker method name (only for dtype=faker)
- start_month / end_month — YYYYMM range (only for dtype=month_key)
- examples          — sample values to anchor LLM-assisted generation
- nullable / nullable_ratio  — fraction of NULL values
- generation_mode   — "rule" (default) | "llm" | "hybrid" (FR-003 Phase 3)
- llm_hint          — natural-language hint for LLM generation (requires mode != "rule")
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
    FAKER = "faker"
    MONTH_KEY = "month_key"
    CONDITIONAL_NUMERIC = "conditional_numeric"


def _is_valid_yyyymm(value: int) -> bool:
    """Return True iff ``value`` is a valid YYYYMM integer (year 1000-9999, month 01-12)."""
    year, month = divmod(value, 100)
    return 1000 <= year <= 9999 and 1 <= month <= 12


# Faker provider methods common across all supported locales (FR-012).
# Exported so the UI can build its label-to-provider map without hardcoding.
SUPPORTED_FAKER_PROVIDERS: frozenset[str] = frozenset({
    "company",
    "name",
    "last_name",
    "first_name",
    "address",
    "phone_number",
    "email",
    "job",
    "city",
})

# Locales supported for Faker-based generation (FR-012).
# Each value is a valid Faker locale string. Default is "ko_KR".
SUPPORTED_LOCALES: frozenset[str] = frozenset({
    "ko_KR",   # Korean (default)
    "en_US",   # American English
    "en_GB",   # British English
    "ja_JP",   # Japanese
    "zh_CN",   # Simplified Chinese
    "zh_TW",   # Traditional Chinese
    "fr_FR",   # French
    "de_DE",   # German
    "es_ES",   # Spanish
    "pt_BR",   # Brazilian Portuguese
})

_COLUMN_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_DISTRIBUTION_TOLERANCE = 1e-3  # accept sums within ±0.001 of 1.0

# dtypes for which generation_mode="llm"/"hybrid" is semantically invalid (VDG-E208).
# LLM text generation cannot produce structured numeric/boolean/date values from a hint.
LLM_INCOMPATIBLE_DTYPES: frozenset[str] = frozenset({
    "integer", "float", "boolean", "date", "datetime",
})


class MixtureComponent(BaseModel):
    """One component inside a mixture distribution (integer/float columns only).

    ``weight`` is relative — the generator normalises all weights within a
    column so they sum to 1.0. This lets users enter intuitive values like
    ``weight: 70`` / ``weight: 30`` instead of requiring fractions.
    """

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    dist_type: Literal["uniform", "normal", "quantile"]
    weight: float = Field(..., gt=0)

    # Shared optional clipping bounds (uniform uses these as the range).
    min_value: float | None = None
    max_value: float | None = None

    # Normal-specific params.
    mean: float | None = None
    std_dev: float | None = Field(default=None, gt=0)

    # Quantile-specific params (at least 2 values required).
    quantiles: list[float] | None = Field(default=None, min_length=2)

    @model_validator(mode="after")
    def _validate_component(self) -> MixtureComponent:
        if self.dist_type == "normal":
            if self.mean is None or self.std_dev is None:
                raise ValueError("normal mixture component requires both mean and std_dev")
        elif self.dist_type == "quantile":
            if not self.quantiles or len(self.quantiles) < 2:
                raise ValueError("quantile mixture component requires at least 2 values in quantiles")
        elif self.dist_type == "uniform":
            if (
                self.min_value is not None
                and self.max_value is not None
                and self.min_value > self.max_value
            ):
                raise ValueError("uniform component: min_value cannot exceed max_value")
        return self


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

    # Free-text annotation for data dictionaries and AI agent comprehension.
    # Included verbatim in YAML/JSON specs; not used during data generation.
    description: str | None = Field(default=None, max_length=2000)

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

    # Statistical distribution parameters (integer/float only).
    # Priority when generating: quantiles > normal(mean, std_dev) > uniform(min, max).
    mean: float | None = None
    std_dev: float | None = Field(default=None, gt=0)
    median: float | None = None
    quantiles: list[float] | None = Field(default=None, min_length=2)

    # Exact per-category row counts (categorical only).
    # Keys are category labels; values are the exact number of rows for that label.
    # sum(counts.values()) must equal spec.row_count — enforced by SemanticValidator.
    counts: dict[str, int] | None = None

    # Mixture distribution (integer/float only).
    # Takes priority over single-distribution fields (mean/std_dev/quantiles).
    # Weights are relative; the generator normalises them to sum to 1.0.
    mixture: list[MixtureComponent] | None = Field(default=None, min_length=2)

    # Faker provider name (faker dtype only).
    # Must be one of the values in SUPPORTED_FAKER_PROVIDERS.
    # Example: faker_provider="company" generates Korean company names via Faker('ko_KR').
    faker_provider: str | None = None

    # Month key range (month_key dtype only).
    # Both values must be valid YYYYMM integers; start_month <= end_month.
    # A random valid month within the range is generated for each row.
    start_month: int | None = None
    end_month: int | None = None

    # Conditional numeric (conditional_numeric dtype only).
    # Generates a float value whose [min, max] range depends on the value of
    # another column (depends_on) in the same row.
    # depends_on must reference a categorical column defined before this one.
    # conditions maps each category label to {"min": x, "max": y}.
    depends_on: str | None = None
    conditions: dict[str, dict[str, float]] | None = None

    # Cross-column / time-series constraints (validated by SemanticValidator — FR-010).
    references: str | None = Field(default=None, min_length=1, max_length=128)
    monotonic: Literal["increasing", "decreasing"] | None = None

    # Generation mode (FR-003 Phase 3).
    # "rule"   — deterministic rule-based generation (default; backwards-compatible)
    # "llm"    — LLM generates the value guided by llm_hint (Phase 3 stub)
    # "hybrid" — rule-based skeleton + LLM post-processing (Phase 3 stub)
    # SemanticValidator (VDG-E208) rejects llm/hybrid on non-text dtypes.
    generation_mode: Literal["rule", "llm", "hybrid"] = "rule"

    # Natural-language generation hint for LLM-assisted columns (FR-003 Phase 3).
    # Scanned by PIIFilter (SEC-002) — same level as purpose/usage/data_context.
    # Requires generation_mode != "rule"; ignored by rule-based generator.
    llm_hint: str | None = Field(default=None, min_length=1, max_length=500)

    # Locale for Faker-based generation (FR-012).
    # Controls which language/region variant Faker uses for dtype=faker columns.
    # Allows per-column locale override for mixed-locale specs
    # (e.g. name=ja_JP + address=ko_KR in the same spec).
    # Must be one of SUPPORTED_LOCALES. Default: "ko_KR".
    locale: str = Field(default="ko_KR")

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

    @field_validator("locale")
    @classmethod
    def _validate_locale(cls, value: str) -> str:
        if value not in SUPPORTED_LOCALES:
            raise ValueError(
                f"unsupported locale '{value}'. "
                f"Supported: {sorted(SUPPORTED_LOCALES)}"
            )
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
            has_source = bool(self.categories) or self.distribution is not None or self.counts is not None
            if not has_source:
                raise ValueError(
                    "categorical column requires at least one of "
                    "'categories', 'distribution', or 'counts'"
                )
            if self.counts is not None and self.distribution is not None:
                raise ValueError("cannot specify both 'counts' and 'distribution'")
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
            if self.counts is not None:
                if any(v <= 0 for v in self.counts.values()):
                    raise ValueError("counts values must be positive integers (> 0)")

        # 3) Pattern is string-only.
        if self.pattern is not None and self.dtype != ColumnDataType.STRING:
            raise ValueError("pattern is only valid for string columns")

        # 4) String-only length bounds.
        string_only_fields = self.dtype != ColumnDataType.STRING
        if string_only_fields and (self.min_length is not None or self.max_length is not None):
            raise ValueError("min_length / max_length are only valid for string columns")

        # 5) Statistical distribution fields are numeric-only (integer/float).
        is_numeric = self.dtype in (ColumnDataType.INTEGER, ColumnDataType.FLOAT)
        for field_name, field_val in [
            ("mean", self.mean),
            ("std_dev", self.std_dev),
            ("median", self.median),
            ("quantiles", self.quantiles),
        ]:
            if field_val is not None and not is_numeric:
                raise ValueError(f"{field_name} is only valid for integer/float columns")
        if self.std_dev is not None and self.mean is None:
            raise ValueError("std_dev requires mean to also be set")

        # 6) counts is categorical-only.
        if self.counts is not None and self.dtype != ColumnDataType.CATEGORICAL:
            raise ValueError("counts is only valid for categorical columns")

        # 7) mixture is numeric-only and must have at least 2 components.
        if self.mixture is not None and not is_numeric:
            raise ValueError("mixture is only valid for integer/float columns")

        # 8) month_key: validate start_month / end_month as YYYYMM integers.
        if self.dtype == ColumnDataType.MONTH_KEY:
            for field_name, value in [("start_month", self.start_month), ("end_month", self.end_month)]:
                if value is not None and not _is_valid_yyyymm(value):
                    raise ValueError(
                        f"{field_name} must be a valid YYYYMM integer (month 01-12), got {value}"
                    )
            if (
                self.start_month is not None
                and self.end_month is not None
                and self.start_month > self.end_month
            ):
                raise ValueError(
                    f"start_month ({self.start_month}) cannot exceed end_month ({self.end_month})"
                )

        # 9) conditional_numeric: depends_on + conditions required.
        if self.dtype == ColumnDataType.CONDITIONAL_NUMERIC:
            if not self.depends_on:
                raise ValueError(
                    "conditional_numeric columns require 'depends_on' (name of the reference column)"
                )
            if not self.conditions:
                raise ValueError(
                    "conditional_numeric columns require 'conditions' mapping "
                    "(e.g. {\"SOHO\": {\"min\": 1, \"max\": 9}, ...})"
                )
            for cat, cond in self.conditions.items():
                if not isinstance(cond, dict):
                    raise ValueError(f"conditions[{cat!r}] must be a dict with 'min' and/or 'max'")
                if "min" not in cond and "max" not in cond:
                    raise ValueError(
                        f"conditions[{cat!r}] must have at least a 'min' or 'max' key"
                    )

        # 10) faker dtype: faker_provider is required and must be supported.
        if self.dtype == ColumnDataType.FAKER:
            if not self.faker_provider:
                raise ValueError(
                    "faker columns require 'faker_provider' to be set. "
                    f"Supported: {sorted(SUPPORTED_FAKER_PROVIDERS)}"
                )
            if self.faker_provider not in SUPPORTED_FAKER_PROVIDERS:
                raise ValueError(
                    f"unsupported faker_provider '{self.faker_provider}'. "
                    f"Supported: {sorted(SUPPORTED_FAKER_PROVIDERS)}"
                )

        # 11) llm_hint requires generation_mode to be "llm" or "hybrid".
        if self.llm_hint is not None and self.generation_mode == "rule":
            raise ValueError(
                "llm_hint is only valid when generation_mode is 'llm' or 'hybrid' "
                f"(current mode: 'rule'). Set generation_mode accordingly."
            )

        return self


__all__ = [
    "ColumnDataType",
    "ColumnSpec",
    "MixtureComponent",
    "SUPPORTED_FAKER_PROVIDERS",
    "SUPPORTED_LOCALES",
    "CONDITIONAL_NUMERIC_KEY",
    "LLM_INCOMPATIBLE_DTYPES",
]

# Convenience alias used by tests and generator
CONDITIONAL_NUMERIC_KEY = ColumnDataType.CONDITIONAL_NUMERIC.value  # "conditional_numeric"
