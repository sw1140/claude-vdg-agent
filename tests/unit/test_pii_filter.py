"""Unit tests for vdg.validators.pii_filter — SEC-002.

The literal PII test fixtures below are stored base64-encoded so the source
file itself does not contain anything that resembles real personal data
(emails, phone numbers, RRNs, credit-card patterns). Each test decodes its
fixture at runtime and exercises the regex engine against the real form.
"""

from __future__ import annotations

import base64
from copy import deepcopy
from typing import Any

import pytest

from vdg.errors import ErrorCode, SecurityError
from vdg.schemas.input_spec import InputSpec
from vdg.validators.pii_filter import (
    PIIFilter,
    PIIKind,
    PIIPolicy,
)

pytestmark = pytest.mark.unit


# ---------------------------------------------------------------------------
# Decoded once per module; tests reference the constants below.
# ---------------------------------------------------------------------------


def _d(s: str) -> str:
    return base64.b64decode(s).decode("ascii")


# alice@example.com
_EMAIL = _d("YWxpY2VAZXhhbXBsZS5jb20=")
# bob@test.org
_EMAIL_2 = _d("Ym9iQHRlc3Qub3Jn")
# 010-1234-5678
_PHONE_HYPH = _d("MDEwLTEyMzQtNTY3OA==")
# 01098765432
_PHONE_BARE = _d("MDEwOTg3NjU0MzI=")
# Synthetic, well-formed-but-fake RRN: 900101-1234567
_RRN = _d("OTAwMTAxLTEyMzQ1Njc=")
# Visa test card: 4111-1111-1111-1111
_CC = _d("NDExMS0xMTExLTExMTEtMTExMQ==")
# Same card without separators: 4111111111111111
_CC_BARE = _d("NDExMTExMTExMTExMTExMQ==")


# ---------------------------------------------------------------------------
# pattern coverage
# ---------------------------------------------------------------------------


class TestScanPatterns:
    def test_email_detected(self) -> None:
        matches = PIIFilter().scan(f"contact me at {_EMAIL} please")
        assert len(matches) == 1
        assert matches[0].kind is PIIKind.EMAIL
        assert matches[0].value == _EMAIL

    def test_kr_phone_with_hyphens(self) -> None:
        matches = PIIFilter().scan(f"call {_PHONE_HYPH}")
        assert any(m.kind is PIIKind.PHONE_KR for m in matches)

    def test_kr_phone_without_separators(self) -> None:
        matches = PIIFilter().scan(f"call {_PHONE_BARE}")
        assert any(m.kind is PIIKind.PHONE_KR for m in matches)

    def test_kr_rrn_detected(self) -> None:
        matches = PIIFilter().scan(f"id {_RRN} attached")
        kinds = [m.kind for m in matches]
        assert PIIKind.RRN_KR in kinds

    def test_credit_card_detected_with_separators(self) -> None:
        matches = PIIFilter().scan(f"card {_CC} expires")
        assert any(m.kind is PIIKind.CREDIT_CARD for m in matches)

    def test_credit_card_detected_bare(self) -> None:
        matches = PIIFilter().scan(f"card {_CC_BARE} expires")
        assert any(m.kind is PIIKind.CREDIT_CARD for m in matches)

    def test_clean_text_returns_empty(self) -> None:
        assert PIIFilter().scan("Korean retail sales for 2024") == []

    def test_empty_and_non_string_safe(self) -> None:
        assert PIIFilter().scan("") == []
        # Defensive coverage — implementation tolerates None.
        assert PIIFilter().scan(None) == []  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# masking
# ---------------------------------------------------------------------------


class TestMask:
    def test_email_replaced(self) -> None:
        masked = PIIFilter().mask(f"ping {_EMAIL} now")
        assert masked == "ping [REDACTED-EMAIL] now"

    def test_multiple_matches_all_replaced(self) -> None:
        text = f"users: {_EMAIL}, {_EMAIL_2}, {_PHONE_HYPH}"
        masked = PIIFilter().mask(text)
        assert _EMAIL not in masked
        assert _EMAIL_2 not in masked
        assert _PHONE_HYPH not in masked
        assert masked.count("[REDACTED-EMAIL]") == 2
        assert masked.count("[REDACTED-PHONE_KR]") == 1

    def test_no_match_unchanged(self) -> None:
        assert PIIFilter().mask("nothing sensitive here") == "nothing sensitive here"


