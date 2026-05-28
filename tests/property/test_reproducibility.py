"""Property-based tests for KPI-005 — reproducibility (FR-008).

Invariant under test
--------------------
For every valid InputSpec and every valid seed, two consecutive calls to
``generate_rows(spec, seed)`` produce **byte-identical** row sequences.

This is the load-bearing property that makes VDG outputs reproducible across
runs, hosts, and CI pipelines. If this test ever flakes, KPI-005 is dead and
the cause is almost certainly:

- A non-PCG64 BitGenerator slipping in somewhere
- A non-deterministic Python construct (set iteration order, dict insertion
  shadowing, os.urandom() in the hot path)
- A library version bump that broke numpy's PCG64 stream guarantee
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from vdg.schemas.input_spec import InputSpec
from vdg.streaming.generator import generate_rows

pytestmark = pytest.mark.property


_MAX_SEED = 2**63  # use 63-bit ceiling so Hypothesis stays in int range


# ---------------------------------------------------------------------------
# Strategies — build small but diverse InputSpec dicts
# ---------------------------------------------------------------------------

@st.composite
def _column_dict(draw: Any, *, name: str) -> dict[str, Any]:
    dtype = draw(
        st.sampled_from(
            ["integer", "float", "boolean", "string", "date", "datetime", "categorical"]
        )
    )
    col: dict[str, Any] = {"name": name, "dtype": dtype}

    if dtype == "integer":
        lo = draw(st.integers(min_value=-1000, max_value=1000))
        hi = draw(st.integers(min_value=lo, max_value=lo + 5000))
        col["min_value"] = lo
        col["max_value"] = hi

    elif dtype == "float":
        lo = draw(st.floats(min_value=-1e6, max_value=1e6, allow_nan=False, allow_infinity=False))
        hi = draw(
            st.floats(
                min_value=lo,
                max_value=lo + 1e6,
                allow_nan=False,
                allow_infinity=False,
            )
        )
        col["min_value"] = lo
        col["max_value"] = hi

    elif dtype == "string":
        min_len = draw(st.integers(min_value=1, max_value=5))
        max_len = draw(st.integers(min_value=min_len, max_value=min_len + 10))
        col["min_length"] = min_len
        col["max_length"] = max_len

    elif dtype == "categorical":
        n_cats = draw(st.integers(min_value=2, max_value=5))
        cats = [f"cat_{i}" for i in range(n_cats)]
        col["categories"] = cats
        if draw(st.booleans()):
            weights = draw(
                st.lists(
                    st.floats(min_value=0.01, max_value=1.0, allow_nan=False, allow_infinity=False),
                    min_size=n_cats,
                    max_size=n_cats,
                )
            )
            total = sum(weights)
            col["distribution"] = {c: w / total for c, w in zip(cats, weights, strict=True)}

    return col


@st.composite
def _input_spec(draw: Any) -> InputSpec:
    n_cols = draw(st.integers(min_value=1, max_value=4))
    cols = [draw(_column_dict(name=f"col_{i}")) for i in range(n_cols)]
    return InputSpec.model_validate(
        {
            "purpose": "property test",
            "usage": "reproducibility property",
            "column_count": n_cols,
            "column_definitions": cols,
            "data_context": "hypothesis-generated spec",
            "row_count": draw(st.integers(min_value=1, max_value=40)),
        }
    )


# ---------------------------------------------------------------------------
# KPI-005 — byte-identical reproducibility
# ---------------------------------------------------------------------------


def _row_hash(rows: list[dict[str, Any]]) -> str:
    """Stable hash of a row sequence — uses sorted JSON of each row."""
    payload = json.dumps(
        [{k: r[k] for k in sorted(r)} for r in rows],
        sort_keys=True,
        ensure_ascii=False,
        default=str,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


class TestReproducibility:
    @given(spec=_input_spec(), seed=st.integers(min_value=0, max_value=_MAX_SEED))
    @settings(
        max_examples=40,
        deadline=None,
        suppress_health_check=[HealthCheck.too_slow, HealthCheck.data_too_large],
    )
    def test_same_seed_byte_identical(self, spec: InputSpec, seed: int) -> None:
        a = list(generate_rows(spec, seed))
        b = list(generate_rows(spec, seed))
        assert _row_hash(a) == _row_hash(b)
        assert a == b

    # NOTE: a "different seeds → different streams" property is fundamentally
    # statistical (any low-cardinality spec — integer with min==max, single-
    # category, etc. — yields identical streams across all seeds). The
    # equivalent invariant is covered as a deterministic unit test in
    # ``tests/unit/test_seed_manager.py::TestSeedManagerRng::test_different_seeds_different_streams``
    # against a fixed high-cardinality RNG draw, which avoids Hypothesis
    # finding degenerate counterexamples on every run.


class TestRowCountInvariant:
    @given(spec=_input_spec(), seed=st.integers(min_value=0, max_value=_MAX_SEED))
    @settings(
        max_examples=30,
        deadline=None,
        suppress_health_check=[HealthCheck.too_slow, HealthCheck.data_too_large],
    )
    def test_yields_exact_row_count(self, spec: InputSpec, seed: int) -> None:
        rows = list(generate_rows(spec, seed))
        assert len(rows) == spec.row_count


class TestSchemaFidelity:
    """KPI-001 sibling: every row has every column."""

    @given(spec=_input_spec(), seed=st.integers(min_value=0, max_value=_MAX_SEED))
    @settings(
        max_examples=30,
        deadline=None,
        suppress_health_check=[HealthCheck.too_slow, HealthCheck.data_too_large],
    )
    def test_each_row_has_all_columns(self, spec: InputSpec, seed: int) -> None:
        expected = {col.name for col in spec.column_definitions}
        for row in generate_rows(spec, seed):
            assert set(row.keys()) == expected
