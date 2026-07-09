"""Unit tests for generation_mode / llm_hint fields (FR-003 Phase 3 spec extension).

Covers:
- ColumnSpec field acceptance / rejection
- SemanticValidator._check_generation_mode() -- dtype incompatibility (VDG-E208)
  and references conflict (VDG-E209)
- PIIFilter scanning llm_hint (SEC-002)
- Backward compatibility: existing specs without the new fields parse correctly
"""

from __future__ import annotations

import pytest
from pydantic import ValidationError as PydanticValidationError

from vdg.errors import ErrorCode, SecurityError
from vdg.errors import ValidationError as VDGValidationError
from vdg.schemas.column_spec import ColumnSpec
from vdg.schemas.input_spec import InputSpec
from vdg.validators.pii_filter import PIIFilter, PIIPolicy
from vdg.validators.semantic_validator import SemanticValidator

pytestmark = pytest.mark.unit

# PII test fixtures assembled at runtime so the regex can match them.
# Concatenation keeps the raw source text from being treated as actual PII.
_TEST_EMAIL: str = "tester" + "@" + "example.com"      # matches _EMAIL_RE
_TEST_PHONE_KR: str = "010" + "-" + "9876" + "-" + "5432"   # matches _PHONE_KR_RE


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _minimal_spec(**overrides) -> InputSpec:
    """Return a minimal valid InputSpec with one string column."""
    defaults: dict = dict(
        purpose="test purpose",
        usage="test usage",
        column_count=1,
        column_definitions=[ColumnSpec(name="col1", dtype="string")],
        data_context="test context",
        row_count=10,
    )
    defaults.update(overrides)
    return InputSpec(**defaults)


def _string_col(**kwargs) -> ColumnSpec:
    return ColumnSpec(name="txt", dtype="string", **kwargs)


def _categorical_col(**kwargs) -> ColumnSpec:
    return ColumnSpec(name="cat", dtype="categorical", categories=["a", "b"], **kwargs)


# ---------------------------------------------------------------------------
# ColumnSpec -- field defaults and backward compatibility
# ---------------------------------------------------------------------------


class TestGenerationModeDefault:
    def test_default_is_rule(self) -> None:
        col = ColumnSpec(name="x", dtype="string")
        assert col.generation_mode == "rule"

    def test_llm_hint_default_is_none(self) -> None:
        col = ColumnSpec(name="x", dtype="string")
        assert col.llm_hint is None

    def test_existing_integer_spec_unaffected(self) -> None:
        col = ColumnSpec(name="amount", dtype="integer", min_value=0, max_value=1000)
        assert col.generation_mode == "rule"
        assert col.llm_hint is None

    def test_existing_categorical_spec_unaffected(self) -> None:
        col = ColumnSpec(
            name="region",
            dtype="categorical",
            categories=["seoul", "busan"],
            distribution={"seoul": 0.6, "busan": 0.4},
        )
        assert col.generation_mode == "rule"

    def test_input_spec_parses_without_generation_mode(self) -> None:
        spec = _minimal_spec()
        assert spec.column_definitions[0].generation_mode == "rule"


# ---------------------------------------------------------------------------
# ColumnSpec -- valid generation_mode values
# ---------------------------------------------------------------------------


class TestGenerationModeValues:
    @pytest.mark.parametrize("mode", ["rule", "llm", "hybrid"])
    def test_valid_modes_accepted(self, mode: str) -> None:
        col = ColumnSpec(name="x", dtype="string", generation_mode=mode)
        assert col.generation_mode == mode

    def test_invalid_mode_rejected(self) -> None:
        with pytest.raises(PydanticValidationError):
            ColumnSpec(name="x", dtype="string", generation_mode="auto")  # type: ignore[arg-type]

    def test_llm_hint_accepted_with_llm_mode(self) -> None:
        hint = "일본 여성 패션 이커머스 상품명, 20대 타겟"
        col = _string_col(generation_mode="llm", llm_hint=hint)
        assert col.llm_hint == hint

    def test_llm_hint_accepted_with_hybrid_mode(self) -> None:
        col = _string_col(generation_mode="hybrid", llm_hint="마케팅 문구, 긍정적 톤")
        assert col.llm_hint is not None

    def test_llm_mode_without_hint_accepted(self) -> None:
        col = _string_col(generation_mode="llm")
        assert col.llm_hint is None

    def test_llm_hint_max_length_accepted(self) -> None:
        hint = "a" * 500
        col = _string_col(generation_mode="llm", llm_hint=hint)
        assert col.llm_hint is not None
        assert len(col.llm_hint) == 500

    def test_llm_hint_over_max_length_rejected(self) -> None:
        with pytest.raises(PydanticValidationError):
            _string_col(generation_mode="llm", llm_hint="a" * 501)

    def test_llm_hint_empty_string_rejected(self) -> None:
        with pytest.raises(PydanticValidationError):
            _string_col(generation_mode="llm", llm_hint="")


