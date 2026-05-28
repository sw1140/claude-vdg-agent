"""Unit tests for vdg.schemas.input_spec — InputSpec model."""

from __future__ import annotations

from copy import deepcopy
from typing import Any

import pytest
from pydantic import ValidationError as PydanticValidationError

from vdg.schemas.input_spec import InputSpec

pytestmark = pytest.mark.unit


class TestInputSpecHappyPath:
    def test_valid_dict_parses(self, valid_input_spec_dict: dict[str, Any]) -> None:
        spec = InputSpec.model_validate(valid_input_spec_dict)
        assert spec.purpose == "SQL model unit testing"
        assert spec.column_count == 2
        assert len(spec.column_definitions) == 2
        assert spec.row_count == 1_000
        assert spec.seed == 42
        assert spec.output_format == "csv"

    def test_optional_fields_default(self, valid_input_spec_dict: dict[str, Any]) -> None:
        d = deepcopy(valid_input_spec_dict)
        d.pop("seed")
        d.pop("output_format")
        spec = InputSpec.model_validate(d)
        assert spec.seed is None
        assert spec.output_format == "csv"
        assert spec.chunk_size is None


class TestInputSpecMissingFields:
    @pytest.mark.parametrize(
        "missing_field",
        ["purpose", "usage", "column_count", "column_definitions", "data_context", "row_count"],
    )
    def test_missing_required_field_rejected(
        self,
        valid_input_spec_dict: dict[str, Any],
        missing_field: str,
    ) -> None:
        d = deepcopy(valid_input_spec_dict)
        d.pop(missing_field)
        with pytest.raises(PydanticValidationError):
            InputSpec.model_validate(d)


class TestInputSpecRangeChecks:
    def test_row_count_zero_rejected(self, valid_input_spec_dict: dict[str, Any]) -> None:
        d = deepcopy(valid_input_spec_dict)
        d["row_count"] = 0
        with pytest.raises(PydanticValidationError):
            InputSpec.model_validate(d)

    def test_negative_row_count_rejected(self, valid_input_spec_dict: dict[str, Any]) -> None:
        d = deepcopy(valid_input_spec_dict)
        d["row_count"] = -1
        with pytest.raises(PydanticValidationError):
            InputSpec.model_validate(d)

    def test_column_count_zero_rejected(self, valid_input_spec_dict: dict[str, Any]) -> None:
        d = deepcopy(valid_input_spec_dict)
        d["column_count"] = 0
        with pytest.raises(PydanticValidationError):
            InputSpec.model_validate(d)

    def test_negative_seed_rejected(self, valid_input_spec_dict: dict[str, Any]) -> None:
        d = deepcopy(valid_input_spec_dict)
        d["seed"] = -1
        with pytest.raises(PydanticValidationError):
            InputSpec.model_validate(d)

    def test_seed_zero_accepted(self, valid_input_spec_dict: dict[str, Any]) -> None:
        d = deepcopy(valid_input_spec_dict)
        d["seed"] = 0
        spec = InputSpec.model_validate(d)
        assert spec.seed == 0


class TestInputSpecOutputFormat:
    def test_invalid_output_format_rejected(self, valid_input_spec_dict: dict[str, Any]) -> None:
        d = deepcopy(valid_input_spec_dict)
        d["output_format"] = "xml"
        with pytest.raises(PydanticValidationError):
            InputSpec.model_validate(d)

    @pytest.mark.parametrize("fmt", ["csv", "markdown"])
    def test_supported_formats(self, valid_input_spec_dict: dict[str, Any], fmt: str) -> None:
        d = deepcopy(valid_input_spec_dict)
        d["output_format"] = fmt
        spec = InputSpec.model_validate(d)
        assert spec.output_format == fmt


class TestInputSpecCrossFieldInvariants:
    def test_column_count_mismatch_rejected(self, valid_input_spec_dict: dict[str, Any]) -> None:
        d = deepcopy(valid_input_spec_dict)
        d["column_count"] = 5  # but definitions still has 2
        with pytest.raises(PydanticValidationError, match="column_count"):
            InputSpec.model_validate(d)

    def test_duplicate_column_names_rejected(self, valid_input_spec_dict: dict[str, Any]) -> None:
        d = deepcopy(valid_input_spec_dict)
        # Force duplicate names.
        d["column_definitions"][1]["name"] = d["column_definitions"][0]["name"]
        with pytest.raises(PydanticValidationError, match="duplicate column"):
            InputSpec.model_validate(d)


class TestInputSpecExtraFields:
    def test_extra_field_rejected(self, valid_input_spec_dict: dict[str, Any]) -> None:
        d = deepcopy(valid_input_spec_dict)
        d["surprise"] = "noop"
        with pytest.raises(PydanticValidationError):
            InputSpec.model_validate(d)
