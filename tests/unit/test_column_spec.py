"""Unit tests for vdg.schemas.column_spec — ColumnSpec & ColumnDataType."""

from __future__ import annotations

import pytest
from pydantic import ValidationError as PydanticValidationError

from vdg.schemas.column_spec import ColumnDataType, ColumnSpec

pytestmark = pytest.mark.unit


class TestColumnDataType:
    def test_supported_types(self) -> None:
        # FR-002: 기본 7종 + 확장 3종(faker, month_key, conditional_numeric) = 10종
        expected = {
            "integer", "float", "string", "datetime", "date", "boolean", "categorical",
            "faker", "month_key", "conditional_numeric",
        }
        assert {dt.value for dt in ColumnDataType} == expected


class TestColumnSpecHappyPath:
    def test_minimal_integer(self) -> None:
        col = ColumnSpec(name="x", dtype=ColumnDataType.INTEGER)
        assert col.name == "x"
        assert col.dtype is ColumnDataType.INTEGER
        assert col.nullable is True
        assert col.nullable_ratio == 0.0

    def test_integer_with_bounds(self) -> None:
        col = ColumnSpec(name="amount", dtype="integer", min_value=0, max_value=1000)
        assert col.min_value == 0
        assert col.max_value == 1000

    def test_string_with_length_and_pattern(self) -> None:
        col = ColumnSpec(
            name="phone",
            dtype="string",
            min_length=10,
            max_length=15,
            pattern=r"^\d+$",
        )
        assert col.pattern == r"^\d+$"

    def test_categorical_with_distribution(self) -> None:
        col = ColumnSpec(
            name="region",
            dtype="categorical",
            categories=["a", "b"],
            distribution={"a": 0.4, "b": 0.6},
        )
        assert col.categories == ["a", "b"]
        assert col.distribution == {"a": 0.4, "b": 0.6}

    def test_categorical_with_categories_only(self) -> None:
        # distribution is optional when categories are provided
        col = ColumnSpec(name="region", dtype="categorical", categories=["x", "y"])
        assert col.distribution is None


class TestColumnSpecNameValidation:
    @pytest.mark.parametrize("bad_name", ["1abc", "has space", "x-y", "@email", ""])
    def test_invalid_name_rejected(self, bad_name: str) -> None:
        with pytest.raises(PydanticValidationError):
            ColumnSpec(name=bad_name, dtype="integer")

    @pytest.mark.parametrize("good_name", ["x", "X1", "_priv", "col_2", "MyColumn"])
    def test_valid_names_accepted(self, good_name: str) -> None:
        ColumnSpec(name=good_name, dtype="integer")


class TestColumnSpecBoundsConsistency:
    def test_min_greater_than_max_rejected(self) -> None:
        with pytest.raises(PydanticValidationError, match="min_value"):
            ColumnSpec(name="x", dtype="integer", min_value=10, max_value=1)

    def test_min_length_greater_than_max_length_rejected(self) -> None:
        with pytest.raises(PydanticValidationError, match="min_length"):
            ColumnSpec(name="x", dtype="string", min_length=10, max_length=2)

    def test_length_fields_rejected_on_non_string(self) -> None:
        with pytest.raises(PydanticValidationError, match="string columns"):
            ColumnSpec(name="x", dtype="integer", min_length=1)

    def test_pattern_rejected_on_non_string(self) -> None:
        with pytest.raises(PydanticValidationError, match="string"):
            ColumnSpec(name="x", dtype="integer", pattern=r"^\d+$")

    def test_invalid_regex_rejected(self) -> None:
        with pytest.raises(PydanticValidationError, match="regex"):
            ColumnSpec(name="x", dtype="string", pattern="(unclosed")


class TestColumnSpecCategorical:
    def test_categorical_without_anything_rejected(self) -> None:
        with pytest.raises(PydanticValidationError, match="categorical"):
            ColumnSpec(name="x", dtype="categorical")

    def test_distribution_sum_not_one_rejected(self) -> None:
        with pytest.raises(PydanticValidationError, match="distribution"):
            ColumnSpec(
                name="x",
                dtype="categorical",
                distribution={"a": 0.5, "b": 0.3},  # sum = 0.8
            )

    def test_distribution_with_negative_weight_rejected(self) -> None:
        with pytest.raises(PydanticValidationError, match="non-negative"):
            ColumnSpec(
                name="x",
                dtype="categorical",
                distribution={"a": 1.2, "b": -0.2},
            )

    def test_distribution_keys_mismatch_categories_rejected(self) -> None:
        with pytest.raises(PydanticValidationError, match="categories"):
            ColumnSpec(
                name="x",
                dtype="categorical",
                categories=["a", "b"],
                distribution={"a": 0.5, "c": 0.5},
            )

    def test_distribution_sum_within_tolerance_accepted(self) -> None:
        # 0.999 sum is within the ±0.001 tolerance.
        ColumnSpec(
            name="x",
            dtype="categorical",
            distribution={"a": 0.333, "b": 0.333, "c": 0.333},
        )


class TestColumnSpecNullableRatio:
    @pytest.mark.parametrize("ratio", [-0.1, 1.1, 2.0])
    def test_out_of_range_rejected(self, ratio: float) -> None:
        with pytest.raises(PydanticValidationError):
            ColumnSpec(name="x", dtype="integer", nullable_ratio=ratio)

    @pytest.mark.parametrize("ratio", [0.0, 0.5, 1.0])
    def test_in_range_accepted(self, ratio: float) -> None:
        col = ColumnSpec(name="x", dtype="integer", nullable_ratio=ratio)
        assert col.nullable_ratio == ratio


class TestColumnSpecUnknownDtype:
    def test_unsupported_dtype_rejected(self) -> None:
        with pytest.raises(PydanticValidationError):
            ColumnSpec(name="x", dtype="jsonb")


class TestColumnSpecExtraFields:
    def test_extra_field_rejected(self) -> None:
        with pytest.raises(PydanticValidationError):
            ColumnSpec(name="x", dtype="integer", surprise="!")  # type: ignore[call-arg]
