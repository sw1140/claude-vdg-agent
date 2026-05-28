"""Semantic validation — Tier 2 (FR-010, Implementation Notes §8.1).

Catches domain-level inconsistencies that Pydantic cannot express in a single
field validator, because they require visibility into the *whole* input spec
or into the *interaction* between fields:

- ``references`` (foreign keys) — does the target column exist? Is the
  reference graph acyclic? Are the dtypes compatible?
- ``monotonic`` (time-series ordering) — is the dtype orderable? Are the
  range bounds set?
- ``examples`` — do the user-provided sample values actually satisfy the
  column's own constraints (type / range / length / pattern / category)?

All failures are collected up-front and raised as a single
:class:`vdg.errors.ValidationError`, mirroring the InputValidator pattern
so callers see every problem in one pass (UX-003).
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from datetime import date, datetime
from typing import Any

from vdg.errors import ErrorCode, FieldError
from vdg.errors import ValidationError as VDGValidationError
from vdg.schemas.column_spec import ColumnDataType, ColumnSpec
from vdg.schemas.input_spec import InputSpec

_ORDERABLE_DTYPES = {
    ColumnDataType.INTEGER,
    ColumnDataType.FLOAT,
    ColumnDataType.DATE,
    ColumnDataType.DATETIME,
}


class SemanticValidator:
    """Tier-2 validator.

    Usage::

        SemanticValidator().validate(input_spec)  # raises on failure
    """

    def validate(self, spec: InputSpec) -> None:
        """Run all semantic checks. Raise once with the full ``errors`` list."""
        errors: list[FieldError] = []
        errors.extend(self._check_references(spec))
        errors.extend(self._check_monotonic(spec))
        errors.extend(self._check_examples(spec))

        if errors:
            primary_code = errors[0].code
            summary = "; ".join(fe.format() for fe in errors)
            raise VDGValidationError(summary, code=primary_code, errors=errors)

    # ------------------------------------------------------------------
    # references — foreign-key-like cross-column links
    # ------------------------------------------------------------------

    def _check_references(self, spec: InputSpec) -> Iterable[FieldError]:
        by_name = {col.name: col for col in spec.column_definitions}
        errors: list[FieldError] = []

        # First pass: existence + self-reference + dtype compatibility.
        for idx, col in enumerate(spec.column_definitions):
            target = col.references
            if target is None:
                continue
            loc = ("column_definitions", idx, "references")

            if target == col.name:
                errors.append(
                    FieldError(
                        loc=loc,
                        code=ErrorCode.REFERENCE_CYCLE,
                        message=f"column '{col.name}' cannot reference itself",
                    )
                )
                continue

            if target not in by_name:
                errors.append(
                    FieldError(
                        loc=loc,
                        code=ErrorCode.REFERENCE_NOT_FOUND,
                        message=(
                            f"column '{col.name}' references unknown column '{target}'"
                        ),
                    )
                )
                continue

            target_col = by_name[target]
            if target_col.dtype != col.dtype:
                errors.append(
                    FieldError(
                        loc=loc,
                        code=ErrorCode.REFERENCE_TYPE_MISMATCH,
                        message=(
                            f"column '{col.name}' (dtype={col.dtype.value}) references "
                            f"'{target}' (dtype={target_col.dtype.value}); "
                            "dtypes must match"
                        ),
                    )
                )

        # Second pass: cycle detection over the reference graph.
        # Only run if existence/self-reference passed for the involved columns.
        cycle_errors = self._detect_cycles(spec, by_name)
        errors.extend(cycle_errors)
        return errors

    def _detect_cycles(
        self,
        spec: InputSpec,
        by_name: dict[str, ColumnSpec],
    ) -> Iterable[FieldError]:
        """DFS-based cycle detection. Yields one FieldError per cycle member."""
        # Build adjacency only for edges that point to known columns.
        # Self-references are reported elsewhere; skip them here to avoid duplicates.
        graph: dict[str, str] = {}
        for col in spec.column_definitions:
            if col.references and col.references in by_name and col.references != col.name:
                graph[col.name] = col.references

        WHITE, GRAY, BLACK = 0, 1, 2
        color: dict[str, int] = {name: WHITE for name in graph}
        in_cycle: set[str] = set()

        def dfs(node: str, path: list[str]) -> None:
            color[node] = GRAY
            path.append(node)
            nxt = graph.get(node)
            if nxt is not None:
                if color.get(nxt) == GRAY:
                    # Found a back edge to ``nxt``; everything from nxt onward in path is in the cycle.
                    if nxt in path:
                        cycle_start = path.index(nxt)
                        in_cycle.update(path[cycle_start:])
                elif color.get(nxt) == WHITE:
                    dfs(nxt, path)
            path.pop()
            color[node] = BLACK

        for name in list(graph):
            if color[name] == WHITE:
                dfs(name, [])

        if not in_cycle:
            return []

        errors: list[FieldError] = []
        for idx, col in enumerate(spec.column_definitions):
            if col.name in in_cycle:
                errors.append(
                    FieldError(
                        loc=("column_definitions", idx, "references"),
                        code=ErrorCode.REFERENCE_CYCLE,
                        message=(
                            f"column '{col.name}' participates in a reference cycle"
                        ),
                    )
                )
        return errors

    # ------------------------------------------------------------------
    # monotonic — time-series-like ordering constraint
    # ------------------------------------------------------------------

    def _check_monotonic(self, spec: InputSpec) -> Iterable[FieldError]:
        errors: list[FieldError] = []
        for idx, col in enumerate(spec.column_definitions):
            if col.monotonic is None:
                continue
            loc = ("column_definitions", idx, "monotonic")

            if col.dtype not in _ORDERABLE_DTYPES:
                errors.append(
                    FieldError(
                        loc=loc,
                        code=ErrorCode.MONOTONIC_NOT_APPLICABLE,
                        message=(
                            f"monotonic is only valid for orderable dtypes "
                            f"(got {col.dtype.value})"
                        ),
                    )
                )
                continue

            # For numeric columns we require explicit min/max so the generator
            # has a finite span to allocate across rows. For date/datetime we
            # currently accept defaults — the generator chooses a default span.
            if col.dtype in {ColumnDataType.INTEGER, ColumnDataType.FLOAT}:
                if col.min_value is None or col.max_value is None:
                    errors.append(
                        FieldError(
                            loc=loc,
                            code=ErrorCode.MONOTONIC_RANGE_MISSING,
                            message=(
                                "monotonic numeric columns require both min_value "
                                "and max_value"
                            ),
                        )
                    )
        return errors

    # ------------------------------------------------------------------
    # examples — sample values must satisfy the column's own constraints
    # ------------------------------------------------------------------

    def _check_examples(self, spec: InputSpec) -> Iterable[FieldError]:
        errors: list[FieldError] = []
        for col_idx, col in enumerate(spec.column_definitions):
            if not col.examples:
                continue
            for ex_idx, example in enumerate(col.examples):
                problem = _example_violation(col, example)
                if problem is not None:
                    errors.append(
                        FieldError(
                            loc=("column_definitions", col_idx, "examples", ex_idx),
                            code=ErrorCode.EXAMPLE_VIOLATES_CONSTRAINT,
                            message=(
                                f"example {example!r} violates constraint: {problem}"
                            ),
                        )
                    )
        return errors


# ----------------------------------------------------------------------
# example-value compatibility helpers
# ----------------------------------------------------------------------

def _example_violation(col: ColumnSpec, value: Any) -> str | None:
    """Return None if the example satisfies the column's constraints, else a reason."""
    if value is None:
        if not col.nullable:
            return "column is not nullable but example is None"
        return None

    dtype = col.dtype

    if dtype == ColumnDataType.INTEGER:
        # Booleans subclass int — exclude them so True/False don't sneak past type check.
        if isinstance(value, bool) or not isinstance(value, int):
            return "expected integer"
        if col.min_value is not None and value < col.min_value:
            return f"below min_value ({col.min_value})"
        if col.max_value is not None and value > col.max_value:
            return f"above max_value ({col.max_value})"
        return None

    if dtype == ColumnDataType.FLOAT:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return "expected number"
        if col.min_value is not None and value < col.min_value:
            return f"below min_value ({col.min_value})"
        if col.max_value is not None and value > col.max_value:
            return f"above max_value ({col.max_value})"
        return None

    if dtype == ColumnDataType.BOOLEAN:
        if not isinstance(value, bool):
            return "expected boolean"
        return None

    if dtype == ColumnDataType.STRING:
        if not isinstance(value, str):
            return "expected string"
        if col.min_length is not None and len(value) < col.min_length:
            return f"shorter than min_length ({col.min_length})"
        if col.max_length is not None and len(value) > col.max_length:
            return f"longer than max_length ({col.max_length})"
        if col.pattern is not None and not re.fullmatch(col.pattern, value):
            return f"does not match pattern {col.pattern!r}"
        return None

    if dtype == ColumnDataType.CATEGORICAL:
        # Compare against categories first, then distribution keys if no categories.
        valid: set[str] | None = None
        if col.categories is not None:
            valid = set(col.categories)
        elif col.distribution is not None:
            valid = set(col.distribution.keys())
        if valid is not None and value not in valid:
            return f"not in categories {sorted(valid)}"
        return None

    if dtype == ColumnDataType.DATE:
        return None if _is_parseable_date(value) else "expected ISO date (YYYY-MM-DD)"

    if dtype == ColumnDataType.DATETIME:
        return None if _is_parseable_datetime(value) else "expected ISO datetime"

    return None


def _is_parseable_date(value: Any) -> bool:
    if isinstance(value, date) and not isinstance(value, datetime):
        return True
    if not isinstance(value, str):
        return False
    try:
        date.fromisoformat(value)
        return True
    except ValueError:
        return False


def _is_parseable_datetime(value: Any) -> bool:
    if isinstance(value, datetime):
        return True
    if not isinstance(value, str):
        return False
    try:
        datetime.fromisoformat(value)
        return True
    except ValueError:
        return False


__all__ = ["SemanticValidator"]
