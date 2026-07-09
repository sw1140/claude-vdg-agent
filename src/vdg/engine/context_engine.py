"""Context-aware value generator (FR-003 LLM mode, FR-012).

Routes columns to the appropriate generation backend based on
``generation_mode``:
- ``"rule"``   → existing Rule Engine (``streaming/generator.py``); ContextEngine
                 is not involved.
- ``"llm"``    → cache lookup → LLM batch call → PII scan → cache store.
- ``"hybrid"`` → same pipeline as ``"llm"`` (Phase 3); the distinction will be
                 LLM for semantic content + rule constraints for structural
                 invariants in a future phase.

SWAP POINT — Q-001 RESOLVED (Phase 3)
---------------------------------------
Wire in ``AnthropicLLMClient`` at construction time:

    from vdg.engine.llm_client import AnthropicLLMClient
    engine = ContextEngine(
        cache=my_cache,
        pii_filter=my_pii,
        audit_logger=my_audit,
        llm_client=AnthropicLLMClient(),   # reads ANTHROPIC_API_KEY from env
    )

No changes to this class are needed — the ``LLMClientProtocol`` is the stable
contract.

Cache key note (batch size)
---------------------------
Batch size ``n`` is intentionally NOT included in the cache key.  Each value
is semantically independent of how many other values were requested in the
same LLM call.  Per-row uniqueness is delivered by ``row_seed = base_seed +
row_index``.  See ``engine/cache.py`` module docstring for the full key spec.

FR-012 unicode script gate
---------------------------
``check_unicode_script`` is now active (Phase 3).  It is a **soft gate**:
mismatches emit a ``llm.language_mismatch`` audit event but the value is still
returned — the caller is not blocked.  Upgrade to a hard gate (replace with
rule fallback) in Phase 4 once false-positive rates have been measured on real
LLM output across all supported languages.
"""

from __future__ import annotations

import logging
import os

from vdg.engine.cache import LLMValueCache, make_cache_key, stub_generate_value
from vdg.engine.language_filter import check_unicode_script, detect_language
from vdg.engine.llm_client import LLMClientProtocol, MockLLMClient
from vdg.observability.audit import AuditLogger
from vdg.schemas.column_spec import ColumnSpec
from vdg.validators.pii_filter import PIIFilter, PIIPolicy

_DEFAULT_BATCH_SIZE: int = 200   # §12.2 recommendation
_DEFAULT_TIMEOUT_S: float = 30.0

_log = logging.getLogger(__name__)


