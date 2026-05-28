"""Schema-level validation (FR-007, Tier 1).

Delegates parsing to the Pydantic models in :mod:`vdg.schemas` and translates
Pydantic's :class:`pydantic.ValidationError` into a VDG :class:`ValidationError`
with stable :class:`~vdg.errors.ErrorCode` values (UX-003).

Pydantic v2 emits one entry per failure in ``exc.errors()`` of the shape::

    {"type": "missing", "loc": ("purpose",), "msg": "Field required", "input": ...}

The mapping below converts the ``type`` string into a :class:`ErrorCode`.
For ``value_error`` / ``assertion_error`` (raised inside our ``@model_validator``
methods) we sniff the message text to classify the semantic intent — this is
why our schema ``raise ValueError`` calls use stable keywords like
``"column_count"``, ``"duplicate column"``, ``"distribution"``.
"""

from __future__ import annotations

from typing import Any

from pydantic import ValidationError as PydanticValidationError

from vdg.errors import ErrorCode, FieldError
from vdg.errors import ValidationError as VDGValidationError
from vdg.schemas.input_spec import InputSpec

# Pydantic v2 ``error_type`` → ``ErrorCode`` table.
# Keep this table flat and explicit; mystery defaults make debugging harder.
_TYPE_TO_CODE: dict[str, ErrorCode] = {
    # Required field missing.
    "missing": ErrorCode.MISSING_REQUIRED_FIELD,
    # Type mismatches (e.g. str supplied for int).
    "string_type": ErrorCode.INVALID_TYPE,
    "int_type": ErrorCode.INVALID_TYPE,
    "float_type": ErrorCode.INVALID_TYPE,
    "bool_type": ErrorCode.INVALID_TYPE,
    "list_type": ErrorCode.INVALID_TYPE,
    "dict_type": ErrorCode.INVALID_TYPE,
    "model_type": ErrorCode.INVALID_TYPE,
    "int_parsing": ErrorCode.INVALID_TYPE,
    "float_parsing": ErrorCode.INVALID_TYPE,
    "bool_parsing": ErrorCode.INVALID_TYPE,
    # Numeric / ordering bounds.
    "greater_than": ErrorCode.VALUE_OUT_OF_RANGE,
    "greater_than_equal": ErrorCode.VALUE_OUT_OF_RANGE,
    "less_than": ErrorCode.VALUE_OUT_OF_RANGE,
    "less_than_equal": ErrorCode.VALUE_OUT_OF_RANGE,
    # String / list length bounds.
    "string_too_short": ErrorCode.INVALID_LENGTH,
    "string_too_long": ErrorCode.INVALID_LENGTH,
    "too_short": ErrorCode.INVALID_LENGTH,
    "too_long": ErrorCode.INVALID_LENGTH,
    # Regex / enum / literal.
    "string_pattern_mismatch": ErrorCode.INVALID_PATTERN,
    "enum": ErrorCode.UNSUPPORTED_COLUMN_TYPE,
    "literal_error": ErrorCode.INVALID_OUTPUT_FORMAT,
    # Extra fields with extra="forbid".
    "extra_forbidden": ErrorCode.EXTRA_FIELD_FORBIDDEN,
}


def _classify_value_error(message: str, loc: tuple[str | int, ...]) -> ErrorCode:
    """Map a ``value_error`` / ``assertion_error`` to a code by message sniffing.

    Our schema-level ``raise ValueError`` calls use stable keywords so this
    sniff is reliable. If you add a new model-validator failure mode,
    add the matching keyword here AND in the corresponding error message.
    """
    lowered = message.lower()

    if "distribution" in lowered:
        return ErrorCode.INVALID_DISTRIBUTION
    if "column_count" in lowered or "column count" in lowered:
        return ErrorCode.COLUMN_COUNT_MISMATCH
    if "duplicate column" in lowered:
        return ErrorCode.DUPLICATE_COLUMN_NAME
    if "min_value" in lowered or "max_value" in lowered:
        return ErrorCode.VALUE_OUT_OF_RANGE
    if "min_length" in lowered or "max_length" in lowered:
        return ErrorCode.INVALID_LENGTH
    if "regex" in lowered or "pattern" in lowered:
        return ErrorCode.INVALID_PATTERN
    if "column name" in lowered:
        return ErrorCode.INVALID_VALUE
    # Path hint: a value_error inside output_format usually means literal/enum.
    if loc and loc[-1] == "output_format":
        return ErrorCode.INVALID_OUTPUT_FORMAT

    return ErrorCode.INVALID_VALUE


def _classify(err: dict[str, Any]) -> ErrorCode:
    """Pick the best :class:`ErrorCode` for one Pydantic error entry."""
    err_type = err.get("type", "")
    message = str(err.get("msg", ""))
    loc = tuple(err.get("loc", ()))

    if err_type in {"value_error", "assertion_error"}:
        return _classify_value_error(message, loc)

    return _TYPE_TO_CODE.get(err_type, ErrorCode.UNKNOWN)


class InputValidator:
    """Layer-1 validator. Raises :class:`vdg.errors.ValidationError` on failure."""

    def validate(self, raw: Any) -> InputSpec:
        """Parse ``raw`` (dict / parsed YAML / JSON) into a validated ``InputSpec``.

        On success returns the model instance. On failure raises a single
        :class:`vdg.errors.ValidationError` whose ``errors`` attribute contains
        one :class:`vdg.errors.FieldError` per Pydantic failure. The exception
        chain is preserved via ``raise ... from exc``.
        """
        try:
            return InputSpec.model_validate(raw)
        except PydanticValidationError as exc:
            field_errors = [
                FieldError(
                    loc=tuple(item["loc"]),
                    code=_classify(item),
                    message=str(item.get("msg", "")),
                )
                for item in exc.errors()
            ]
            primary_code = field_errors[0].code if field_errors else ErrorCode.UNKNOWN
            summary = "; ".join(fe.format() for fe in field_errors) or "validation failed"
            raise VDGValidationError(
                summary, code=primary_code, errors=field_errors
            ) from exc


__all__ = ["InputValidator"]
