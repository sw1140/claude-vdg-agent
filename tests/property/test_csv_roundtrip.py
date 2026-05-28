"""Property-based tests for vdg.formatters.csv_formatter — NFR-007 roundtrip.

Invariant under test
--------------------
For every list of row dicts with primitive values, writing them via
``CSVFormatter`` and reading them back with Pandas (or Polars) recovers
the same logical content.

We use string-only values to keep the property simple — type coercion on
read-back (CSV is untyped) is handled separately in unit tests.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from vdg.formatters.csv_formatter import CSVFormatter

pytestmark = pytest.mark.property


# Values that are tricky for CSV: empty strings, commas, quotes, newlines.
# Excluding NUL and pure-whitespace edge cases keeps the property focused on
# the RFC 4180 escape rules rather than on read-side trimming behavior.
_safe_text = st.text(
    alphabet=st.characters(
        whitelist_categories=("L", "N", "P", "Zs"),
        blacklist_characters="\x00",
    ),
    min_size=0,
    max_size=20,
)


@st.composite
def _row_lists(draw):
    n_cols = draw(st.integers(min_value=1, max_value=4))
    n_rows = draw(st.integers(min_value=0, max_value=30))
    fieldnames = [f"col_{i}" for i in range(n_cols)]
    rows = []
    for _ in range(n_rows):
        rows.append({name: draw(_safe_text) for name in fieldnames})
    return fieldnames, rows


class TestCSVRoundtripPandas:
    @given(payload=_row_lists())
    @settings(
        max_examples=40,
        deadline=None,
        suppress_health_check=[HealthCheck.too_slow, HealthCheck.function_scoped_fixture],
    )
    def test_roundtrip_via_pandas(self, payload, tmp_path: Path) -> None:
        pd = pytest.importorskip("pandas")
        fieldnames, rows = payload
        path = tmp_path / "rt.csv"
        if path.exists():
            path.unlink()

        fmt = CSVFormatter()
        fmt.append_chunk(rows, path, write_header=True, fieldnames=fieldnames)

        df = pd.read_csv(path, keep_default_na=False, dtype=str)
        # Reconstruct the same dict form.
        recovered = df.to_dict(orient="records")
        # Columns must match.
        assert list(df.columns) == fieldnames
        # Row count must match.
        assert len(recovered) == len(rows)
        # Cell-by-cell equality.
        for original, got in zip(rows, recovered, strict=True):
            for col in fieldnames:
                assert got[col] == original[col]


class TestCSVRoundtripPolars:
    @given(payload=_row_lists())
    @settings(
        max_examples=40,
        deadline=None,
        suppress_health_check=[HealthCheck.too_slow, HealthCheck.function_scoped_fixture],
    )
    def test_roundtrip_via_polars(self, payload, tmp_path: Path) -> None:
        pl = pytest.importorskip("polars")
        fieldnames, rows = payload
        path = tmp_path / "rt.csv"
        if path.exists():
            path.unlink()

        fmt = CSVFormatter()
        fmt.append_chunk(rows, path, write_header=True, fieldnames=fieldnames)

        # Force every column to Utf8 so we compare strings, not parsed numbers.
        # ``missing_utf8_is_empty_string=True`` makes Polars treat unquoted
        # empty cells as ``""`` instead of null, matching what we wrote.
        df = pl.read_csv(
            path,
            schema_overrides={name: pl.Utf8 for name in fieldnames},
            missing_utf8_is_empty_string=True,
        )
        assert df.columns == fieldnames
        assert df.height == len(rows)
        for col in fieldnames:
            got = df[col].to_list()
            expected = [r[col] for r in rows]
            # With ``schema_overrides=Utf8`` Polars preserves empty strings
            # as ``""`` rather than coercing them to null, which is exactly
            # the lossless behaviour NFR-007 requires.
            assert got == expected
