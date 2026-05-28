"""Unit tests for vdg.validators.semantic_validator — Tier-2 (FR-010)."""

from __future__ import annotations

from copy import deepcopy
from typing import Any

import pytest

from vdg.errors import ErrorCode, ValidationError as VDGValidationError
from vdg.schemas.input_spec import InputSpec
from vdg.validators.semantic_validator import SemanticValidator

pytestmark = pytest.mark.unit


def _spec_with_columns(
    columns: list[dict[str, Any]],
    *,
    row_count: int = 100,
) -> InputSpec:
    return InputSpec.model_validate(
        {
            "purpose": "semantic test",
            "usage": "semantic test",
            "column_count": len(columns),
            "column_definitions": columns,
            "data_context": "test ctx",
            "row_count": row_count,
        }
    )


def _codes(err: VDGValidationError) -> set[ErrorCode]:
    return {fe.code for fe in err.errors}


# =============================================================================
# Happy path
# =============================================================================


class TestSemanticValidatorHappyPath:
    def test_minimal_spec_passes(self, valid_input_spec_dict: dict[str, Any]) -> None:
        spec = InputSpec.model_validate(valid_input_spec_dict)
        SemanticValidator().validate(spec)  # no exception

    def test_valid_references_pass(self) -> None:
        spec = _spec_with_columns(
            [
                {"name": "customer_id", "dtype": "integer", "min_value": 1, "max_value": 1000},
                {"name": "order_customer_id", "dtype": "integer", "min_value": 1, "max_value": 1000, "references": "customer_id"},
            ]
        )
        SemanticValidator().validate(spec)


# =============================================================================
# references (foreign-key-like)
# =============================================================================


class TestReferencesNotFound:
    def test_reference_to_missing_column(self) -> None:
        spec = _spec_with_columns(
            [
                {"name": "a", "dtype": "integer", "references": "nonexistent"},
                {"name": "b", "dtype": "integer"},
            ]
        )
        with pytest.raises(VDGValidationError) as exc_info:
            SemanticValidator().validate(spec)
        assert ErrorCode.REFERENCE_NOT_FOUND in _codes(exc_info.value)


class TestReferencesSelf:
    def test_self_reference_rejected(self) -> None:
        spec = _spec_with_columns(
            [
                {"name": "a", "dtype": "integer", "references": "a"},
                {"name": "b", "dtype": "integer"},
            ]
        )
        with pytest.raises(VDGValidationError) as exc_info:
            SemanticValidator().validate(spec)
        assert ErrorCode.REFERENCE_CYCLE in _codes(exc_info.value)


class TestReferencesCycle:
    def test_two_node_cycle_rejected(self) -> None:
        spec = _spec_with_columns(
            [
                {"name": "a", "dtype": "integer", "references": "b"},
                {"name": "b", "dtype": "integer", "references": "a"},
            ]
        )
        with pytest.raises(VDGValidationError) as exc_info:
            SemanticValidator().validate(spec)
        codes = _codes(exc_info.value)
        assert ErrorCode.REFERENCE_CYCLE in codes

    def test_three_node_cycle_rejected(self) -> None:
        spec = _spec_with_columns(
            [
                {"name": "a", "dtype": "integer", "references": "b"},
                {"name": "b", "dtype": "integer", "references": "c"},
                {"name": "c", "dtype": "integer", "references": "a"},
            ]
        )
        with pytest.raises(VDGValidationError) as exc_info:
            SemanticValidator().validate(spec)
        assert ErrorCode.REFERENCE_CYCLE in _codes(exc_info.value)

    def test_long_chain_without_cycle_passes(self) -> None:
        spec = _spec_with_columns(
            [
                {"name": "a", "dtype": "integer"},
                {"name": "b", "dtype": "integer", "references": "a"},
                {"name": "c", "dtype": "integer", "references": "b"},
                {"name": "d", "dtype": "integer", "references": "c"},
            ]
        )
        SemanticValidator().validate(spec)