class ContextEngine:
    """LLM-assisted value generator for natural-language columns.

    Responsibilities:
    - ``pre_generate_column``: pre-generates ALL values for one LLM column
      before the row loop starts (batch, not per-row — R-001 compliance).
    - Cache integration: cache hits are returned immediately; misses are
      batched into one LLM call per ``batch_size`` chunk.
    - PII gate: every LLM response passes through ``PIIFilter.scan_output``
      BEFORE reaching the cache.  The invariant from ``LLMValueCache`` is
      upheld even when using the low-level get/set API.
    - Fallback: on LLM failure, ``_rule_fallback`` is used and a
      ``llm.fallback`` audit event is emitted.
    - FR-012 (active): ``check_unicode_script`` gate emits
      ``llm.language_mismatch`` on script violations (soft gate — does not
      block the value from being returned).
    - ``llm.call`` audit: after every successful real-API call, emits token
      usage from ``client.last_usage`` (absent on ``MockLLMClient``).
    """

    def __init__(
        self,
        *,
        cache: LLMValueCache,
        pii_filter: PIIFilter,
        audit_logger: AuditLogger,
        llm_client: LLMClientProtocol | None = None,
        batch_size: int = _DEFAULT_BATCH_SIZE,
        timeout_s: float = _DEFAULT_TIMEOUT_S,
    ) -> None:
        self._cache = cache
        self._pii = pii_filter
        self._audit = audit_logger
        self._llm_client: LLMClientProtocol = llm_client or MockLLMClient()
        self._batch_size = batch_size
        self._timeout_s = timeout_s

        # API key check — done ONCE at engine init time (Work A).
        # Real API clients (AnthropicLLMClient) set _api_key_required = True.
        # MockLLMClient has no such attribute → getattr returns False, no check.
        _requires_key = getattr(self._llm_client, "_api_key_required", False)
        if _requires_key and not os.environ.get("ANTHROPIC_API_KEY"):
            _log.warning(
                "LLM 기능 비활성 — API 키 없음, "
                "모든 llm/hybrid 컬럼은 rule 기반으로 대체됩니다"
            )
            self._llm_disabled = True
        else:
            self._llm_disabled = False

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def pre_generate_column(
        self,
        col: ColumnSpec,
        row_count: int,
        base_seed: int,
        data_context: str,
    ) -> dict[int, str]:
        """Pre-generate all LLM values for *col* in batched calls.

        Returns a ``{row_index: value}`` dict for all *row_count* rows.
        Values not in the result dict should fall back to rule-based
        generation (handled in ``generate_rows``).

        Args:
            col:          Column spec (must have ``generation_mode`` in
                          ``("llm", "hybrid")``).
            row_count:    Total number of rows to generate.
            base_seed:    Run-level seed.  Per-row seed = ``base_seed + row_index``.
            data_context: ``InputSpec.data_context`` for context-aware prompts.
        """
        # API key absent — skip all LLM call attempts, return rule-based values
        # directly. Warning was already emitted once at __init__ time.
        if self._llm_disabled:
            return {i: self._rule_fallback(col, base_seed + i) for i in range(row_count)}

        lang_code = detect_language(
            data_context=data_context, llm_hint=col.llm_hint
        )

        # Inform client of the current language so it can compute correct
        # max_tokens. Duck-typed — MockLLMClient intentionally lacks this
        # method and is unaffected.
        if hasattr(self._llm_client, "set_lang_code"):
            self._llm_client.set_lang_code(lang_code)  # type: ignore[attr-defined]

        result: dict[int, str] = {}
        # (row_idx, row_seed, cache_key) triples for each cache miss
        misses: list[tuple[int, int, str]] = []

        # Phase 1: cache lookup for all rows
        for row_idx in range(row_count):
            row_seed = base_seed + row_idx
            key = make_cache_key(
                column_name=col.name,
                dtype=col.dtype.value,
                llm_hint=col.llm_hint,
                data_context=data_context,
                seed=row_seed,
            )
            cached = self._cache.get(key)
            if cached is not None:
                self._cache.stats.hits += 1
                self._audit.record_cache_hit(
                    column=col.name,
                    dtype=col.dtype.value,
                    key_prefix=key[:12],
                )
                result[row_idx] = cached
            else:
                self._cache.stats.misses += 1
                misses.append((row_idx, row_seed, key))

        if not misses:
            return result

        # Phase 2: batch-generate misses (batch_size rows per LLM call)
        cache_hits_so_far = row_count - len(misses)

        for batch_start in range(0, len(misses), self._batch_size):
            batch = misses[batch_start : batch_start + self._batch_size]
            prompt = self._build_prompt(col, len(batch), lang_code, data_context)

            try:
                raw_values = self._llm_client.generate_batch(
                    prompt, len(batch), timeout_s=self._timeout_s
                )

                # Emit llm.call audit event with real token usage (real API only).
                # MockLLMClient has no ``last_usage`` attribute — skip silently.
                usage = getattr(self._llm_client, "last_usage", None)
                if usage is not None:
                    self._audit.record_llm_call(
                        column=col.name,
                        batch_size=len(batch),
                        input_tokens=usage.get("input_tokens", 0),
                        output_tokens=usage.get("output_tokens", 0),
                        model=getattr(self._llm_client, "_model", None),
                        cache_hits_preceding=cache_hits_so_far,
                    )

            except Exception as exc:
                # LLM failure: emit audit event, fall back to rule-based values.
                self._audit.record_llm_fallback(
                    column=col.name,
                    error_type=type(exc).__name__,
                )
                raw_values = [
                    self._rule_fallback(col, rs)
                    for _, rs, _ in batch
                ]

            for batch_pos, (row_idx, row_seed, key) in enumerate(batch):
                raw = (
                    raw_values[batch_pos]
                    if batch_pos < len(raw_values)
                    else self._rule_fallback(col, row_seed)
                )

                # PII gate — MASK or REJECT before any cache write (invariant).
                clean = self._pii.scan_output(
                    raw, location=f"llm:{col.name}[{row_idx}]"
                )

                # FR-012 soft gate (Phase 3 activated): emit audit event on
                # unicode script mismatch but do NOT replace the value.
                # Upgrade to hard gate (replace with rule fallback) in Phase 4
                # once false-positive rates on real LLM output are measured.
                if not check_unicode_script(clean, lang_code):
                    self._audit._emit(
                        event="llm.language_mismatch",
                        column=col.name,
                        lang_code=lang_code,
                        row_index=row_idx,
                    )

                self._cache.set(key, clean)
                result[row_idx] = clean

        return result

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------

    def _build_prompt(
        self,
        col: ColumnSpec,
        n: int,
        lang_code: str,
        data_context: str,
    ) -> str:
        """Build a natural-language prompt for one batch of *n* values.

        This exact string is sent to the Anthropic API.  Optimise for
        Claude's instruction-following as needed (few-shot examples, explicit
        output format constraints, etc.).

        Batch size *n* is included only as a count instruction — it does NOT
        become part of the cache key, because values are semantically
        independent of batch size.
        """
        lang_names = {
            "ko": "Korean",
            "en": "English",
            "ja": "Japanese",
            "zh": "Chinese",
        }
        lang_name = lang_names.get(lang_code, lang_code.upper())

        lines = [
            f"Generate exactly {n} distinct {lang_name} text values "
            f"for a synthetic dataset.",
            f"Column: {col.name}",
            f"Context: {data_context}",
        ]
        if col.llm_hint:
            lines.append(f"Hint: {col.llm_hint}")
        if col.examples:
            sample = list(col.examples)[:3]
            lines.append(f"Examples: {', '.join(str(e) for e in sample)}")
        lines.append("Format: one value per line, no numbering, no quotes.")
        return "\n".join(lines)

    def _rule_fallback(self, col: ColumnSpec, seed: int) -> str:
        """Deterministic rule-based fallback for when LLM is unavailable.

        Phase 4 upgrade path: delegate to ``RuleEngine.generate_string(col, rng)``
        to produce realistic, schema-constrained values instead of stubs.
        """
        return stub_generate_value(
            column_name=col.name,
            llm_hint=col.llm_hint,
            seed=seed,
        )


__all__ = ["ContextEngine"]