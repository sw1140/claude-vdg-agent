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
from typing import TYPE_CHECKING, Any

import numpy as np

from vdg.engine.seed_manager import SeedManager
from vdg.errors import ErrorCode, GenerationError
from vdg.schemas.column_spec import ColumnDataType, ColumnSpec
from vdg.schemas.input_spec import InputSpec

if TYPE_CHECKING:
    from vdg.engine.context_engine import ContextEngine

# ---------------------------------------------------------------------------
# Optional Faker integration — multi-locale support (FR-012)
# ---------------------------------------------------------------------------
try:
    from faker import Faker as _FakerLib
    _faker_available: bool = True
except ImportError:  # pragma: no cover
    _FakerLib = None  # type: ignore[assignment, misc]
    _faker_available = False

# Locale → Faker instance cache (lazily populated; ko_KR pre-initialized below).
_faker_cache: dict[str, object] = {}


def _get_faker_instance(locale: str) -> object | None:
    """Return a Faker instance for *locale*, creating it lazily if needed.

    The ko_KR instance includes the RealKoreanCompanyProvider (real company
    names from public CSV data).  All other locales use the default Faker
    provider for that locale.

    Returns ``None`` when the Faker package is not installed.
    """
    if not _faker_available:
        return None  # pragma: no cover
    if locale not in _faker_cache:
        instance = _FakerLib(locale)  # type: ignore[misc]
        if locale == "ko_KR":
            try:
                from vdg.export.real_company_provider import (
                    RealKoreanCompanyProvider as _RealCoProvider,
                )
                instance.add_provider(_RealCoProvider)
            except Exception:  # pragma: no cover
                pass
        _faker_cache[locale] = instance
    return _faker_cache[locale]


# Pre-initialize ko_KR (the default locale) so the RealKoreanCompanyProvider
# is registered eagerly rather than on first call.
if _faker_available:
    _get_faker_instance("ko_KR")

# Default value ranges used when the user does not specify bounds.
# Centralized so the determinism contract is obvious from one place.
_DEFAULT_INT_RANGE = (0, 100)
_DEFAULT_FLOAT_RANGE = (0.0, 1.0)
_DEFAULT_STRING_RANGE = (5, 10)
_DEFAULT_DATE_START = _dt.date(2024, 1, 1)
_DEFAULT_DATE_END = _dt.date(2024, 12, 31)
_DEFAULT_DATETIME_START = _dt.datetime(2024, 1, 1, 0, 0, 0)
_DEFAULT_DATETIME_END = _dt.datetime(2024, 12, 31, 23, 59, 59)
_DEFAULT_MONTH_KEY_START = 202401  # YYYYMM
_DEFAULT_MONTH_KEY_END   = 202412  # YYYYMM

_STRING_ALPHABET = string.ascii_lowercase


