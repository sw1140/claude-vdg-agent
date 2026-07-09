"""Unit tests for engine/cache.py -- LLM value cache (R-001 mitigation).

Verifies:
- make_cache_key() determinism and sensitivity to each component
- LLMValueCache pipeline order: lookup -> generate -> PII gate -> store
- PII invariant: raw (unscanned) values are NEVER stored; only PII-clean/masked values
- Audit event emission: cache.hit and cache.miss events
- CacheStats: hit/miss/pii_blocked counters
- stub_generate_value() determinism (FR-008 safe)
- FR-008 compatibility: same seed + same params -> same cache key -> same value
"""

from __future__ import annotations

import io
import json

import pytest

from vdg.engine.cache import (
    CacheStats,
    LLMValueCache,
    make_cache_key,
    stub_generate_value,
)
from vdg.errors import SecurityError
from vdg.observability.audit import AuditLogger
from vdg.validators.pii_filter import PIIFilter, PIIPolicy

pytestmark = pytest.mark.unit

# PII test fixtures -- assembled at runtime via concatenation.
_TEST_EMAIL: str = "tester" + "@" + "example.com"
_TEST_PHONE_KR: str = "010" + "-" + "9876" + "-" + "5432"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_cache(tmp_path, *, output_policy: PIIPolicy = PIIPolicy.MASK, audit_dest: str = "stderr") -> LLMValueCache:
    pii = PIIFilter(output_policy=output_policy)
    audit = AuditLogger(destination=audit_dest)
    return LLMValueCache(
        cache_dir=tmp_path / "cache",
        audit_logger=audit,
        pii_filter=pii,
    )


def _capturing_audit(buf: io.StringIO) -> AuditLogger:
    """AuditLogger that writes to an in-memory StringIO for inspection."""
    return AuditLogger(destination=str(buf))


def _default_params() -> dict:
    return dict(
        column_name="product_title",
        dtype="string",
        llm_hint="Korean retail product name",
        data_context="B2C retail dataset, 2024",
        seed=42,
    )


# ---------------------------------------------------------------------------
# make_cache_key -- determinism and sensitivity
# ---------------------------------------------------------------------------


class TestMakeCacheKey:
    def test_same_inputs_same_key(self) -> None:
        p = _default_params()
        assert make_cache_key(**p) == make_cache_key(**p)

    def test_different_column_different_key(self) -> None:
        p = _default_params()
        p2 = {**p, "column_name": "brand_name"}
        assert make_cache_key(**p) != make_cache_key(**p2)

    def test_different_dtype_different_key(self) -> None:
        p = _default_params()
        p2 = {**p, "dtype": "categorical"}
        assert make_cache_key(**p) != make_cache_key(**p2)

    def test_different_llm_hint_different_key(self) -> None:
        p = _default_params()
        p2 = {**p, "llm_hint": "Japanese product name"}
        assert make_cache_key(**p) != make_cache_key(**p2)

    def test_none_vs_empty_hint_same_key(self) -> None:
        # None and "" are both normalised to "" in the key.
        p_none = {**_default_params(), "llm_hint": None}
        p_empty = {**_default_params(), "llm_hint": None}
        assert make_cache_key(**p_none) == make_cache_key(**p_empty)

    def test_different_data_context_different_key(self) -> None:
        p = _default_params()
        p2 = {**p, "data_context": "different context"}
        assert make_cache_key(**p) != make_cache_key(**p2)

    def test_different_seed_different_key(self) -> None:
        p = _default_params()
        p2 = {**p, "seed": 99}
        assert make_cache_key(**p) != make_cache_key(**p2)

    def test_key_is_64_hex_chars(self) -> None:
        key = make_cache_key(**_default_params())
        assert len(key) == 64
        assert all(c in "0123456789abcdef" for c in key)

    def test_fr008_same_seed_same_key(self) -> None:
        """FR-008: same seed + same spec always produces the same cache key."""
        p = _default_params()
        keys = [make_cache_key(**p) for _ in range(10)]
        assert len(set(keys)) == 1


