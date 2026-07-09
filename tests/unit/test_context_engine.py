"""Unit tests for engine/context_engine.py, engine/llm_client.py, and
engine/language_filter.py.

Covers:
- ContextEngine routing: rule/llm/hybrid mode dispatch
- Batch pre-generation: correct batch splitting (batch_size=200)
- Cache integration: hits avoid LLM calls; misses trigger batch call
- LLM fallback: failure → rule-based fallback + llm.fallback audit event
- FR-008: same seed + same spec → same output (deterministic replay via cache)
- FR-012: language detection and unicode script filter
- VDG-E209 consistency: references + llm/hybrid still blocked before routing
- Streaming integration: generate_rows with context_engine parameter
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from vdg.engine.cache import CacheStats, LLMValueCache, make_cache_key
from vdg.engine.context_engine import ContextEngine
from vdg.engine.language_filter import check_unicode_script, detect_language
from vdg.engine.llm_client import LLMClientProtocol, MockLLMClient
from vdg.errors import ErrorCode, LLMError
from vdg.errors import ValidationError as VDGValidationError
from vdg.observability.audit import AuditLogger
from vdg.schemas.column_spec import ColumnSpec
from vdg.schemas.input_spec import InputSpec
from vdg.streaming.generator import generate_rows
from vdg.validators.pii_filter import PIIFilter, PIIPolicy
from vdg.validators.semantic_validator import SemanticValidator

pytestmark = pytest.mark.unit


# ---------------------------------------------------------------------------
# Test helpers
# ---------------------------------------------------------------------------


class _FailingLLMClient:
    """Always raises — used to test the fallback path."""

    def generate_batch(self, prompt: str, n: int, *, timeout_s: float = 30.0) -> list[str]:
        raise LLMError("forced failure", code=ErrorCode.LLM_CALL_FAILED)


class _CountingLLMClient:
    """Records call count and batch sizes — used to verify batching."""

    def __init__(self) -> None:
        self.calls: list[int] = []  # list of n values per call

    def generate_batch(self, prompt: str, n: int, *, timeout_s: float = 30.0) -> list[str]:
        self.calls.append(n)
        from vdg.engine.cache import stub_generate_value
        return [
            stub_generate_value(column_name="__counting__", llm_hint=None, seed=i, row_index=i)
            for i in range(n)
        ]


def _make_engine(
    tmp_path: Path,
    *,
    llm_client: LLMClientProtocol | None = None,
    batch_size: int = 200,
    output_policy: PIIPolicy = PIIPolicy.MASK,
    audit_dest: str | None = None,
) -> ContextEngine:
    cache = LLMValueCache(cache_dir=tmp_path / "cache")
    pii = PIIFilter(output_policy=output_policy)
    audit_file = str(tmp_path / "audit.jsonl") if audit_dest is None else audit_dest
    audit = AuditLogger(destination=audit_file)
    return ContextEngine(
        cache=cache,
        pii_filter=pii,
        audit_logger=audit,
        llm_client=llm_client or MockLLMClient(),
        batch_size=batch_size,
    )


def _make_llm_col(
    name: str = "title",
    mode: str = "llm",
    hint: str = "Korean product name",
) -> ColumnSpec:
    return ColumnSpec(name=name, dtype="string", generation_mode=mode, llm_hint=hint)


def _minimal_spec(
    *,
    col: ColumnSpec | None = None,
    row_count: int = 5,
    seed: int = 42,
    extra_cols: list[ColumnSpec] | None = None,
) -> InputSpec:
    col = col or _make_llm_col()
    columns = [col] + (extra_cols or [])
    return InputSpec(
        purpose="test",
        usage="test",
        column_count=len(columns),
        column_definitions=columns,
        data_context="Korean retail context 2024",
        row_count=row_count,
        seed=seed,
    )


def _read_audit_events(audit_path: Path) -> list[dict[str, Any]]:
    lines = audit_path.read_text(encoding="utf-8").strip().splitlines()
    return [json.loads(line) for line in lines if line]


# ---------------------------------------------------------------------------
# MockLLMClient
# ---------------------------------------------------------------------------


class TestMockLLMClient:
    def test_returns_n_values(self) -> None:
        client = MockLLMClient()
        result = client.generate_batch("test prompt", 5)
        assert len(result) == 5

    def test_all_strings(self) -> None:
        client = MockLLMClient()
        result = client.generate_batch("prompt", 3)
        assert all(isinstance(v, str) for v in result)

    def test_deterministic_on_same_prompt(self) -> None:
        client = MockLLMClient()
        r1 = client.generate_batch("same prompt", 4)
        r2 = client.generate_batch("same prompt", 4)
        assert r1 == r2

    def test_different_prompts_differ(self) -> None:
        client = MockLLMClient()
        r1 = client.generate_batch("prompt A", 3)
        r2 = client.generate_batch("prompt B", 3)
        # prompts differ → seeds differ → at least one value differs
        assert r1 != r2

    def test_satisfies_protocol(self) -> None:
        assert isinstance(MockLLMClient(), LLMClientProtocol)


# ---------------------------------------------------------------------------
# ContextEngine routing
# ---------------------------------------------------------------------------


class TestContextEnginePreGenerateColumn:
    def test_returns_dict_with_correct_row_count(self, tmp_path: Path) -> None:
        engine = _make_engine(tmp_path)
        col = _make_llm_col()
        result = engine.pre_generate_column(col, 10, base_seed=42, data_context="ctx")
        assert len(result) == 10
        assert set(result.keys()) == set(range(10))

    def test_all_values_are_strings(self, tmp_path: Path) -> None:
        engine = _make_engine(tmp_path)
        col = _make_llm_col()
        result = engine.pre_generate_column(col, 5, base_seed=42, data_context="ctx")
        assert all(isinstance(v, str) for v in result.values())

    def test_hybrid_mode_also_pre_generates(self, tmp_path: Path) -> None:
        engine = _make_engine(tmp_path)
        col = _make_llm_col(mode="hybrid")
        result = engine.pre_generate_column(col, 3, base_seed=42, data_context="ctx")
        assert len(result) == 3


# ---------------------------------------------------------------------------
# Batch splitting
# ---------------------------------------------------------------------------


class TestBatchSplitting:
    def test_single_batch_when_rows_le_batch_size(self, tmp_path: Path) -> None:
        client = _CountingLLMClient()
        engine = _make_engine(tmp_path, llm_client=client, batch_size=200)
        col = _make_llm_col()
        engine.pre_generate_column(col, 150, base_seed=42, data_context="ctx")
        # 150 misses → 1 call of size 150
        assert len(client.calls) == 1
        assert client.calls[0] == 150

    def test_multiple_batches_when_rows_exceed_batch_size(self, tmp_path: Path) -> None:
        client = _CountingLLMClient()
        engine = _make_engine(tmp_path, llm_client=client, batch_size=200)
        col = _make_llm_col()
        engine.pre_generate_column(col, 450, base_seed=42, data_context="ctx")
        # 450 misses → 3 calls: 200 + 200 + 50
        assert len(client.calls) == 3
        assert sorted(client.calls) == [50, 200, 200]

    def test_recommended_batch_size_200_splits_1000_rows_correctly(
        self, tmp_path: Path
    ) -> None:
        client = _CountingLLMClient()
        engine = _make_engine(tmp_path, llm_client=client, batch_size=200)
        col = _make_llm_col()
        engine.pre_generate_column(col, 1000, base_seed=0, data_context="ctx")
        assert len(client.calls) == 5
        assert all(n == 200 for n in client.calls)


# ---------------------------------------------------------------------------
# Cache integration
# ---------------------------------------------------------------------------


class TestCacheIntegration:
    def test_second_run_is_all_cache_hits(self, tmp_path: Path) -> None:
        client = _CountingLLMClient()
        engine = _make_engine(tmp_path, llm_client=client, batch_size=200)
        col = _make_llm_col()
        ctx = "test context"

        # First run: all misses
        engine.pre_generate_column(col, 10, base_seed=42, data_context=ctx)
        calls_after_first = list(client.calls)

        # Re-create engine with same cache dir and same client
        # (simulates a second run re-using the on-disk cache)
        engine2 = ContextEngine(
            cache=LLMValueCache(cache_dir=tmp_path / "cache"),
            pii_filter=PIIFilter(),
            audit_logger=AuditLogger(destination="stderr"),
            llm_client=client,
            batch_size=200,
        )
        engine2.pre_generate_column(col, 10, base_seed=42, data_context=ctx)

        # No new LLM calls — everything served from cache
        assert client.calls == calls_after_first

    def test_cache_hit_counter_increments_on_second_run(self, tmp_path: Path) -> None:
        col = _make_llm_col()
        cache = LLMValueCache(cache_dir=tmp_path / "cache")
        ctx = "test context"

        def _make(c):
            return ContextEngine(
                cache=c,
                pii_filter=PIIFilter(),
                audit_logger=AuditLogger(destination="stderr"),
                llm_client=MockLLMClient(),
                batch_size=200,
            )

        eng1 = _make(cache)
        eng1.pre_generate_column(col, 5, base_seed=42, data_context=ctx)

        eng2 = _make(cache)
        eng2.pre_generate_column(col, 5, base_seed=42, data_context=ctx)

        assert cache.stats.hits == 5
        assert cache.stats.misses == 5  # first run: 5 misses


# ---------------------------------------------------------------------------
# LLM fallback
# ---------------------------------------------------------------------------


class TestLLMFallback:
    def test_fallback_returns_values_for_all_rows(self, tmp_path: Path) -> None:
        engine = _make_engine(tmp_path, llm_client=_FailingLLMClient())
        col = _make_llm_col()
        result = engine.pre_generate_column(col, 5, base_seed=42, data_context="ctx")
        assert len(result) == 5
        assert all(isinstance(v, str) for v in result.values())

    def test_fallback_emits_llm_fallback_audit_event(self, tmp_path: Path) -> None:
        audit_path = tmp_path / "audit.jsonl"
        engine = _make_engine(
            tmp_path, llm_client=_FailingLLMClient(), audit_dest=str(audit_path)
        )
        col = _make_llm_col()
        engine.pre_generate_column(col, 3, base_seed=42, data_context="ctx")

        events = _read_audit_events(audit_path)
        fallback_events = [e for e in events if e["event"] == "llm.fallback"]
        assert len(fallback_events) >= 1

    def test_fallback_event_has_correct_column_name(self, tmp_path: Path) -> None:
        audit_path = tmp_path / "audit.jsonl"
        engine = _make_engine(
            tmp_path, llm_client=_FailingLLMClient(), audit_dest=str(audit_path)
        )
        col = _make_llm_col(name="product_name")
        engine.pre_generate_column(col, 3, base_seed=42, data_context="ctx")

        events = _read_audit_events(audit_path)
        fallback = [e for e in events if e["event"] == "llm.fallback"]
        assert fallback
        assert fallback[0]["column"] == "product_name"

    def test_fallback_event_has_error_type(self, tmp_path: Path) -> None:
        audit_path = tmp_path / "audit.jsonl"
        engine = _make_engine(
            tmp_path, llm_client=_FailingLLMClient(), audit_dest=str(audit_path)
        )
        col = _make_llm_col()
        engine.pre_generate_column(col, 3, base_seed=42, data_context="ctx")

        events = _read_audit_events(audit_path)
        fallback = [e for e in events if e["event"] == "llm.fallback"]
        assert fallback
        assert "error_type" in fallback[0]


# ---------------------------------------------------------------------------
# FR-008 determinism regression test
# ---------------------------------------------------------------------------


class TestFR008Determinism:
    def test_same_seed_same_output_via_cache(self, tmp_path: Path) -> None:
        """FR-008: two runs with identical seed produce identical LLM column values."""
        col = _make_llm_col()
        ctx = "Korean retail 2024"
        cache_dir = tmp_path / "cache"

        def _run_once() -> dict[int, str]:
            cache = LLMValueCache(cache_dir=cache_dir)
            eng = ContextEngine(
                cache=cache,
                pii_filter=PIIFilter(),
                audit_logger=AuditLogger(destination="stderr"),
                llm_client=MockLLMClient(),
            )
            result = eng.pre_generate_column(col, 10, base_seed=42, data_context=ctx)
            cache.close()
            return result

        run1 = _run_once()
        run2 = _run_once()  # second run: all cache hits
        assert run1 == run2

    def test_different_seed_different_cache_keys(self, tmp_path: Path) -> None:
        """Different seeds produce different cache keys → independent cache entries.

        Note: mock LLM output is prompt-hash-based and does not vary with row_seed.
        In production (real LLM), different seeds lead to independently generated
        values because the LLM responds to context, not to seed values.  The
        determinism invariant (FR-008) is preserved by the cache: once stored,
        each (column, seed) entry is always retrieved from cache.
        """
        col = _make_llm_col()
        ctx = "Korean retail 2024"

        # The cache key embeds seed → different run seeds → different cache entries.
        key_row0_seed42 = make_cache_key(
            column_name=col.name,
            dtype=col.dtype.value,
            llm_hint=col.llm_hint,
            data_context=ctx,
            seed=42,  # base_seed=42, row_idx=0 → row_seed=42
        )
        key_row0_seed99 = make_cache_key(
            column_name=col.name,
            dtype=col.dtype.value,
            llm_hint=col.llm_hint,
            data_context=ctx,
            seed=99,  # base_seed=99, row_idx=0 → row_seed=99
        )
        assert key_row0_seed42 != key_row0_seed99

        # Both runs complete successfully and produce independent cache entries.
        engine = _make_engine(tmp_path)
        run_42 = engine.pre_generate_column(col, 5, base_seed=42, data_context=ctx)
        run_99 = engine.pre_generate_column(col, 5, base_seed=99, data_context=ctx)
        assert len(run_42) == 5
        assert len(run_99) == 5


# ---------------------------------------------------------------------------
# Language detection (FR-012)
# ---------------------------------------------------------------------------


class TestLanguageDetection:
    def test_detect_korean_from_context(self) -> None:
        assert detect_language(data_context="Korean B2C retail", llm_hint=None) == "ko"

    def test_detect_korean_from_hint(self) -> None:
        assert detect_language(data_context="product data", llm_hint="한국어 상품명") == "ko"

    def test_detect_english_from_context(self) -> None:
        assert detect_language(data_context="English news headlines", llm_hint=None) == "en"

    def test_detect_english_from_hint(self) -> None:
        assert detect_language(data_context="generic", llm_hint="English product title") == "en"

    def test_detect_japanese_from_hint(self) -> None:
        assert detect_language(data_context="news", llm_hint="Japanese news headline") == "ja"

    def test_explicit_lang_marker_wins(self) -> None:
        # Explicit ``lang: en`` overrides keyword "Korean"
        assert detect_language(
            data_context="Korean market", llm_hint="lang: en"
        ) == "en"

    def test_default_is_korean(self) -> None:
        assert detect_language(data_context="generic data", llm_hint=None) == "ko"


# ---------------------------------------------------------------------------
# Unicode script filter (FR-012 placeholder)
# ---------------------------------------------------------------------------


class TestUnicodeScriptFilter:
    def test_pure_ascii_passes_english(self) -> None:
        assert check_unicode_script("hello world", "en") is True

    def test_mixed_script_fails_english(self) -> None:
        assert check_unicode_script("hello 안녕", "en") is False

    def test_hangul_passes_korean(self) -> None:
        assert check_unicode_script("가각갂", "ko") is True

    def test_ascii_in_korean_text_passes(self) -> None:
        # ASCII is always in the allowed set for "ko"
        assert check_unicode_script("제품 ABC-123", "ko") is True

    def test_latin_in_japanese_text_passes(self) -> None:
        # ASCII allowed for "ja" too
        assert check_unicode_script("あいう test", "ja") is True

    def test_empty_string_passes(self) -> None:
        assert check_unicode_script("", "ko") is True

    def test_stub_values_pass_all_langs(self) -> None:
        from vdg.engine.cache import stub_generate_value
        val = stub_generate_value(column_name="x", llm_hint=None, seed=1)
        # Stub values are pure ASCII, pass any language filter
        assert check_unicode_script(val, "ko") is True
        assert check_unicode_script(val, "en") is True
        assert check_unicode_script(val, "ja") is True


# ---------------------------------------------------------------------------
# VDG-E209 consistency (routing must not bypass constraint)
# ---------------------------------------------------------------------------


class TestVDGE209Consistency:
    def test_references_plus_llm_rejected_by_semantic_validator(self) -> None:
        """VDG-E209 must fire at validation before ContextEngine is ever called."""
        spec = InputSpec(
            purpose="test",
            usage="test",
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
                    references="region",  # forbidden combination
                ),
            ],
            data_context="test context",
            row_count=10,
        )
        with pytest.raises(VDGValidationError) as exc_info:
            SemanticValidator().validate(spec)
        assert ErrorCode.GENERATION_MODE_REFERENCE_CONFLICT.value in str(exc_info.value)

    def test_llm_column_without_references_passes_validator(self) -> None:
        spec = InputSpec(
            purpose="test",
            usage="test",
            column_count=1,
            column_definitions=[
                ColumnSpec(
                    name="title",
                    dtype="string",
                    generation_mode="llm",
                    llm_hint="product title",
                )
            ],
            data_context="retail context",
            row_count=5,
        )
        # Should not raise
        SemanticValidator().validate(spec)

    def test_context_engine_generates_valid_llm_column(self, tmp_path: Path) -> None:
        """After validation passes, ContextEngine pre-generates without error."""
        col = ColumnSpec(
            name="title", dtype="string", generation_mode="llm", llm_hint="product title"
        )
        engine = _make_engine(tmp_path)
        result = engine.pre_generate_column(col, 5, base_seed=42, data_context="retail")
        assert len(result) == 5


# ---------------------------------------------------------------------------
# Streaming integration: generate_rows with context_engine
# ---------------------------------------------------------------------------


class TestStreamingIntegration:
    def test_llm_column_present_in_all_rows(self, tmp_path: Path) -> None:
        spec = _minimal_spec(row_count=10)
        engine = _make_engine(tmp_path)
        rows = list(generate_rows(spec, spec.seed, context_engine=engine))
        assert len(rows) == 10
        for row in rows:
            assert "title" in row
            assert row["title"] is not None

    def test_rule_column_unaffected_by_llm_engine(self, tmp_path: Path) -> None:
        llm_col = _make_llm_col(name="desc")
        rule_col = ColumnSpec(name="amount", dtype="integer", min_value=1, max_value=100)
        spec = _minimal_spec(col=llm_col, extra_cols=[rule_col], row_count=10)
        engine = _make_engine(tmp_path)

        rows = list(generate_rows(spec, spec.seed, context_engine=engine))
        for row in rows:
            assert isinstance(row["amount"], int)
            assert 1 <= row["amount"] <= 100

    def test_without_context_engine_llm_col_falls_back_to_rule(self) -> None:
        spec = _minimal_spec(row_count=5)
        # No context_engine → LLM column handled by _generate_value (returns ASCII string)
        rows = list(generate_rows(spec, spec.seed))
        assert len(rows) == 5
        for row in rows:
            assert "title" in row  # column exists but via rule-based string generation

    def test_determinism_with_context_engine(self, tmp_path: Path) -> None:
        """Same seed + context_engine → same rows (FR-008)."""
        spec = _minimal_spec(row_count=5)
        engine = _make_engine(tmp_path)

        rows1 = list(generate_rows(spec, spec.seed, context_engine=engine))
        rows2 = list(generate_rows(spec, spec.seed, context_engine=engine))
        # Second run: all LLM values served from cache → identical
        assert rows1 == rows2

    def test_row_count_matches_spec(self, tmp_path: Path) -> None:
        spec = _minimal_spec(row_count=7)
        engine = _make_engine(tmp_path)
        rows = list(generate_rows(spec, spec.seed, context_engine=engine))
        assert len(rows) == 7

    def test_mixed_mode_spec_generates_all_columns(self, tmp_path: Path) -> None:
        llm_col = _make_llm_col(name="product_name")
        rule_col = ColumnSpec(name="price", dtype="float", min_value=10.0, max_value=1000.0)
        cat_col = ColumnSpec(
            name="category", dtype="categorical", categories=["A", "B", "C"]
        )
        spec = InputSpec(
            purpose="test",
            usage="test",
            column_count=3,
            column_definitions=[llm_col, rule_col, cat_col],
            data_context="Korean retail 2024",
            row_count=5,
            seed=42,
        )
        engine = _make_engine(tmp_path)
        rows = list(generate_rows(spec, spec.seed, context_engine=engine))
        assert len(rows) == 5
        for row in rows:
            assert "product_name" in row
            assert "price" in row
            assert "category" in row
            assert row["category"] in ["A", "B", "C"]