def generate_rows(
    spec: InputSpec,
    seed: int,
    *,
    context_engine: "ContextEngine | None" = None,
) -> Iterator[dict[str, Any]]:
    """Yield ``spec.row_count`` row dicts in row-major order.

    Columns with ``counts`` are materialized once before streaming starts
    (pre-shuffled with the seeded RNG) so their exact counts are honoured.
    All other columns are generated lazily, one value at a time.

    Determinism contract (KPI-005): same seed → byte-identical output because
    (a) counts arrays are shuffled before the row loop in a fixed column order,
    then (b) per-row values are drawn with fixed call shapes.

    Args:
        spec:           Validated input specification.
        seed:           Run seed. Identical seed → identical output (FR-008).
        context_engine: Optional LLM routing engine (FR-003).  When provided,
                        columns with ``generation_mode in ("llm", "hybrid")``
                        are pre-generated in batches of 200 (§12.2 recommendation)
                        before the row loop.  Rule-based columns are unaffected.
                        When ``None`` (default), LLM-mode columns fall back to
                        rule-based generation silently (backward compatible).
    """
    rng = SeedManager().rng(seed)
    columns = spec.column_definitions

    # Seed Faker instances for best-effort determinism when faker columns exist.
    # Faker uses Python's random.Random independently of numpy's PCG64, so we derive
    # a 32-bit seed from the run seed (Faker's seed range) and call seed_instance.
    # All locales used by faker columns are seeded with the same derived seed so
    # each locale's instance is independently deterministic (KPI-005).
    if _faker_available:
        faker_locales = {
            col.locale
            for col in columns
            if col.dtype == ColumnDataType.FAKER
        }
        if faker_locales:
            faker_seed = seed % (2**32 - 1)
            for _locale in faker_locales:
                _inst = _get_faker_instance(_locale)
                if _inst is not None:
                    _inst.seed_instance(faker_seed)  # type: ignore[attr-defined]

    # Pre-build shuffled value arrays for counts-based categorical columns.
    # These are built before the row loop so the RNG state consumed here is
    # always the same regardless of how many rows have been requested.
    counts_arrays: dict[str, list[str]] = {}
    for col in columns:
        if col.counts is not None:
            values: list[str] = []
            for cat, cnt in col.counts.items():
                values.extend([cat] * cnt)
            rng.shuffle(values)          # in-place, deterministic given seed
            counts_arrays[col.name] = values

    counts_pos: dict[str, int] = {name: 0 for name in counts_arrays}

    # FR-010: Pre-compute effective category pools for FK-referencing columns.
    # "Effective domain" of the parent = categories with declared probability > 0
    # (or all categories when no distribution is set). Child columns are then
    # restricted to the intersection of their own categories and that domain.
    # Limitation: domain is based on *declared* probabilities, not runtime-generated
    # frequencies — the PRD FR-010 description documents this boundary explicitly.
    col_by_name: dict[str, ColumnSpec] = {c.name: c for c in columns}
    effective_cats: dict[str, list[str]] = {}
    for col in columns:
        if (
            col.references
            and col.dtype == ColumnDataType.CATEGORICAL
            and col.name not in counts_arrays
        ):
            parent = col_by_name.get(col.references)
            if parent is not None and parent.dtype == ColumnDataType.CATEGORICAL:
                if parent.distribution:
                    parent_domain: frozenset[str] = frozenset(
                        k for k, v in parent.distribution.items() if v > 0
                    )
                else:
                    parent_domain = frozenset(parent.categories or [])
                child_cats = col.categories or list((col.distribution or {}).keys())
                child_pool = [c for c in child_cats if c in parent_domain]
                if child_pool:
                    effective_cats[col.name] = child_pool

    # LLM column pre-generation (FR-003, batch=200, R-001 compliance).
    # Must happen BEFORE the row loop and must NOT consume the numpy RNG
    # so rule-based column determinism (KPI-005) is preserved.
    llm_values: dict[str, dict[int, str]] = {}  # {col_name: {row_idx: value}}
    if context_engine is not None:
        llm_cols = [
            c for c in columns if c.generation_mode in ("llm", "hybrid")
        ]
        for col in llm_cols:
            llm_values[col.name] = context_engine.pre_generate_column(
                col,
                spec.row_count,
                seed,
                spec.data_context,
            )

    for row_idx in range(spec.row_count):
        row: dict[str, Any] = {}
        for col in columns:
            if col.name in llm_values:
                # LLM pre-generated value — row_idx guaranteed in dict.
                row[col.name] = llm_values[col.name].get(row_idx)
            elif col.name in counts_arrays:
                pos = counts_pos[col.name]
                row[col.name] = counts_arrays[col.name][pos]
                counts_pos[col.name] = pos + 1
            elif col.dtype == ColumnDataType.CONDITIONAL_NUMERIC:
                # Pass the partial row so the generator can look up depends_on's value.
                row[col.name] = _generate_conditional_numeric(col, rng, row)
            elif col.name in effective_cats:
                # FR-010: child categories limited to parent's declared effective domain.
                row[col.name] = _pick_restricted_category(col, rng, effective_cats[col.name])
            else:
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
        # Priority: mixture > quantiles > normal > uniform.
        if col.mixture is not None:
            return _sample_mixture(col, rng, as_int=True)
        if col.quantiles is not None:
            return _sample_quantiles(col, rng, as_int=True)
        if col.mean is not None and col.std_dev is not None:
            return _sample_normal(col, rng, as_int=True)
        lo, hi = col.min_value, col.max_value
        if lo is None:
            lo = _DEFAULT_INT_RANGE[0]
        if hi is None:
            hi = _DEFAULT_INT_RANGE[1]
        # ``integers`` upper bound is exclusive by default — make it inclusive
        # to match user intuition for "between 1 and 100".
        return int(rng.integers(int(lo), int(hi) + 1))

    if dtype == ColumnDataType.FLOAT:
        if col.mixture is not None:
            return _sample_mixture(col, rng, as_int=False)
        if col.quantiles is not None:
            return _sample_quantiles(col, rng, as_int=False)
        if col.mean is not None and col.std_dev is not None:
            return _sample_normal(col, rng, as_int=False)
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

    if dtype == ColumnDataType.FAKER:
        return _generate_faker_value(col)

    if dtype == ColumnDataType.MONTH_KEY:
        return _generate_month_key(col, rng)

    # CONDITIONAL_NUMERIC is handled in generate_rows (needs the partial row dict),
    # so reaching this branch means it was called incorrectly; return 0.0 defensively.
    if dtype == ColumnDataType.CONDITIONAL_NUMERIC:
        return 0.0

    # Unreachable — schema validation guarantees dtype is one of the above.
    raise GenerationError(
        f"unsupported dtype during generation: {dtype!r}",
        code=ErrorCode.UNSUPPORTED_COLUMN_TYPE,
    )