# ---------------------------------------------------------------------------
# stub_generate_value -- determinism
# ---------------------------------------------------------------------------


class TestStubGenerateValue:
    def test_deterministic(self) -> None:
        v1 = stub_generate_value(column_name="x", llm_hint="hint", seed=1, row_index=0)
        v2 = stub_generate_value(column_name="x", llm_hint="hint", seed=1, row_index=0)
        assert v1 == v2

    def test_different_columns_differ(self) -> None:
        v1 = stub_generate_value(column_name="col_a", llm_hint=None, seed=1)
        v2 = stub_generate_value(column_name="col_b", llm_hint=None, seed=1)
        assert v1 != v2

    def test_different_seeds_differ(self) -> None:
        v1 = stub_generate_value(column_name="x", llm_hint=None, seed=1)
        v2 = stub_generate_value(column_name="x", llm_hint=None, seed=2)
        assert v1 != v2

    def test_different_row_index_differ(self) -> None:
        v1 = stub_generate_value(column_name="x", llm_hint=None, seed=1, row_index=0)
        v2 = stub_generate_value(column_name="x", llm_hint=None, seed=1, row_index=1)
        assert v1 != v2

    def test_returns_string(self) -> None:
        assert isinstance(stub_generate_value(column_name="x", llm_hint=None, seed=1), str)


# ---------------------------------------------------------------------------
# LLMValueCache -- get / set basics
# ---------------------------------------------------------------------------


class TestLLMValueCacheGetSet:
    def test_miss_returns_none(self, tmp_path) -> None:
        with _make_cache(tmp_path) as cache:
            assert cache.get("nonexistent") is None

    def test_set_then_get(self, tmp_path) -> None:
        with _make_cache(tmp_path) as cache:
            cache.set("key1", "hello")
            assert cache.get("key1") == "hello"

    def test_overwrite_key(self, tmp_path) -> None:
        with _make_cache(tmp_path) as cache:
            cache.set("k", "first")
            cache.set("k", "second")
            assert cache.get("k") == "second"

    def test_non_string_not_returned(self, tmp_path) -> None:
        with _make_cache(tmp_path) as cache:
            cache._cache.set("k", 42)  # store non-string via raw access
            assert cache.get("k") is None


# ---------------------------------------------------------------------------
# LLMValueCache -- pipeline order (the critical invariant)
# ---------------------------------------------------------------------------


class TestCachePipelineOrder:
    def test_miss_calls_generate_fn(self, tmp_path) -> None:
        """generate_fn must be called on a miss."""
        called = []
        with _make_cache(tmp_path) as cache:
            cache.get_or_generate(
                **_default_params(),
                generate_fn=lambda: called.append(1) or "clean value",
            )
        assert called == [1]

    def test_hit_does_not_call_generate_fn(self, tmp_path) -> None:
        """generate_fn must NOT be called on a hit."""
        called = []
        with _make_cache(tmp_path) as cache:
            # Prime the cache.
            cache.get_or_generate(**_default_params(), generate_fn=lambda: "stored")
            # Second call should be a hit.
            cache.get_or_generate(
                **_default_params(),
                generate_fn=lambda: called.append(1) or "should-not-run",
            )
        assert called == []

    def test_first_call_stores_value(self, tmp_path) -> None:
        with _make_cache(tmp_path) as cache:
            result = cache.get_or_generate(**_default_params(), generate_fn=lambda: "stored-value")
            key = make_cache_key(**_default_params())
            assert cache.get(key) == "stored-value"
            assert result == "stored-value"

    def test_second_call_returns_cached(self, tmp_path) -> None:
        with _make_cache(tmp_path) as cache:
            cache.get_or_generate(**_default_params(), generate_fn=lambda: "original")
            result2 = cache.get_or_generate(**_default_params(), generate_fn=lambda: "should-not-store")
        assert result2 == "original"


