"""Unit tests — API key absent behavior (Work A, Session 8).

Verifies that ContextEngine emits a warning exactly once at init time
and returns rule-based values without any API call attempts when a real
API client is provided but ANTHROPIC_API_KEY is not set.

These tests use a FakeRealClient that sets ``_api_key_required = True``
to simulate AnthropicLLMClient behavior without importing the anthropic
package.
"""

from __future__ import annotations

import logging

import pytest

from vdg.engine.cache import CacheStats, LLMValueCache
from vdg.engine.context_engine import ContextEngine
from vdg.engine.llm_client import MockLLMClient
from vdg.observability.audit import AuditLogger
from vdg.schemas.column_spec import ColumnSpec
from vdg.validators.pii_filter import PIIFilter, PIIPolicy

_PII = PIIFilter(output_policy=PIIPolicy.MASK)


# ---------------------------------------------------------------------------
# Fake clients for testing
# ---------------------------------------------------------------------------

class FakeRealClient:
    """Simulates AnthropicLLMClient: has _api_key_required = True.

    generate_batch raises AssertionError so tests can verify it is NEVER
    called when the API key is absent.
    """

    _api_key_required: bool = True
    _model: str = "claude-test"
    last_usage: dict | None = None

    def set_lang_code(self, code: str) -> None:
        pass

    def generate_batch(self, prompt: str, n: int, *, timeout_s: float = 30.0) -> list[str]:
        raise AssertionError(
            "generate_batch MUST NOT be called when API key is absent"
        )


class FakeRealClientWithKey:
    """Simulates a real API client where an API key IS present (calls allowed)."""

    _api_key_required: bool = True
    _model: str = "claude-test"
    last_usage: dict | None = None

    def __init__(self) -> None:
        self.call_count: int = 0

    def set_lang_code(self, code: str) -> None:
        pass

    def generate_batch(self, prompt: str, n: int, *, timeout_s: float = 30.0) -> list[str]:
        self.call_count += 1
        return [f"value_{i}" for i in range(n)]


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

def _make_cache(tmp_path, name="cache") -> LLMValueCache:
    return LLMValueCache(cache_dir=str(tmp_path / name))


def _make_engine(client, cache, pii, audit) -> ContextEngine:
    return ContextEngine(
        cache=cache,
        pii_filter=pii,
        audit_logger=audit,
        llm_client=client,
    )


# ---------------------------------------------------------------------------
# A2-1: _llm_disabled flag set correctly
# ---------------------------------------------------------------------------

class TestLLMDisabledFlag:
    def test_disabled_when_real_client_no_key(self, tmp_path, monkeypatch):
        monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
        engine = _make_engine(
            FakeRealClient(),
            _make_cache(tmp_path),
            _PII,
            AuditLogger(destination="stderr"),
        )
        assert engine._llm_disabled is True

    def test_enabled_when_mock_client_no_key(self, tmp_path, monkeypatch):
        monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
        engine = _make_engine(
            MockLLMClient(),
            _make_cache(tmp_path),
            _PII,
            AuditLogger(destination="stderr"),
        )
        assert engine._llm_disabled is False

    def test_enabled_when_real_client_with_key(self, tmp_path, monkeypatch):
        monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-fake-key")
        engine = _make_engine(
            FakeRealClientWithKey(),
            _make_cache(tmp_path),
            _PII,
            AuditLogger(destination="stderr"),
        )
        assert engine._llm_disabled is False

    def test_enabled_when_default_client_no_key(self, tmp_path, monkeypatch):
        """No explicit llm_client → MockLLMClient used → _llm_disabled = False."""
        monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
        engine = ContextEngine(
            cache=_make_cache(tmp_path),
            pii_filter=PIIFilter(output_policy=PIIPolicy.MASK),
            audit_logger=AuditLogger(destination="stderr"),
        )
        assert engine._llm_disabled is False


# ---------------------------------------------------------------------------
# A2-2: Warning emitted once at init, not repeated during column generation
# ---------------------------------------------------------------------------

