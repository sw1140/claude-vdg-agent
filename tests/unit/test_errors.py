"""Unit tests for vdg.errors — the error code registry and exception classes."""

from __future__ import annotations

import pytest

from vdg.errors import (
    ErrorCode,
    FieldError,
    GenerationError,
    LLMError,
    OutputError,
    SecurityError,
    ValidationError,
    VDGError,
)

pytestmark = pytest.mark.unit


class TestErrorCode:
    def test_core_codes_have_expected_values(self) -> None:
        assert ErrorCode.INVALID_DISTRIBUTION.value == "VDG-E001"
        assert ErrorCode.MISSING_REQUIRED_FIELD.value == "VDG-E002"
        assert ErrorCode.UNSUPPORTED_COLUMN_TYPE.value == "VDG-E003"

    def test_schema_codes_in_e1xx_range(self) -> None:
        for code in [
            ErrorCode.INVALID_TYPE,
            ErrorCode.VALUE_OUT_OF_RANGE,
            ErrorCode.INVALID_LENGTH,
            ErrorCode.INVALID_PATTERN,
            ErrorCode.INVALID_VALUE,
            ErrorCode.DUPLICATE_COLUMN_NAME,
            ErrorCode.COLUMN_COUNT_MISMATCH,
            ErrorCode.INVALID_OUTPUT_FORMAT,
            ErrorCode.EXTRA_FIELD_FORBIDDEN,
        ]:
            assert code.value.startswith("VDG-E1"), code

    def test_semantic_codes_in_e2xx_range(self) -> None:
        for code in [
            ErrorCode.REFERENCE_NOT_FOUND,
            ErrorCode.REFERENCE_CYCLE,
            ErrorCode.REFERENCE_TYPE_MISMATCH,
            ErrorCode.MONOTONIC_NOT_APPLICABLE,
            ErrorCode.MONOTONIC_RANGE_MISSING,
            ErrorCode.EXAMPLE_VIOLATES_CONSTRAINT,
        ]:
            assert code.value.startswith("VDG-E2"), code

    def test_security_codes_in_e9xx_range(self) -> None:
        for code in [
            ErrorCode.PII_DETECTED_IN_INPUT,
            ErrorCode.PII_DETECTED_IN_OUTPUT,
            ErrorCode.SYNTHETIC_LABEL_MISSING,
        ]:
            assert code.value.startswith("VDG-E9"), code

    def test_codes_are_unique(self) -> None:
        values = [c.value for c in ErrorCode]
        assert len(values) == len(set(values))


class TestVDGError:
    def test_message_is_prefixed_with_code(self) -> None:
        err = VDGError("something failed", code=ErrorCode.INVALID_TYPE)
        assert str(err) == "[VDG-E101] something failed"
        assert err.code is ErrorCode.INVALID_TYPE
        assert err.raw_message == "something failed"

    def test_default_code_is_unknown(self) -> None:
        err = VDGError("oops")
        assert err.code is ErrorCode.UNKNOWN
        assert "VDG-E999" in str(err)

    def test_subclasses_inherit_code_behavior(self) -> None:
        for cls in [GenerationError, OutputError, LLMError, SecurityError]:
            err = cls("x", code=ErrorCode.INVALID_VALUE)
            assert err.code is ErrorCode.INVALID_VALUE
            assert isinstance(err, VDGError)


class TestFieldError:
    def test_format_renders_dotted_loc(self) -> None:
        fe = FieldError(
            loc=("column_definitions", 0, "name"),
            code=ErrorCode.INVALID_VALUE,
            message="invalid column name",
        )
        assert fe.format() == "[VDG-E105] column_definitions.0.name: invalid column name"
        assert fe.loc_str == "column_definitions.0.name"

    def test_format_handles_root_loc(self) -> None:
        fe = FieldError(loc=(), code=ErrorCode.UNKNOWN, message="root-level failure")
        assert "<root>" in fe.format()


class TestValidationError:
    def test_carries_field_errors(self) -> None:
        fe1 = FieldError(loc=("a",), code=ErrorCode.MISSING_REQUIRED_FIELD, message="missing a")
        fe2 = FieldError(loc=("b",), code=ErrorCode.INVALID_TYPE, message="bad type for b")
        err = ValidationError(
            "summary",
            code=ErrorCode.MISSING_REQUIRED_FIELD,
            errors=[fe1, fe2],
        )
        assert len(err.errors) == 2
        assert err.errors[0] is fe1
        assert err.code is ErrorCode.MISSING_REQUIRED_FIELD

    def test_format_all_renders_each_error(self) -> None:
        fe = FieldError(loc=("x",), code=ErrorCode.INVALID_TYPE, message="bad")
        err = ValidationError("summary", code=ErrorCode.INVALID_TYPE, errors=[fe])
        rendered = err.format_all()
        assert "[VDG-E101]" in rendered
        assert "x" in rendered

    def test_empty_errors_falls_back_to_raw_message(self) -> None:
        err = ValidationError("nothing here", code=ErrorCode.UNKNOWN)
        assert err.format_all() == "[VDG-E999] nothing here"