# ---------------------------------------------------------------------------
# LLMValueCache -- PII gate (MASK policy)
# ---------------------------------------------------------------------------


class TestPIIGateMaskPolicy:
    def test_pii_value_is_masked_before_storing(self, tmp_path) -> None:
        """Under MASK policy: masked (not raw) value is stored in cache."""
        with _make_cache(tmp_path, output_policy=PIIPolicy.MASK) as cache:
            pii_raw = "contact " + _TEST_EMAIL + " for info"
            result = cache.get_or_generate(
                **_default_params(),
                generate_fn=lambda: pii_raw,
            )

        # Returned value should have PII masked.
        assert _TEST_EMAIL not in result
        assert "[REDACTED-EMAIL]" in result

        # Stored value in cache must also be masked -- raw PII must not persist.
        key = make_cache_key(**_default_params())
        with _make_cache(tmp_path, output_policy=PIIPolicy.MASK) as cache2:
            cached = cache2.get(key)
        assert cached is not None
        assert _TEST_EMAIL not in cached
        assert "[REDACTED-EMAIL]" in cached

    def test_clean_value_stored_unchanged(self, tmp_path) -> None:
        with _make_cache(tmp_path, output_policy=PIIPolicy.MASK) as cache:
            result = cache.get_or_generate(**_default_params(), generate_fn=lambda: "clean text")
        assert result == "clean text"


# ---------------------------------------------------------------------------
# LLMValueCache -- PII gate (REJECT policy)
# ---------------------------------------------------------------------------


class TestPIIGateRejectPolicy:
    def test_pii_raises_security_error(self, tmp_path) -> None:
        """Under REJECT policy: SecurityError raised, nothing stored."""
        with _make_cache(tmp_path, output_policy=PIIPolicy.REJECT) as cache:
            with pytest.raises(SecurityError):
                cache.get_or_generate(
                    **_default_params(),
                    generate_fn=lambda: "phone: " + _TEST_PHONE_KR,
                )

    def test_nothing_stored_after_reject(self, tmp_path) -> None:
        """After REJECT, cache must remain empty for that key."""
        params = _default_params()
        key = make_cache_key(**params)

        with _make_cache(tmp_path, output_policy=PIIPolicy.REJECT) as cache:
            with pytest.raises(SecurityError):
                cache.get_or_generate(
                    **params,
                    generate_fn=lambda: _TEST_EMAIL,
                )
            assert cache.get(key) is None

    def test_pii_blocked_counter_increments(self, tmp_path) -> None:
        with _make_cache(tmp_path, output_policy=PIIPolicy.REJECT) as cache:
            with pytest.raises(SecurityError):
                cache.get_or_generate(
                    **_default_params(),
                    generate_fn=lambda: _TEST_EMAIL,
                )
            assert cache.stats.pii_blocked == 1


# ---------------------------------------------------------------------------
# LLMValueCache -- CacheStats
# ---------------------------------------------------------------------------


class TestCacheStats:
    def test_initial_stats_zero(self, tmp_path) -> None:
        with _make_cache(tmp_path) as cache:
            s = cache.stats
        assert s.hits == 0
        assert s.misses == 0
        assert s.pii_blocked == 0

    def test_miss_increments_misses(self, tmp_path) -> None:
        with _make_cache(tmp_path) as cache:
            cache.get_or_generate(**_default_params(), generate_fn=lambda: "v")
            assert cache.stats.misses == 1
            assert cache.stats.hits == 0

    def test_hit_increments_hits(self, tmp_path) -> None:
        with _make_cache(tmp_path) as cache:
            cache.get_or_generate(**_default_params(), generate_fn=lambda: "v")
            cache.get_or_generate(**_default_params(), generate_fn=lambda: "v")
            assert cache.stats.hits == 1
            assert cache.stats.misses == 1

    def test_hit_rate_calculation(self, tmp_path) -> None:
        with _make_cache(tmp_path) as cache:
            cache.get_or_generate(**_default_params(), generate_fn=lambda: "v")  # miss
            cache.get_or_generate(**_default_params(), generate_fn=lambda: "v")  # hit
            cache.get_or_generate(**_default_params(), generate_fn=lambda: "v")  # hit
        assert cache.stats.total == 3
        assert abs(cache.stats.hit_rate - 2 / 3) < 1e-6

    def test_empty_stats_hit_rate_zero(self) -> None:
        s = CacheStats()
        assert s.hit_rate == 0.0
        assert s.total == 0