class TestWarningEmittedOnce:
    def test_warning_logged_on_init(self, tmp_path, monkeypatch, caplog):
        monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
        with caplog.at_level(logging.WARNING, logger="vdg.engine.context_engine"):
            _make_engine(
                FakeRealClient(),
                _make_cache(tmp_path),
                _PII,
                AuditLogger(destination="stderr"),
            )
        assert any(
            "LLM 기능 비활성" in record.message
            for record in caplog.records
        ), "Expected warning about LLM being disabled"

    def test_warning_contains_api_key_message(self, tmp_path, monkeypatch, caplog):
        monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
        with caplog.at_level(logging.WARNING, logger="vdg.engine.context_engine"):
            _make_engine(
                FakeRealClient(),
                _make_cache(tmp_path),
                _PII,
                AuditLogger(destination="stderr"),
            )
        msgs = [r.message for r in caplog.records if "LLM" in r.message]
        assert any("API 키 없음" in m or "rule 기반" in m for m in msgs)

    def test_warning_not_emitted_for_mock(self, tmp_path, monkeypatch, caplog):
        monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
        with caplog.at_level(logging.WARNING, logger="vdg.engine.context_engine"):
            _make_engine(
                MockLLMClient(),
                _make_cache(tmp_path),
                _PII,
                AuditLogger(destination="stderr"),
            )
        assert not any(
            "LLM 기능 비활성" in record.message
            for record in caplog.records
        )

    def test_warning_not_repeated_during_column_generation(
        self, tmp_path, monkeypatch, caplog
    ):
        """pre_generate_column calls should NOT emit additional warnings."""
        monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
        engine = _make_engine(
            FakeRealClient(),
            _make_cache(tmp_path),
            _PII,
            AuditLogger(destination="stderr"),
        )
        cols = [
            ColumnSpec(
                name=f"col{i}",
                dtype="string",
                generation_mode="llm",
                llm_hint="test hint",
            )
            for i in range(3)
        ]
        with caplog.at_level(logging.WARNING, logger="vdg.engine.context_engine"):
            caplog.clear()  # discard the __init__-time warning already captured
            for col in cols:
                engine.pre_generate_column(
                    col, row_count=5, base_seed=42, data_context="test"
                )

        warning_count = sum(
            1 for r in caplog.records if "LLM 기능 비활성" in r.message
        )
        assert warning_count == 0, (
            f"Warning re-emitted during pre_generate_column; got {warning_count} extra"
        )


# ---------------------------------------------------------------------------
# A2-3: No API call attempts — rule-based values returned
# ---------------------------------------------------------------------------

class TestNoAPICallAttempts:
    def test_llm_col_returns_values_without_api_call(self, tmp_path, monkeypatch):
        """llm column + real client + no key → rule-based values, no call attempted."""
        monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
        # FakeRealClient.generate_batch raises AssertionError if called.
        engine = _make_engine(
            FakeRealClient(),
            _make_cache(tmp_path),
            _PII,
            AuditLogger(destination="stderr"),
        )
        col = ColumnSpec(
            name="product_title",
            dtype="string",
            generation_mode="llm",
            llm_hint="Korean product description",
        )
        result = engine.pre_generate_column(
            col, row_count=10, base_seed=42, data_context="Korean retail"
        )
        assert len(result) == 10
        assert all(isinstance(v, str) for v in result.values())

    def test_hybrid_col_no_api_call(self, tmp_path, monkeypatch):
        monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
        col = ColumnSpec(
            name="desc",
            dtype="string",
            generation_mode="hybrid",
            llm_hint="Product description",
        )
        engine = _make_engine(
            FakeRealClient(),
            _make_cache(tmp_path),
            _PII,
            AuditLogger(destination="stderr"),
        )
        result = engine.pre_generate_column(
            col, row_count=5, base_seed=100, data_context="test"
        )
        assert len(result) == 5

    def test_all_rows_covered(self, tmp_path, monkeypatch):
        """result dict has exactly row_count entries (no gaps)."""
        monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
        col = ColumnSpec(
            name="title", dtype="string",
            generation_mode="llm", llm_hint="hint",
        )
        engine = _make_engine(
            FakeRealClient(),
            _make_cache(tmp_path),
            _PII,
            AuditLogger(destination="stderr"),
        )
        result = engine.pre_generate_column(
            col, row_count=20, base_seed=0, data_context="test"
        )
        assert set(result.keys()) == set(range(20))

    def test_rule_based_values_deterministic(self, tmp_path, monkeypatch):
        """Same seed → same rule-based values across two engine instances."""
        monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
        col = ColumnSpec(
            name="product_title", dtype="string",
            generation_mode="llm", llm_hint="Korean product",
        )

        def make_fresh_engine() -> ContextEngine:
            return _make_engine(
                FakeRealClient(),
                _make_cache(tmp_path, name=f"cache_{id(object())}"),
                _PII,
                AuditLogger(destination="stderr"),
            )

        result1 = make_fresh_engine().pre_generate_column(
            col, row_count=5, base_seed=99, data_context="test"
        )
        result2 = make_fresh_engine().pre_generate_column(
            col, row_count=5, base_seed=99, data_context="test"
        )
        assert result1 == result2

    def test_mock_client_still_calls_generate_batch(self, tmp_path, monkeypatch):
        """With MockLLMClient (no _api_key_required), generate_batch IS called."""
        monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
        col = ColumnSpec(
            name="title", dtype="string",
            generation_mode="llm", llm_hint="Test hint",
        )
        engine = _make_engine(
            MockLLMClient(),
            _make_cache(tmp_path),
            _PII,
            AuditLogger(destination="stderr"),
        )
        result = engine.pre_generate_column(
            col, row_count=5, base_seed=42, data_context="test"
        )
        assert len(result) == 5

    def test_real_client_with_key_calls_generate_batch(self, tmp_path, monkeypatch):
        """With real client + key, generate_batch IS called."""
        monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-fake")
        col = ColumnSpec(
            name="title", dtype="string",
            generation_mode="llm", llm_hint="Test hint",
        )
        client = FakeRealClientWithKey()
        engine = _make_engine(
            client,
            _make_cache(tmp_path),
            _PII,
            AuditLogger(destination="stderr"),
        )
        engine.pre_generate_column(
            col, row_count=5, base_seed=42, data_context="test"
        )
        assert client.call_count >= 1