def _pick_restricted_category(
    col: ColumnSpec, rng: np.random.Generator, restricted: list[str]
) -> Any:
    """Uniform sample from ``restricted`` — the FK-constrained category pool (FR-010).

    Null handling runs first with the same RNG call pattern as ``_generate_value``,
    preserving the determinism contract (KPI-005).
    """
    if col.nullable and col.nullable_ratio > 0.0:
        if float(rng.random()) < col.nullable_ratio:
            return None
    return str(rng.choice(restricted))


def _pick_category(col: ColumnSpec, rng: np.random.Generator) -> str:
    """Categorical draw — weighted by ``distribution`` if given, else uniform.

    Columns with ``counts`` are handled upstream in ``generate_rows`` via the
    pre-shuffled array; this function is only reached for distribution/categories
    columns.
    """
    if col.distribution:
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

    raise GenerationError(
        f"categorical column '{col.name}' has no categories or distribution",
        code=ErrorCode.INVALID_DISTRIBUTION,
    )


# ---------------------------------------------------------------------------
# Faker generation helper
# ---------------------------------------------------------------------------

def _generate_faker_value(col: ColumnSpec) -> str:
    """Call the Faker provider method for ``col.faker_provider``.

    Uses the locale-specific Faker instance from ``_faker_cache`` seeded at the
    start of ``generate_rows``.  The locale is taken from ``col.locale``
    (default ``"ko_KR"``), enabling per-column locale override (FR-012).

    Raises :class:`GenerationError` if Faker is not installed or the requested
    provider is unavailable on the column's locale.
    """
    locale = col.locale  # e.g. "ko_KR", "ja_JP", "en_US"
    faker_inst = _get_faker_instance(locale)
    if faker_inst is None:
        raise GenerationError(
            "Faker package is not installed. Run: pip install 'Faker>=20.0'",
            code=ErrorCode.UNSUPPORTED_COLUMN_TYPE,
        )
    method = getattr(faker_inst, col.faker_provider, None)
    if method is None or not callable(method):
        raise GenerationError(
            f"faker provider '{col.faker_provider}' is not available "
            f"on the {locale} locale",
            code=ErrorCode.UNSUPPORTED_COLUMN_TYPE,
        )
    return str(method())


# ---------------------------------------------------------------------------
# Conditional numeric helper
# ---------------------------------------------------------------------------

def _generate_conditional_numeric(
    col: ColumnSpec,
    rng: np.random.Generator,
    partial_row: dict[str, Any],
) -> Any:
    """Generate a float value whose [min, max] is chosen from col.conditions
    by looking up the value of col.depends_on in the partially-built row.

    Nullable handling runs first (uses the numpy RNG like all other dtypes).
    Falls back to col.min_value / col.max_value (or module defaults) when the
    depends_on value is absent or not found in conditions.
    """
    if col.nullable and col.nullable_ratio > 0.0:
        if float(rng.random()) < col.nullable_ratio:
            return None

    ref_val = str(partial_row.get(col.depends_on, "")) if col.depends_on else ""
    cond: dict[str, float] = (col.conditions or {}).get(ref_val, {})

    lo = cond.get("min", col.min_value if col.min_value is not None else _DEFAULT_FLOAT_RANGE[0])
    hi = cond.get("max", col.max_value if col.max_value is not None else _DEFAULT_FLOAT_RANGE[1])

    return float(rng.uniform(float(lo), float(hi)))


# ---------------------------------------------------------------------------
# Month key helper
# ---------------------------------------------------------------------------