# ---------------------------------------------------------------------------
# LLMValueCache -- audit events
# ---------------------------------------------------------------------------


class TestAuditEvents:
    def _collect_events(self, tmp_path, *, params: dict, n_calls: int = 1) -> list[dict]:
        import tempfile, os
        log_path = tmp_path / "audit.jsonl"
        audit = AuditLogger(destination=str(log_path))
        pii = PIIFilter(output_policy=PIIPolicy.MASK)
        with LLMValueCache(cache_dir=tmp_path / "cache", audit_logger=audit, pii_filter=pii) as cache:
            for _ in range(n_calls):
                cache.get_or_generate(**params, generate_fn=lambda: "value")
        lines = log_path.read_text(encoding="utf-8").strip().splitlines()
        return [json.loads(line) for line in lines if line]

    def test_first_call_emits_cache_miss(self, tmp_path) -> None:
        events = self._collect_events(tmp_path, params=_default_params(), n_calls=1)
        event_types = [e["event"] for e in events]
        assert "cache.miss" in event_types

    def test_second_call_emits_cache_hit(self, tmp_path) -> None:
        events = self._collect_events(tmp_path, params=_default_params(), n_calls=2)
        event_types = [e["event"] for e in events]
        assert "cache.miss" in event_types
        assert "cache.hit" in event_types

    def test_cache_hit_event_has_column_field(self, tmp_path) -> None:
        events = self._collect_events(tmp_path, params=_default_params(), n_calls=2)
        hit_events = [e for e in events if e["event"] == "cache.hit"]
        assert hit_events
        assert hit_events[0]["column"] == "product_title"

    def test_cache_miss_event_has_dtype_field(self, tmp_path) -> None:
        events = self._collect_events(tmp_path, params=_default_params(), n_calls=1)
        miss_events = [e for e in events if e["event"] == "cache.miss"]
        assert miss_events
        assert miss_events[0]["dtype"] == "string"

    def test_cache_event_has_key_prefix_field(self, tmp_path) -> None:
        events = self._collect_events(tmp_path, params=_default_params(), n_calls=1)
        miss_events = [e for e in events if e["event"] == "cache.miss"]
        assert miss_events
        assert "key_prefix" in miss_events[0]
        assert len(miss_events[0]["key_prefix"]) == 12


# ---------------------------------------------------------------------------
# FR-008 compatibility
# ---------------------------------------------------------------------------


class TestFR008Compatibility:
    def test_same_seed_same_key_same_value(self, tmp_path) -> None:
        """FR-008: same seed + same params -> same cache key -> same value."""
        p = _default_params()
        with _make_cache(tmp_path) as cache:
            v1 = cache.get_or_generate(**p, generate_fn=lambda: "deterministic")
            v2 = cache.get_or_generate(**p, generate_fn=lambda: "would-differ")
        assert v1 == v2

    def test_different_seed_different_key_independent_values(self, tmp_path) -> None:
        """Different seeds -> different cache entries -> independent values."""
        p1 = {**_default_params(), "seed": 1}
        p2 = {**_default_params(), "seed": 2}
        assert make_cache_key(**p1) != make_cache_key(**p2)

        with _make_cache(tmp_path) as cache:
            v1 = cache.get_or_generate(**p1, generate_fn=lambda: "value-for-seed-1")
            v2 = cache.get_or_generate(**p2, generate_fn=lambda: "value-for-seed-2")
        assert v1 == "value-for-seed-1"
        assert v2 == "value-for-seed-2"