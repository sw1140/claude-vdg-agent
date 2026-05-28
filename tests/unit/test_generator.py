"""Unit tests for vdg.streaming.generator — basic correctness per dtype."""

from __future__ import annotations

import datetime as dt
import re
from typing import Any

import pytest

from vdg.schemas.input_spec import InputSpec
from vdg.streaming.generator import generate_rows

pytestmark = pytest.mark.unit


def _spec(columns: list[dict[str, Any]], *, row_count: int = 100) -> InputSpec:
    return InputSpec.model_validate(
        {
            "purpose": "gen test",
            "usage": "gen test",
            "column_count": len(columns),
            "column_definitions": columns,
            "data_context": "gen test ctx",
            "row_count": row_count,
        }
    )


class TestGeneratorBasic:
    def test_yields_exact_row_count(self) -> None:
        spec = _spec([{"name": "a", "dtype": "integer"}], row_count=37)
        rows = list(generate_rows(spec, seed=0))
        assert len(rows) == 37

    def test_row_has_all_columns(self) -> None:
        spec = _spec(
            [
                {"name": "a", "dtype": "integer"},
                {"name": "b", "dtype": "string"},
                {"name": "c", "dtype": "boolean"},
            ],
            row_count=5,
        )
        for row in generate_rows(spec, seed=0):
            assert set(row.keys()) == {"a", "b", "c"}


class TestGeneratorDtypes:
    def test_integer_within_bounds(self) -> None:
        spec = _spec(
            [{"name": "x", "dtype": "integer", "min_value": 10, "max_value": 20}],
            row_count=200,
        )
        for row in generate_rows(spec, seed=1):
            assert isinstance(row["x"], int) and not isinstance(row["x"], bool)
            assert 10 <= row["x"] <= 20

    def test_float_within_bounds(self) -> None:
        spec = _spec(
            [{"name": "x", "dtype": "float", "min_value": -1.0, "max_value": 1.0}],
            row_count=200,
        )
        for row in generate_rows(spec, seed=1):
            assert isinstance(row["x"], float)
            assert -1.0 <= row["x"] <= 1.0

    def test_boolean(self) -> None:
        spec = _spec([{"name": "b", "dtype": "boolean"}], row_count=200)
        rows = list(generate_rows(spec, seed=2))
        for row in rows:
            assert isinstance(row["b"], bool)
        # Both True and False should appear in 200 draws.
        values = {row["b"] for row in rows}
        assert values == {True, False}

    def test_string_within_length_bounds(self) -> None:
        spec = _spec(
            [
                {
                    "name": "s",
                    "dtype": "string",
                    "min_length": 3,
                    "max_length": 7,
                }
            ],
            row_count=100,
        )
        for row in generate_rows(spec, seed=3):
            assert isinstance(row["s"], str)
            assert 3 <= len(row["s"]) <= 7
            assert re.fullmatch(r"[a-z]+", row["s"]) is not None

    def test_date_iso_format(self) -> None:
        spec = _spec([{"name": "d", "dtype": "date"}], row_count=50)
        for row in generate_rows(spec, seed=4):
            assert isinstance(row["d"], str)
            parsed = dt.date.fromisoformat(row["d"])
            assert parsed.year == 2024

    def test_datetime_iso_format(self) -> None:
        spec = _spec([{"name": "t", "dtype": "datetime"}], row_count=50)
        for row in generate_rows(spec, seed=5):
            assert isinstance(row["t"], str)
            parsed = dt.datetime.fromisoformat(row["t"])
            assert parsed.year == 2024


class TestGeneratorCategorical:
    def test_categorical_with_distribution(self) -> None:
        spec = _spec(
            [
                {
                    "name": "c",
                    "dtype": "categorical",
                    "categories": ["a", "b"],
                    "distribution": {"a": 0.8, "b": 0.2},
                }
            ],
            row_count=1000,
        )
        values = [row["c"] for row in generate_rows(spec, seed=6)]
        assert set(values) <= {"a", "b"}
        # Roughly 80/20 with some slack. The KPI-001 test does stricter checks.
        count_a = values.count("a")
        assert 700 <= count_a <= 900

    def test_categorical_categories_only_uniform(self) -> None:
        spec = _spec(
            [{"name": "c", "dtype": "categorical", "categories": ["x", "y", "z"]}],
            row_count=300,
        )
        values = [row["c"] for row in generate_rows(spec, seed=7)]
        assert set(values) == {"x", "y", "z"}


class TestGeneratorNullable:
    def test_nullable_ratio_one_produces_only_nulls(self) -> None:
        spec = _spec(
            [
                {
                    "name": "n",
                    "dtype": "integer",
                    "nullable": True,
                    "nullable_ratio": 1.0,
                }
            ],
            row_count=50,
        )
        for row in generate_rows(spec, seed=8):
            assert row["n"] is None

    def test_nullable_ratio_zero_no_nulls(self) -> None:
        spec = _spec(
            [
                {
                    "name": "n",
                    "dtype": "integer",
                    "min_value": 0,
                    "max_value": 5,
                    "nullable": True,
                    "nullable_ratio": 0.0,
                }
            ],
            row_count=50,
        )
        for row in generate_rows(spec, seed=9):
            assert row["n"] is not None


class TestGeneratorLaziness:
    def test_generator_is_lazy(self) -> None:
        # row_count=10**9 — calling generate_rows() must not iterate or allocate.
        spec = _spec([{"name": "a", "dtype": "integer"}], row_count=10**9)
        gen = generate_rows(spec, seed=0)
        # If we only ask for 3 rows we should get them in microseconds without
        # touching the rest of the 1B-row plan.
        head = [next(gen) for _ in range(3)]
        assert len(head) == 3