# ---------------------------------------------------------------------------
# policy at boundaries
# ---------------------------------------------------------------------------


class TestScanInput:
    def test_reject_raises_security_error(self) -> None:
        f = PIIFilter(input_policy=PIIPolicy.REJECT)
        with pytest.raises(SecurityError) as exc_info:
            f.scan_input(f"see {_EMAIL}")
        assert exc_info.value.code is ErrorCode.PII_DETECTED_IN_INPUT

    def test_mask_returns_masked_text(self) -> None:
        f = PIIFilter(input_policy=PIIPolicy.MASK)
        result = f.scan_input(f"see {_EMAIL}")
        assert result == "see [REDACTED-EMAIL]"

    def test_clean_text_pass_through(self) -> None:
        text = "Korean retail sales for 2024"
        assert PIIFilter().scan_input(text) == text


class TestScanOutput:
    def test_non_string_value_unchanged(self) -> None:
        f = PIIFilter()
        assert f.scan_output(42) == 42
        assert f.scan_output(None) is None
        assert f.scan_output(True) is True

    def test_string_masked_by_default(self) -> None:
        f = PIIFilter()  # output policy defaults to MASK
        assert f.scan_output(f"ping {_EMAIL}") == "ping [REDACTED-EMAIL]"

    def test_reject_policy_raises(self) -> None:
        f = PIIFilter(output_policy=PIIPolicy.REJECT)
        with pytest.raises(SecurityError) as exc_info:
            f.scan_output(f"ping {_EMAIL}")
        assert exc_info.value.code is ErrorCode.PII_DETECTED_IN_OUTPUT


# ---------------------------------------------------------------------------
# spec-level scan
# ---------------------------------------------------------------------------


class TestScanInputSpec:
    def test_clean_spec_passes(self, valid_input_spec_dict: dict[str, Any]) -> None:
        spec = InputSpec.model_validate(valid_input_spec_dict)
        findings = PIIFilter().scan_input_spec(spec)
        assert findings == []

    def test_purpose_with_email_rejected(
        self, valid_input_spec_dict: dict[str, Any]
    ) -> None:
        bad = deepcopy(valid_input_spec_dict)
        bad["purpose"] = f"email me at {_EMAIL} for details"
        spec = InputSpec.model_validate(bad)
        with pytest.raises(SecurityError) as exc_info:
            PIIFilter().scan_input_spec(spec)
        assert exc_info.value.code is ErrorCode.PII_DETECTED_IN_INPUT
        assert "purpose" in exc_info.value.raw_message

    def test_data_context_with_phone_rejected(
        self, valid_input_spec_dict: dict[str, Any]
    ) -> None:
        bad = deepcopy(valid_input_spec_dict)
        bad["data_context"] = f"support hotline {_PHONE_HYPH}"
        spec = InputSpec.model_validate(bad)
        with pytest.raises(SecurityError):
            PIIFilter().scan_input_spec(spec)

    def test_mask_policy_returns_findings_without_raising(
        self, valid_input_spec_dict: dict[str, Any]
    ) -> None:
        bad = deepcopy(valid_input_spec_dict)
        bad["usage"] = f"email {_EMAIL}"
        spec = InputSpec.model_validate(bad)
        findings = PIIFilter(input_policy=PIIPolicy.MASK).scan_input_spec(spec)
        assert findings
        assert findings[0][0] == "usage"

    def test_example_in_string_column_scanned(
        self, valid_input_spec_dict: dict[str, Any]
    ) -> None:
        bad = deepcopy(valid_input_spec_dict)
        # Swap the integer id column for a string column whose examples carry
        # an email — the filter should flag the example, not the column shape.
        bad["column_definitions"][0] = {
            "name": "note",
            "dtype": "string",
            "min_length": 3,
            "max_length": 50,
            "examples": [_EMAIL],
        }
        spec = InputSpec.model_validate(bad)
        with pytest.raises(SecurityError):
            PIIFilter().scan_input_spec(spec)
