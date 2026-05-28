"""Row-level streaming generator (FR-004, NFR-003, KPI-005).

Yields one fully-built row dict at a time. Memory footprint is O(columns)
per row — the consumer (chunker / formatter) decides how many rows to buffer.

Determinism contract (KPI-005)
------------------------------
Given the same ``InputSpec`` and the same ``seed``, this function produces
the **byte-identical** row sequence on every invocation, in every process.
That property is delivered by:

1. :func:`vdg.engine.seed_manager.SeedManager.rng` returning a PCG64-backed
   generator (numpy guarantees PCG64 stream stability across versions).
2. Drawing each column's value with a fixed call shape — same RNG methods,
   same argument order, on every iteration.
3. Stringifying datetime/date values eagerly (via ``.isoformat()``) so the
   serialized representation is independent of locale / repr changes.

Value-generation note
---------------------
The per-column value logic currently lives here so the streaming layer can
ship without depending on the (not-yet-implemented) ``vdg.engine.rule_engine``
module. Once :class:`vdg.engine.rule_engine.RuleEngine` is filled in, the
``_generate_value`` helper will move there and this module will import it.
The deterministic call shape MUST be preserved by that migration.
"""

from __future__ import annotations

import datetime as _dt
import string
from collections.abc import Iterator
from typing import Any

import numpy as np

from vdg.engine.seed_manager import SeedManager
from vdg.errors import ErrorCode, GenerationError
from vdg.schemas.column_spec import ColumnDataType, ColumnSpec
from vdg.schemas.input_spec import InputSpec

# Default value ranges used when the user does not specify bounds.
# Centralized so the determinism contract is obvious from one place.
_DEFAULT_INT_RANGE = (0, 100)
_DEFAULT_FLOAT_RANGE = (0.0, 1.0)
_DEFAULT_STRING_RANGE = (5, 10)
_DEFAULT_DATE_START = _dt.date(2024, 1, 1)
_DEFAULT_DATE_END = _dt.date(2024, 12, 31)
_DEFAULT_DATETIME_START = _dt.datetime(2024, 1, 1, 0, 0, 0)
_DEFAULT_DATETIME_END = _dt.datetime(2024, 12, 31, 23, 59, 59)

_STRING_ALPHABET = string.ascii_lowercase


def generate_rows(spec: InputSpec, seed: int) -> Iterator[dict[str, Any]]:
    """Yield ``spec.row_count`` row dicts in row-major order.

    Pure generator — no rows materialize until the caller iterates, and each
    yielded dict becomes garbage-collectable as soon as the caller releases it.
    """
    rng = SeedManager().rng(seed)
    columns = spec.column_definitions
    for _ in range(spec.row_count):
        row: dict[str, Any] = {}
        for col in columns:
            row[col.name] = _generate_value(col, rng)
        yield row


def _generate_value(col: ColumnSpec, rng: np.random.Generator) -> Any:
    """Produce a single value for ``col``. Pure, deterministic given ``rng``."""
    # Null handling — drawn before any other dispatch so the RNG consumption
    # pattern is identical regardless of column type. This keeps two columns
    # of the same dtype but different ``nullable_ratio`` from desyncing the
    # stream of *other* columns when ``nullable_ratio`` is changed.
    if col.nullable and col.nullable_ratio > 0.0:
        if float(rng.random()) < col.nullable_ratio:
            return None

    dtype = col.dtype

    if dtype == ColumnDataType.INTEGER:
        lo, hi = col.min_value, col.max_value
        if lo is None:
            lo = _DEFAULT_INT_RANGE[0]
        if hi is None:
            hi = _DEFAULT_INT_RANGE[1]
        # ``integers`` upper bound is exclusive by default — make it inclusive
        # to match user intuition for "between 1 and 100".
        return int(rng.integers(int(lo), int(hi) + 1))

    if dtype == ColumnDataType.FLOAT:
        lo, hi = col.min_value, col.max_value
        if lo is None:
            lo = _DEFAULT_FLOAT_RANGE[0]
        if hi is None:
            hi = _DEFAULT_FLOAT_RANGE[1]
        return float(rng.uniform(float(lo), float(hi)))

    if dtype == ColumnDataType.BOOLEAN:
        return bool(rng.integers(0, 2))

    if dtype == ColumnDataType.STRING:
        min_len = col.min_length if col.min_length is not None else _DEFAULT_STRING_RANGE[0]
        max_len = col.max_length if col.max_length is not None else _DEFAULT_STRING_RANGE[1]
        length = int(rng.integers(min_len, max_len + 1))
        if length == 0:
            return ""
        indices = rng.integers(0, len(_STRING_ALPHABET), size=length)
        return "".join(_STRING_ALPHABET[i] for i in indices)

    if dtype == ColumnDataType.DATE:
        delta_days = (_DEFAULT_DATE_END - _DEFAULT_DATE_START).days
        offset = int(rng.integers(0, delta_days + 1))
        return (_DEFAULT_DATE_START + _dt.timedelta(days=offset)).isoformat()

    if dtype == ColumnDataType.DATETIME:
        total_seconds = int(
            (_DEFAULT_DATETIME_END - _DEFAULT_DATETIME_START).total_seconds()
        )
        offset = int(rng.integers(0, total_seconds + 1))
        return (_DEFAULT_DATETIME_START + _dt.timedelta(seconds=offset)).isoformat()

    if dtype == ColumnDataType.CATEGORICAL:
        return _pick_category(col, rng)

    # Unreachable — schema validation guarantees dtype is one of the above.
    raise GenerationError(
        f"unsupported dtype during generation: {dtype!r}",
        code=ErrorCode.UNSUPPORTED_COLUMN_TYPE,
    )


def _pick_category(col: ColumnSpec, rng: np.random.Generator) -> str:
    """Categorical draw — weighted by ``distribution`` if given, else uniform."""
    if col.distribution:
        # ``rng.choice`` requires a numpy-compatible 1-D probability vector.
        # Normalize once to absorb any rounding slop already accepted by the
        # schema (±0.001 of 1.0).
        labels = list(col.distribution.keys())
        weights = np.asarray(list(col.distribution.values()), dtype=float)
        total = weights.sum()
        if total <= 0:
            raise GenerationError(
                f"distribution weights non-positive for column '{col.name}'",
                code=ErrorCode.INVALID_DISTRIBUTION,
            )
        probs = weights / total
        return str(rng.choice(labels, p=probs))

    if col.categories:
        return str(rng.choice(col.categories))

    # Schema validation guarantees one of categories / distribution is set
    # for categorical columns; this branch is defensive only.
    raise GenerationError(
        f"categorical column '{col.name}' has no categories or distribution",
        code=ErrorCode.INVALID_DISTRIBUTION,
    )


__all__ = ["generate_rows"]