class TestReferencesTypeMismatch:
    def test_dtype_mismatch_rejected(self) -> None:
        spec = _spec_with_columns(
            [
                {"name": "a", "dtype": "integer"},
                {"name": "b", "dtype": "string", "references": "a"},
            ]
        )
        with pytest.raises(VDGValidationError) as exc_info:
            SemanticValidator().validate(spec)
        assert ErrorCode.REFERENCE_TYPE_MISMATCH in _codes(exc_info.value)


# =============================================================================
# monotonic (time-series ordering)
# =============================================================================


class TestMonotonicApplicability:
    def test_monotonic_on_string_rejected(self) -> None:
        spec = _spec_with_columns(
            [
                {"name": "a", "dtype": "string", "monotonic": "increasing"},
            ]
        )
        with pytest.raises(VDGValidationError) as exc_info:
            SemanticValidator().validate(spec)
        assert ErrorCode.MONOTONIC_NOT_APPLICABLE in _codes(exc_info.value)

    def test_monotonic_on_boolean_rejected(self) -> None:
        spec = _spec_with_columns(
            [
                {"name": "a", "dtype": "boolean", "monotonic": "decreasing"},
            ]
        )
        with pytest.raises(VDGValidationError) as exc_info:
            SemanticValidator().validate(spec)
        assert ErrorCode.MONOTONIC_NOT_APPLICABLE in _codes(exc_info.value)

    def test_monotonic_on_categorical_rejected(self) -> None:
        spec = _spec_with_columns(
            [
                {
                    "name": "a",
                    "dtype": "categorical",
                    "categories": ["x", "y"],
                    "monotonic": "increasing",
                },
            ]
        )
        with pytest.raises(VDGValidationError) as exc_info:
            SemanticValidator().validate(spec)
        assert ErrorCode.MONOTONIC_NOT_APPLICABLE in _codes(exc_info.value)


class TestMonotonicRangeRequired:
    def test_numeric_monotonic_without_range_rejected(self) -> None:
        spec = _spec_with_columns(
            [
                {"name": "a", "dtype": "integer", "monotonic": "increasing"},
            ]
        )
        with pytest.raises(VDGValidationError) as exc_info:
            SemanticValidator().validate(spec)
        assert ErrorCode.MONOTONIC_RANGE_MISSING in _codes(exc_info.value)

    def test_numeric_monotonic_with_range_passes(self) -> None:
        spec = _spec_with_columns(
            [
                {
                    "name": "a",
                    "dtype": "integer",
                    "monotonic": "increasing",
                    "min_value": 0,
                    "max_value": 100,
                },
            ]
        )
        SemanticValidator().validate(spec)

    def test_datetime_monotonic_without_range_passes(self) -> None:
        # Date/datetime use default ranges in the generator, so no range required.
        spec = _spec_with_columns(
            [
                {"name": "ts", "dtype": "datetime", "monotonic": "increasing"},
            ]
        )
        SemanticValidator().validate(spec)


# =============================================================================
# examples
# =============================================================================


class TestExamplesIntegers:
    def test_integer_example_below_min_rejected(self) -> None:
        spec = _spec_with_columns(
            [
                {
                    "name": "a",
                    "dtype": "integer",
                    "min_value": 10,
                    "max_value": 20,
                    "examples": [5, 15],
                },
            ]
        )
        with pytest.raises(VDGValidationError) as exc_info:
            SemanticValidator().validate(spec)
        assert ErrorCode.EXAMPLE_VIOLATES_CONSTRAINT in _codes(exc_info.value)

    def test_integer_example_above_max_rejected(self) -> None:
        spec = _spec_with_columns(
            [
                {
                    "name": "a",
                    "dtype": "integer",
                    "min_value": 0,
                    "max_value": 10,
                    "examples": [11],
                },
            ]
        )
        with pytest.raises(VDGValidationError) as exc_info:
            SemanticValidator().validate(spec)
        assert ErrorCode.EXAMPLE_VIOLATES_CONSTRAINT in _codes(exc_info.value)

    def test_integer_example_wrong_type_rejected(self) -> None:
        spec = _spec_with_columns(
            [{"name": "a", "dtype": "integer", "examples": ["not_an_int"]}]
        )
        with pytest.raises(VDGValidationError) as exc_info:
            SemanticValidator().validate(spec)
        assert ErrorCode.EXAMPLE_VIOLATES_CONSTRAINT in _codes(exc_info.value)

    def test_integer_examples_pass(self) -> None:
        spec = _spec_with_columns(
            [
                {
                    "name": "a",
                    "dtype": "integer",
                    "min_value": 0,
                    "max_value": 100,
                    "examples": [0, 50, 100],
                },
            ]
        )
        SemanticValidator().validate(spec)