def _generate_month_key(col: ColumnSpec, rng: np.random.Generator) -> int:
    """Pick a random valid YYYYMM integer within [start_month, end_month].

    The full list of valid months is materialised once per call (at most ~1200
    entries for a 100-year span) so the RNG call count is always exactly one
    ``integers`` call — the determinism contract (KPI-005) is preserved.
    """
    start = col.start_month if col.start_month is not None else _DEFAULT_MONTH_KEY_START
    end   = col.end_month   if col.end_month   is not None else _DEFAULT_MONTH_KEY_END

    # Build the complete list of valid YYYYMM values in the range.
    valid: list[int] = []
    y, m = divmod(start, 100)
    ey, em = divmod(end, 100)
    while y * 100 + m <= ey * 100 + em:
        valid.append(y * 100 + m)
        m += 1
        if m > 12:
            m = 1
            y += 1

    if not valid:
        return start  # defensive fallback; schema validation prevents this

    return int(valid[int(rng.integers(0, len(valid)))])


# ---------------------------------------------------------------------------
# Mixture distribution helpers
# ---------------------------------------------------------------------------

def _sample_mixture(col: ColumnSpec, rng: np.random.Generator, *, as_int: bool) -> Any:
    """Weighted sample from a mixture of distributions.

    Component selection uses one ``rng.uniform`` call (inverse-CDF on cumulative
    weights) so the RNG call count is deterministic regardless of numpy version.
    Value generation then adds one more call — total: 2 calls per value.
    """
    components = col.mixture
    weights = np.array([c.weight for c in components], dtype=float)
    weights = weights / weights.sum()          # normalize to sum == 1.0
    cum = np.cumsum(weights)
    u = float(rng.uniform(0.0, 1.0))           # 1 call for component selection
    comp_idx = int(np.searchsorted(cum, u))
    comp_idx = min(comp_idx, len(components) - 1)  # guard against floating-point edge
    comp = components[comp_idx]

    dt = comp.dist_type
    lo = float(comp.min_value) if comp.min_value is not None else -np.inf
    hi = float(comp.max_value) if comp.max_value is not None else np.inf

    if dt == "uniform":
        lo_u = comp.min_value if comp.min_value is not None else (_DEFAULT_INT_RANGE[0] if as_int else _DEFAULT_FLOAT_RANGE[0])
        hi_u = comp.max_value if comp.max_value is not None else (_DEFAULT_INT_RANGE[1] if as_int else _DEFAULT_FLOAT_RANGE[1])
        if as_int:
            return int(rng.integers(int(lo_u), int(hi_u) + 1))
        return float(rng.uniform(float(lo_u), float(hi_u)))

    if dt == "normal":
        value = float(np.clip(float(rng.normal(comp.mean, comp.std_dev)), lo, hi))
        return int(round(value)) if as_int else value

    if dt == "quantile":
        pcts = np.linspace(0.0, 1.0, len(comp.quantiles))
        u2 = float(rng.uniform(0.0, 1.0))
        value = float(np.clip(float(np.interp(u2, pcts, comp.quantiles)), lo, hi))
        return int(round(value)) if as_int else value

    raise GenerationError(
        f"unsupported mixture component dist_type: {dt!r}",
        code=ErrorCode.UNSUPPORTED_COLUMN_TYPE,
    )


# ---------------------------------------------------------------------------
# Single-distribution helpers
# ---------------------------------------------------------------------------

def _clip(value: float, col: ColumnSpec) -> float:
    """Clip ``value`` to [min_value, max_value] when bounds are specified."""
    lo = float(col.min_value) if col.min_value is not None else -np.inf
    hi = float(col.max_value) if col.max_value is not None else np.inf
    return float(np.clip(value, lo, hi))


def _sample_normal(col: ColumnSpec, rng: np.random.Generator, *, as_int: bool) -> Any:
    """Draw from normal(mean, std_dev), clip to [min_value, max_value]."""
    value = _clip(float(rng.normal(col.mean, col.std_dev)), col)
    return int(round(value)) if as_int else value


def _sample_quantiles(col: ColumnSpec, rng: np.random.Generator, *, as_int: bool) -> Any:
    """Piecewise-linear CDF interpolation from ``col.quantiles``.

    The N quantile values are treated as equally-spaced CDF reference points
    spanning [p=0, p=1]. A uniform U[0,1] draw is mapped through ``np.interp``
    to produce a sample that respects the shape encoded in the quantile array.
    Result is clipped to [min_value, max_value] if those bounds are set.
    """
    quantiles = col.quantiles
    pcts = np.linspace(0.0, 1.0, len(quantiles))
    u = float(rng.uniform(0.0, 1.0))
    value = _clip(float(np.interp(u, pcts, quantiles)), col)
    return int(round(value)) if as_int else value


__all__ = ["generate_rows"]
