"""Unit tests for vdg.validators.input_validator — Pydantic → VDG-Exxx mapping."""

from __future__ import annotations

from copy import deepcopy
from typing import Any

import pytest

from vdg.errors import ErrorCode, ValidationError as VDGValidationError
from vdg.schemas.input_spec import InputSpec
from vdg.validators.input_validator import InputValidator

pytestmark = pytest.mark.unit


def _codes(err: VDGValidationError) -> set[ErrorCode]:
    """Helper: collect all field-level codes from a raised ValidationError."""
    return {fe.code for fe in err.errors}


class TestInputValidatorHappyPath:
    def test_valid_spec_returns_model(self, valid_input_spec_dict: dict[str, Any]) -> None:
        result = InputValidator().validate(valid_input_spec_dict)
        assert isinstance(result, InputSpec)
        assert result.row_count == 1_000


class TestInputValidatorMissingField:
    def test_missing_purpose_maps_to_e002(
        self, valid_input_spec_dict: dict[str, Any]
    ) -> None:
        d = deepcopy(valid_input_spec_dict)
        d.pop("purpose")
        with pytest.raises(VDGValidationError) as exc_info:
            InputValidator().validate(d)
        err = exc_info.value
        assert ErrorCode.MISSING_REQUIRED_FIELD in _codes(err)
        # The summary message must surface the field name and the code.
        assert "VDG-E002" in str(err)
        assert "purpose" in str(err)

    def test_multiple_missing_fields_all_reported(
        self, valid_input_spec_dict: dict[str, Any]
    ) -> None:
        d = deepcopy(valid_input_spec_dict)
        d.pop("purpose")
        d.pop("usage")
        with pytest.raises(VDGValidationError) as exc_info:
            InputValidator().validate(d)
        err = exc_info.value
        # Both should be present as FieldError entries.
        locs = {fe.loc for fe in err.errors}
        assert ("purpose",) in locs
        assert ("usage",) in locs


class TestInputValidatorTypeErrors:
    def test_wrong_type_for_row_count_maps_to_e101(
        self, valid_input_spec_dict: dict[str, Any]
    ) -> None:
        d = deepcopy(valid_input_spec_dict)
        d["row_count"] = "lots"
        with pytest.raises(VDGValidationError) as exc_info:
            InputValidator().validate(d)
        assert ErrorCode.INVALID_TYPE in _codes(exc_info.value)


class TestInputValidatorRangeErrors:
    def test_row_count_zero_maps_to_e102(
        self, valid_input_spec_dict: dict[str, Any]
    ) -> None:
        d = deepcopy(valid_input_spec_dict)
        d["row_count"] = 0
        with pytest.raises(VDGValidationError) as exc_info:
            InputValidator().validate(d)
        assert ErrorCode.VALUE_OUT_OF_RANGE in _codes(exc_info.value)


class TestInputValidatorFormatErrors:
    def test_invalid_output_format_maps_to_e108(
        self, valid_input_spec_dict: dict[str, Any]
    ) -> None:
        d = deepcopy(valid_input_spec_dict)
        d["output_format"] = "xml"
        with pytest.raises(VDGValidationError) as exc_info:
            InputValidator().validate(d)
        assert ErrorCode.INVALID_OUTPUT_FORMAT in _codes(exc_info.value)


class TestInputValidatorEnumErrors:
    def test_unsupported_column_dtype_maps_to_e003(
        self, valid_input_spec_dict: dict[str, Any]
    ) -> None:
        d = deepcopy(valid_input_spec_dict)
        d["column_definitions"][0]["dtype"] = "jsonb"
        with pytest.raises(VDGValidationError) as exc_info:
            InputValidator().validate(d)
        assert ErrorCode.UNSUPPORTED_COLUMN_TYPE in _codes(exc_info.value)


class TestInputValidatorCrossFieldErrors:
    def test_column_count_mismatch_maps_to_e107(
        self, valid_input_spec_dict: dict[str, Any]
    ) -> None:
        d = deepcopy(valid_input_spec_dict)
        d["column_count"] = 5  # but only 2 column definitions
        with pytest.raises(VDGValidationError) as exc_info:
            InputValidator().validate(d)
        assert ErrorCode.COLUMN_COUNT_MISMATCH in _codes(exc_info.value)

    def test_duplicate_column_name_maps_to_e106(
        self, valid_input_spec_dict: dict[str, Any]
    ) -> None:
        d = deepcopy(valid_input_spec_dict)
        d["column_definitions"][1]["name"] = d["column_definitions"][0]["name"]
        with pytest.raises(VDGValidationError) as exc_info:
            InputValidator().validate(d)
        assert ErrorCode.DUPLICATE_COLUMN_NAME in _codes(exc_info.value)

    def test_distribution_sum_invalid_maps_to_e001(
        self, valid_input_spec_dict: dict[str, Any]
    ) -> None:
        d = deepcopy(valid_input_spec_dict)
        # The second column is categorical — break its distribution.
        d["column_definitions"][1]["distribution"] = {"seoul": 0.2, "busan": 0.2}
        with pytest.raises(VDGValidationError) as exc_info:
            InputValidator().validate(d)
        assert ErrorCode.INVALID_DISTRIBUTION in _codes(exc_info.value)


class TestInputValidatorExtraFields:
    def test_extra_field_maps_to_e109(
        self, valid_input_spec_dict: dict[str, Any]
    ) -> None:
        d = deepcopy(valid_input_spec_dict)
        d["unknown_extra"] = 1
        with pytest.raises(VDGValidationError) as exc_info:
            InputValidator().validate(d)
        assert ErrorCode.EXTRA_FIELD_FORBIDDEN in _codes(exc_info.value)


class TestInputValidatorExceptionChain:
    def test_pydantic_error_is_chained(
        self, valid_input_spec_dict: dict[str, Any]
    ) -> None:
        d = deepcopy(valid_input_spec_dict)
        d["row_count"] = 0
        with pytest.raises(VDGValidationError) as exc_info:
            InputValidator().validate(d)
        # Ensure ``raise ... from exc`` chained the original Pydantic error.
        assert exc_info.value.__cause__ is not None