class TestExamplesStrings:
    def test_string_example_violating_pattern_rejected(self) -> None:
        spec = _spec_with_columns(
            [
                {
                    "name": "a",
                    "dtype": "string",
                    "pattern": r"^\d+$",
                    "examples": ["abc"],
                },
            ]
        )
        with pytest.raises(VDGValidationError) as exc_info:
            SemanticValidator().validate(spec)
        assert ErrorCode.EXAMPLE_VIOLATES_CONSTRAINT in _codes(exc_info.value)

    def test_string_example_too_short_rejected(self) -> None:
        spec = _spec_with_columns(
            [
                {
                    "name": "a",
                    "dtype": "string",
                    "min_length": 5,
                    "max_length": 10,
                    "examples": ["hi"],
                },
            ]
        )
        with pytest.raises(VDGValidationError) as exc_info:
            SemanticValidator().validate(spec)
        assert ErrorCode.EXAMPLE_VIOLATES_CONSTRAINT in _codes(exc_info.value)


class TestExamplesCategorical:
    def test_categorical_example_not_in_categories_rejected(self) -> None:
        spec = _spec_with_columns(
            [
                {
                    "name": "a",
                    "dtype": "categorical",
                    "categories": ["x", "y"],
                    "examples": ["z"],
                },
            ]
        )
        with pytest.raises(VDGValidationError) as exc_info:
            SemanticValidator().validate(spec)
        assert ErrorCode.EXAMPLE_VIOLATES_CONSTRAINT in _codes(exc_info.value)

    def test_categorical_examples_match_categories_pass(self) -> None:
        spec = _spec_with_columns(
            [
                {
                    "name": "a",
                    "dtype": "categorical",
                    "categories": ["x", "y"],
                    "examples": ["x", "y"],
                },
            ]
        )
        SemanticValidator().validate(spec)


class TestExamplesDate:
    def test_date_example_malformed_rejected(self) -> None:
        spec = _spec_with_columns(
            [{"name": "d", "dtype": "date", "examples": ["nope"]}]
        )
        with pytest.raises(VDGValidationError) as exc_info:
            SemanticValidator().validate(spec)
        assert ErrorCode.EXAMPLE_VIOLATES_CONSTRAINT in _codes(exc_info.value)

    def test_date_example_iso_passes(self) -> None:
        spec = _spec_with_columns(
            [{"name": "d", "dtype": "date", "examples": ["2024-05-27"]}]
        )
        SemanticValidator().validate(spec)


# =============================================================================
# Multi-error reporting
# =============================================================================


class TestMultipleErrorsCollected:
    def test_multiple_distinct_failures_all_reported(self) -> None:
        spec = _spec_with_columns(
            [
                # 1. self reference
                {"name": "a", "dtype": "integer", "references": "a"},
                # 2. monotonic on string
                {"name": "b", "dtype": "string", "monotonic": "increasing"},
                # 3. example violates constraint
                {
                    "name": "c",
                    "dtype": "integer",
                    "min_value": 0,
                    "max_value": 10,
                    "examples": [100],
                },
            ]
        )
        with pytest.raises(VDGValidationError) as exc_info:
            SemanticValidator().validate(spec)
        codes = _codes(exc_info.value)
        # All three failure categories must be present.
        assert ErrorCode.REFERENCE_CYCLE in codes
        assert ErrorCode.MONOTONIC_NOT_APPLICABLE in codes
        assert ErrorCode.EXAMPLE_VIOLATES_CONSTRAINT in codes
