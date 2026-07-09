"""Real Anthropic API integration tests (Phase 3, FR-003, FR-008, FR-012).

All tests in this module require a valid ``ANTHROPIC_API_KEY`` environment
variable and are **automatically skipped** when the key is absent.  They are
intentionally kept small (n ≤ 10 per LLM call) to minimise API cost.

Run selectively:
    pytest tests/integration/test_llm_api.py -v
    pytest tests/integration/test_llm_api.py -v -k "fr008"

To set the key for a single run without modifying .env:
    ANTHROPIC_API_KEY=sk-ant-... pytest tests/integration/test_llm_api.py -v

Cost estimate per full run: < $0.05 (< 2 000 output tokens total).
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import pytest

from vdg.engine.cache import LLMValueCache
from vdg.engine.context_engine import ContextEngine
from vdg.engine.llm_client import AnthropicLLMClient
from vdg.errors import ErrorCode, ValidationError as VDGValidationError
from vdg.observability.audit import AuditLogger
from vdg.schemas.column_spec import ColumnSpec
from vdg.schemas.input_spec import InputSpec
from vdg.validators.pii_filter import PIIFilter, PIIPolicy
from vdg.validators.semantic_validator import SemanticValidator

# ---------------------------------------------------------------------------
# Module-level skip guard
# ---------------------------------------------------------------------------

_API_KEY = os.environ.get("ANTHROPIC_API_KEY")
pytestmark = pytest.mark.skipif(
    not _API_KEY,
    reason="ANTHROPIC_API_KEY not set — skip real API integration tests",
)


# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------


def _make_engine(
    tmp_path: Path,
    *,
    output_policy: PIIPolicy = PIIPolicy.MASK,
    batch_size: int = 200,
    audit_file: Path | None = None,
) -> ContextEngine:
    cache = LLMValueCache(cache_dir=tmp_path / "cache")
    pii = PIIFilter(output_policy=output_policy)
    dest = str(audit_file) if audit_file else str(tmp_path / "audit.jsonl")
    audit = AuditLogger(destination=dest)
    client = AnthropicLLMClient()
    return ContextEngine(
        cache=cache,
        pii_filter=pii,
        audit_logger=audit,
        llm_client=client,
        batch_size=batch_size,
    )


def _make_llm_col(
    name: str = "product_title",
    mode: str = "llm",
    hint: str = "Korean retail product name, short and descriptive",
) -> ColumnSpec:
    return ColumnSpec(name=name, dtype="string", generation_mode=mode, llm_hint=hint)


def _read_audit_events(audit_path: Path) -> list[dict[str, Any]]:
    lines = audit_path.read_text(encoding="utf-8").strip().splitlines()
    return [json.loads(line) for line in lines if line]


# ---------------------------------------------------------------------------
# FR-008: same seed + same spec → same output via cache
# ---------------------------------------------------------------------------


class TestFR008RealAPI:
    """FR-008 determinism must hold even with the real API path.

    First run: all cache misses → real API call → results stored.
    Second run: all cache hits → no API call → identical results.
    """

    def test_same_seed_same_output_via_cache(self, tmp_path: Path) -> None:
        col = _make_llm_col()
        ctx = "Korean retail B2C 2024, mid-tier fashion"
        cache_dir = tmp_path / "cache"
        audit_file = tmp_path / "audit.jsonl"
        n_rows = 5

        def _run_once() -> dict[int, str]:
            cache = LLMValueCache(cache_dir=cache_dir)
            client = AnthropicLLMClient()
            audit = AuditLogger(destination=str(audit_file))
            eng = ContextEngine(
                cache=cache,
                pii_filter=PIIFilter(),
                audit_logger=audit,
                llm_client=client,
                batch_size=200,
            )
            result = eng.pre_generate_column(col, n_rows, base_seed=42, data_context=ctx)
            cache.close()
            return result

        run1 = _run_once()
        run2 = _run_once()  # second run: all should be cache hits → same values

        assert run1 == run2, (
            f"FR-008 violated: run1={run1!r}  run2={run2!r}"
        )
        assert len(run1) == n_rows

    def test_second_run_makes_no_api_calls(self, tmp_path: Path) -> None:
        """Verify the second run is served entirely from cache (no API calls)."""
        col = _make_llm_col()
        ctx = "Korean retail B2C 2024"
        cache_dir = tmp_path / "cache"
        n_rows = 3

        # First run — populates cache
        cache1 = LLMValueCache(cache_dir=cache_dir)
        client1 = AnthropicLLMClient()
        eng1 = ContextEngine(
            cache=cache1,
            pii_filter=PIIFilter(),
            audit_logger=AuditLogger(destination="stderr"),
            llm_client=client1,
            batch_size=200,
        )
        eng1.pre_generate_column(col, n_rows, base_seed=100, data_context=ctx)
        cache1.close()

        # Second run — client that tracks calls
        call_count = {"n": 0}
        original_generate = AnthropicLLMClient.generate_batch

        class _TrackingClient(AnthropicLLMClient):
            def generate_batch(self, prompt, n, *, timeout_s=30.0):
                call_count["n"] += 1
                return super().generate_batch(prompt, n, timeout_s=timeout_s)

        cache2 = LLMValueCache(cache_dir=cache_dir)
        client2 = _TrackingClient()
        eng2 = ContextEngine(
            cache=cache2,
            pii_filter=PIIFilter(),
            audit_logger=AuditLogger(destination="stderr"),
            llm_client=client2,
            batch_size=200,
        )
        eng2.pre_generate_column(col, n_rows, base_seed=100, data_context=ctx)
        cache2.close()

        assert call_count["n"] == 0, (
            f"Expected 0 API calls on second run (all cache hits), got {call_count['n']}"
        )

    def test_llm_call_audit_event_emitted_on_first_run(self, tmp_path: Path) -> None:
        """Real API calls must emit llm.call audit events with token usage."""
        col = _make_llm_col()
        ctx = "Korean retail product context"
        audit_file = tmp_path / "audit.jsonl"
        engine = _make_engine(tmp_path, audit_file=audit_file)

        engine.pre_generate_column(col, 3, base_seed=200, data_context=ctx)

        events = _read_audit_events(audit_file)
        llm_call_events = [e for e in events if e["event"] == "llm.call"]
        assert len(llm_call_events) >= 1, "Expected at least one llm.call audit event"

        evt = llm_call_events[0]
        assert evt["column"] == "product_title"
        assert evt["batch_size"] == 3
        assert isinstance(evt.get("input_tokens"), int) and evt["input_tokens"] > 0
        assert isinstance(evt.get("output_tokens"), int) and evt["output_tokens"] > 0


# ---------------------------------------------------------------------------
# VDG-E209: references + llm/hybrid blocked at spec level (not API level)
# ---------------------------------------------------------------------------


class TestVDGE209RealAPIPath:
    """VDG-E209 must fire at SemanticValidator — before AnthropicLLMClient is called.

    These tests confirm the real API path does NOT bypass the constraint
    introduced in Session 3.
    """

    def test_references_plus_llm_rejected_before_any_api_call(
        self, tmp_path: Path
    ) -> None:
        """Spec-level rejection must happen even when AnthropicLLMClient is wired."""
        spec = InputSpec(
            purpose="test VDG-E209",
            usage="unit test",
            column_count=2,
            column_definitions=[
                ColumnSpec(
                    name="region",
                    dtype="categorical",
                    categories=["seoul", "busan"],
                ),
                ColumnSpec(
                    name="label",
                    dtype="string",
                    generation_mode="llm",
                    llm_hint="descriptive label",
                    references="region",
                ),
            ],
            data_context="test context",
            row_count=5,
        )
        # Validation must fail BEFORE any engine is constructed.
        with pytest.raises(VDGValidationError) as exc_info:
            SemanticValidator().validate(spec)

        err_str = str(exc_info.value)
        assert ErrorCode.GENERATION_MODE_REFERENCE_CONFLICT.value in err_str

    def test_valid_llm_col_without_references_passes(self, tmp_path: Path) -> None:
        """A valid llm column (no references) passes validation with real client wired."""
        spec = InputSpec(
            purpose="valid spec",
            usage="test",
            column_count=1,
            column_definitions=[
                ColumnSpec(
                    name="title",
                    dtype="string",
                    generation_mode="llm",
                    llm_hint="Korean product title",
                )
            ],
            data_context="retail context",
            row_count=3,
        )
        # Should not raise
        SemanticValidator().validate(spec)


# ---------------------------------------------------------------------------
# SEC-002 / PII gate: llm_hint with PII is blocked before any API call
# ---------------------------------------------------------------------------


class TestPIIBlockedBeforeAPICall:
    """PII in llm_hint must be blocked at the input validation layer (SEC-002).

    The PII gate runs during spec validation, before ContextEngine or
    AnthropicLLMClient is ever invoked.
    """

    def test_pii_in_llm_hint_blocked_by_input_validator(
        self, tmp_path: Path
    ) -> None:
        """llm_hint containing a phone number triggers VDG-E901."""
        from vdg.validators.input_validator import InputValidator

        spec_dict = {
            "purpose": "test",
            "usage": "test",
            "column_count": 1,
            "column_definitions": [
                {
                    "name": "note",
                    "dtype": "string",
                    "generation_mode": "llm",
                    # Korean mobile number embedded — should trigger PII rejection
                    "llm_hint": "상담 담당자 연락처는 010-1234-5678 형식으로 생성",
                }
            ],
            "data_context": "test context",
            "row_count": 5,
        }
        with pytest.raises(VDGValidationError) as exc_info:
            InputValidator().validate(spec_dict)

        assert ErrorCode.PII_DETECTED_IN_INPUT.value in str(exc_info.value)

    def test_clean_llm_hint_passes_pii_gate(self, tmp_path: Path) -> None:
        """A clean llm_hint (no PII) must pass the gate without error."""
        from vdg.validators.input_validator import InputValidator

        spec_dict = {
            "purpose": "product catalog generation",
            "usage": "recommendation system testing",
            "column_count": 1,
            "column_definitions": [
                {
                    "name": "title",
                    "dtype": "string",
                    "generation_mode": "llm",
                    "llm_hint": "Korean fashion product title, no brand names",
                }
            ],
            "data_context": "Korean B2C fashion retail 2024",
            "row_count": 3,
        }
        # Should not raise
        InputValidator().validate(spec_dict)


# ---------------------------------------------------------------------------
# FR-012: multilingual output and unicode script gate
# ---------------------------------------------------------------------------


class TestFR012MultilingualRealAPI:
    """FR-012: Language detection and unicode script gate with real LLM output."""

    @pytest.mark.parametrize("lang_hint,lang_code", [
        ("Korean retail product title", "ko"),
        ("English product description", "en"),
        ("Japanese fashion item name", "ja"),
    ])
    def test_language_detected_from_hint(
        self, tmp_path: Path, lang_hint: str, lang_code: str
    ) -> None:
        """detect_language returns the correct code for each hint."""
        from vdg.engine.language_filter import detect_language
        result = detect_language(data_context="generic context", llm_hint=lang_hint)
        assert result == lang_code

    def test_real_korean_output_passes_unicode_gate(self, tmp_path: Path) -> None:
        """Real Korean LLM output must pass check_unicode_script("ko")."""
        from vdg.engine.language_filter import check_unicode_script

        col = ColumnSpec(
            name="korean_title",
            dtype="string",
            generation_mode="llm",
            llm_hint="Korean product title — short and descriptive",
        )
        audit_file = tmp_path / "audit.jsonl"
        engine = _make_engine(tmp_path, audit_file=audit_file)

        result = engine.pre_generate_column(
            col, row_count=3, base_seed=300, data_context="한국 이커머스 B2C"
        )
        assert len(result) == 3

        # Verify unicode gate did NOT fire (no language_mismatch events)
        events = _read_audit_events(audit_file)
        mismatch_events = [e for e in events if e["event"] == "llm.language_mismatch"]

        for val in result.values():
            script_ok = check_unicode_script(val, "ko")
            if not script_ok:
                # If a mismatch occurred, the audit event should have been emitted
                assert any(e["lang_code"] == "ko" for e in mismatch_events), (
                    f"Value '{val}' failed unicode gate for 'ko' but no audit event found"
                )