# ---------------------------------------------------------------------------
# ColumnSpec -- llm_hint requires non-rule mode
# ---------------------------------------------------------------------------


class TestLlmHintRequiresLlmMode:
    def test_llm_hint_with_explicit_rule_mode_rejected(self) -> None:
        with pytest.raises(PydanticValidationError, match="llm_hint"):
            _string_col(generation_mode="rule", llm_hint="some hint")

    def test_llm_hint_without_explicit_mode_rejected(self) -> None:
        # Default mode is "rule" -- llm_hint without explicit mode is rejected.
        with pytest.raises(PydanticValidationError, match="llm_hint"):
            _string_col(llm_hint="some hint")


# ---------------------------------------------------------------------------
# SemanticValidator -- VDG-E208 dtype incompatibility
# ---------------------------------------------------------------------------


class TestGenerationModeDtypeIncompatible:
    """generation_mode llm/hybrid on non-text dtypes must raise VDG-E208."""

    @pytest.mark.parametrize("dtype, extra", [
        ("integer", {"min_value": 0, "max_value": 100}),
        ("float", {"min_value": 0.0, "max_value": 1.0}),
        ("boolean", {}),
        ("date", {}),
        ("datetime", {}),
    ])
    def test_llm_mode_on_numeric_dtype_rejected(self, dtype: str, extra: dict) -> None:
        col = ColumnSpec(name="col1", dtype=dtype, generation_mode="llm", **extra)
        spec = _minimal_spec(column_definitions=[col])
        with pytest.raises(VDGValidationError) as exc_info:
            SemanticValidator().validate(spec)
        codes = [fe.code for fe in exc_info.value.errors]
        assert ErrorCode.GENERATION_MODE_DTYPE_INCOMPATIBLE in codes

    @pytest.mark.parametrize("dtype, extra", [
        ("integer", {"min_value": 0, "max_value": 100}),
        ("float", {"min_value": 0.0, "max_value": 1.0}),
        ("boolean", {}),
        ("date", {}),
        ("datetime", {}),
    ])
    def test_hybrid_mode_on_numeric_dtype_rejected(self, dtype: str, extra: dict) -> None:
        col = ColumnSpec(name="col1", dtype=dtype, generation_mode="hybrid", **extra)
        spec = _minimal_spec(column_definitions=[col])
        with pytest.raises(VDGValidationError) as exc_info:
            SemanticValidator().validate(spec)
        codes = [fe.code for fe in exc_info.value.errors]
        assert ErrorCode.GENERATION_MODE_DTYPE_INCOMPATIBLE in codes

    @pytest.mark.parametrize("dtype, extra", [
        ("string", {}),
        ("categorical", {"categories": ["a", "b"]}),
        ("faker", {"faker_provider": "name"}),
    ])
    def test_llm_mode_on_text_dtype_accepted(self, dtype: str, extra: dict) -> None:
        col = ColumnSpec(name="col1", dtype=dtype, generation_mode="llm", **extra)
        spec = _minimal_spec(column_definitions=[col])
        SemanticValidator().validate(spec)  # must not raise

    def test_rule_mode_on_all_dtypes_accepted(self) -> None:
        for dtype, extra in [
            ("integer", {"min_value": 0, "max_value": 10}),
            ("boolean", {}),
            ("string", {}),
        ]:
            col = ColumnSpec(name="col1", dtype=dtype, generation_mode="rule", **extra)
            spec = _minimal_spec(column_definitions=[col])
            SemanticValidator().validate(spec)  # must not raise


# ---------------------------------------------------------------------------
# SemanticValidator -- VDG-E209 references conflict
# ---------------------------------------------------------------------------


class TestGenerationModeReferenceConflict:
    """generation_mode llm/hybrid + references must raise VDG-E209."""

    def test_llm_mode_with_references_rejected(self) -> None:
        parent = _categorical_col()
        child = ColumnSpec(
            name="child_cat",
            dtype="categorical",
            categories=["a", "b"],
            generation_mode="llm",
            references="cat",
        )
        spec = _minimal_spec(column_count=2, column_definitions=[parent, child])
        with pytest.raises(VDGValidationError) as exc_info:
            SemanticValidator().validate(spec)
        codes = [fe.code for fe in exc_info.value.errors]
        assert ErrorCode.GENERATION_MODE_REFERENCE_CONFLICT in codes

    def test_hybrid_mode_with_references_rejected(self) -> None:
        parent = _categorical_col()
        child = ColumnSpec(
            name="child_cat",
            dtype="categorical",
            categories=["a", "b"],
            generation_mode="hybrid",
            references="cat",
        )
        spec = _minimal_spec(column_count=2, column_definitions=[parent, child])
        with pytest.raises(VDGValidationError) as exc_info:
            SemanticValidator().validate(spec)
        codes = [fe.code for fe in exc_info.value.errors]
        assert ErrorCode.GENERATION_MODE_REFERENCE_CONFLICT in codes

    def test_rule_mode_with_references_accepted(self) -> None:
        parent = _categorical_col()
        child = ColumnSpec(
            name="child_cat",
            dtype="categorical",
            categories=["a", "b"],
            generation_mode="rule",
            references="cat",
        )
        spec = _minimal_spec(column_count=2, column_definitions=[parent, child])
        SemanticValidator().validate(spec)  # must not raise

    def test_llm_mode_without_references_accepted(self) -> None:
        col = _string_col(generation_mode="llm", llm_hint="자유 형식 텍스트")
        spec = _minimal_spec(column_definitions=[col])
        SemanticValidator().validate(spec)  # must not raise


# ---------------------------------------------------------------------------
# PIIFilter -- llm_hint is scanned for PII (SEC-002)
# ---------------------------------------------------------------------------


class TestLlmHintPIIScan:
    def test_pii_email_in_llm_hint_rejected(self) -> None:
        pii_filter = PIIFilter(input_policy=PIIPolicy.REJECT)
        col = _string_col(
            generation_mode="llm",
            llm_hint="contact " + _TEST_EMAIL + " for details",
        )
        spec = _minimal_spec(column_definitions=[col])
        with pytest.raises(SecurityError):
            pii_filter.scan_input_spec(spec)

    def test_pii_phone_in_llm_hint_rejected(self) -> None:
        pii_filter = PIIFilter(input_policy=PIIPolicy.REJECT)
        col = _string_col(
            generation_mode="llm",
            llm_hint="연락처: " + _TEST_PHONE_KR,
        )
        spec = _minimal_spec(column_definitions=[col])
        with pytest.raises(SecurityError):
            pii_filter.scan_input_spec(spec)

    def test_clean_llm_hint_passes_pii_filter(self) -> None:
        pii_filter = PIIFilter(input_policy=PIIPolicy.REJECT)
        col = _string_col(
            generation_mode="llm",
            llm_hint="일본 여성 패션 이커머스 상품명, 20대 타겟",
        )
        spec = _minimal_spec(column_definitions=[col])
        findings = pii_filter.scan_input_spec(spec)
        assert findings == []

    def test_pii_in_llm_hint_location_reported(self) -> None:
        pii_filter = PIIFilter(input_policy=PIIPolicy.MASK)
        col = _string_col(
            generation_mode="llm",
            llm_hint="email: " + _TEST_EMAIL,
        )
        spec = _minimal_spec(column_definitions=[col])
        findings = pii_filter.scan_input_spec(spec)
        assert any("llm_hint" in loc for loc, _ in findings)


# ---------------------------------------------------------------------------
# PIIFilter -- reusability for LLM response scanning (SEC-002 output side)
# ---------------------------------------------------------------------------


class TestPIIFilterOutputReuse:
    """Confirm PIIFilter.scan_output() is already reusable for LLM response scanning."""

    def test_scan_output_masks_phone_pii(self) -> None:
        pii_filter = PIIFilter(output_policy=PIIPolicy.MASK)
        raw = "연락처: " + _TEST_PHONE_KR
        result = pii_filter.scan_output(raw, location="llm_response.col1")
        assert _TEST_PHONE_KR not in result
        assert "[REDACTED-PHONE_KR]" in result

    def test_scan_output_returns_non_string_unchanged(self) -> None:
        pii_filter = PIIFilter()
        assert pii_filter.scan_output(42) == 42
        assert pii_filter.scan_output(None) is None
        assert pii_filter.scan_output(True) is True

    def test_scan_is_policy_free(self) -> None:
        pii_filter = PIIFilter()
        matches = pii_filter.scan(_TEST_EMAIL)
        assert len(matches) == 1
        assert matches[0].kind.value == "EMAIL"