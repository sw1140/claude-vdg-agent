"""LLM response cache -- R-001 cost mitigation (Implementation Notes §6.2).

Pipeline (enforced order -- unit-tested):
    1. cache.get(key)            -> hit  : return cached value, emit cache.hit
                                -> miss : emit cache.miss, continue
    2. generate_fn()             -> raw string from LLM stub (or real LLM in Phase 3)
    3. pii_filter.scan_output()  -> PII gate: mask or raise BEFORE any store
    4. cache.set(key, clean)     -> only reached if PII gate passes
    5. return clean value

Invariant: raw (unscanned) values are NEVER stored. Only PII-checked values reach disk.

Cache key: SHA-256(column_name + dtype + llm_hint + data_context + seed)
    - Includes seed -> FR-008 (deterministic replay) is preserved:
      same seed + same spec -> same key -> same cached value.
    - Cache is a cost optimisation; it does NOT change the value contract.

Counts-mode + llm/hybrid interaction (Phase 2 limitation, tracked):
    The cache key does not include row_count. This is intentional: LLM generation
    bypasses the numpy RNG, so the counts-mode RNG desync issue (Q-004) does not
    propagate into the LLM cache. However, if batch size `n` becomes part of the
    LLM prompt in Phase 3, the key should include n at that time.

Backend: diskcache (already in requirements.txt -- stdlib SQLite under the hood).
Location: VDG_CACHE_DIR env var (default: .vdg_cache/ relative to CWD).
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Callable

import diskcache

from vdg.observability.audit import AuditLogger
from vdg.validators.pii_filter import PIIFilter, PIIPolicy

_CACHE_DIR_ENV: str = "VDG_CACHE_DIR"
_DEFAULT_CACHE_DIR: str = ".vdg_cache"


# ---------------------------------------------------------------------------
# Cache key
# ---------------------------------------------------------------------------


def make_cache_key(
    *,
    column_name: str,
    dtype: str,
    llm_hint: str | None,
    data_context: str,
    seed: int,
) -> str:
    """Return a deterministic SHA-256 hex key for a (column, seed) pair.

    All five components are included so that any change -- even a whitespace
    difference in ``data_context`` -- produces a different key. Sorting the
    JSON dict keys makes the encoding stable across Python versions.
    """
    parts: dict[str, str | int] = {
        "column_name": column_name,
        "dtype": dtype,
        "llm_hint": llm_hint or "",
        "data_context": data_context,
        "seed": seed,
    }
    raw = json.dumps(parts, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------
# Stub value generator (Phase 3 placeholder)
# ---------------------------------------------------------------------------


def stub_generate_value(
    *,
    column_name: str,
    llm_hint: str | None,
    seed: int,
    row_index: int = 0,
) -> str:
    """Deterministic placeholder for Phase 3 LLM generation.

    Produces the same output for identical arguments (FR-008 safe).
    Replace the body with an actual _call_llm() invocation in Phase 3.
    """
    hint_token = (llm_hint[:20] if llm_hint else "no-hint").replace("|", "-")
    return f"[STUB|{column_name}|{hint_token}|seed:{seed}|row:{row_index}]"


# ---------------------------------------------------------------------------
# In-memory stats
# ---------------------------------------------------------------------------


class CacheStats:
    """Per-instance hit/miss/pii_blocked counters.

    Not thread-safe by itself -- callers must serialise if they share an
    instance across threads. In the streaming generator each chunk is written
    sequentially, so contention is not an issue in practice.
    """

    __slots__ = ("hits", "misses", "pii_blocked")

    def __init__(self) -> None:
        self.hits: int = 0
        self.misses: int = 0
        self.pii_blocked: int = 0

    @property
    def total(self) -> int:
        return self.hits + self.misses

    @property
    def hit_rate(self) -> float:
        return self.hits / self.total if self.total > 0 else 0.0

    def __repr__(self) -> str:
        return (
            f"CacheStats(hits={self.hits}, misses={self.misses}, "
            f"pii_blocked={self.pii_blocked}, hit_rate={self.hit_rate:.1%})"
        )


# ---------------------------------------------------------------------------
# Main cache class
# ---------------------------------------------------------------------------


class LLMValueCache:
    """Disk-backed LLM response cache with PII gate and audit instrumentation.

    Lifecycle::

        with LLMValueCache() as cache:
            value = cache.get_or_generate(
                column_name="product_title",
                dtype="string",
                llm_hint="Korean retail product name",
                data_context=spec.data_context,
                seed=resolved_seed,
                generate_fn=lambda: stub_generate_value(
                    column_name="product_title",
                    llm_hint="Korean retail product name",
                    seed=resolved_seed,
                ),
            )

    The ``generate_fn`` callable is invoked ONLY on a cache miss. It receives no
    arguments (use a closure or ``functools.partial`` to bind parameters).

    PII policy: the injected ``PIIFilter`` governs output handling. Default is
    ``MASK`` so generation is never blocked by unexpected PII in stub output. Set
    ``output_policy=PIIPolicy.REJECT`` in tests that verify rejection semantics.
    """

    def __init__(
        self,
        *,
        cache_dir: str | Path | None = None,
        audit_logger: AuditLogger | None = None,
        pii_filter: PIIFilter | None = None,
    ) -> None:
        resolved_dir = (
            Path(cache_dir)
            if cache_dir is not None
            else Path(os.environ.get(_CACHE_DIR_ENV, _DEFAULT_CACHE_DIR))
        )
        resolved_dir.mkdir(parents=True, exist_ok=True)
        self._cache: diskcache.Cache = diskcache.Cache(str(resolved_dir))
        self._audit: AuditLogger = audit_logger or AuditLogger()
        self._pii: PIIFilter = pii_filter or PIIFilter(output_policy=PIIPolicy.MASK)
        self.stats: CacheStats = CacheStats()

    # ------------------------------------------------------------------
    # Low-level get / set
    # ------------------------------------------------------------------

    def get(self, key: str) -> str | None:
        """Return the cached string for *key*, or ``None`` on a miss.

        Intentionally does NOT emit audit events -- call ``get_or_generate``
        for the full instrumented pipeline.
        """
        try:
            value = self._cache.get(key)
        except Exception:
            return None
        return value if isinstance(value, str) else None

    def set(self, key: str, value: str) -> None:
        """Store *value* under *key*. Silently ignores write errors.

        Cache write failures must never propagate to callers -- the generation
        result is returned regardless of whether the cache store succeeded.
        """
        try:
            self._cache.set(key, value)
        except Exception:
            pass

    # ------------------------------------------------------------------
    # Full pipeline
    # ------------------------------------------------------------------

    def get_or_generate(
        self,
        *,
        column_name: str,
        dtype: str,
        llm_hint: str | None,
        data_context: str,
        seed: int,
        generate_fn: Callable[[], str],
    ) -> str:
        """Full cache pipeline: lookup -> generate -> PII gate -> store.

        **Order guarantee** (tested):
          1. Cache lookup first.
          2. ``generate_fn()`` only on miss.
          3. ``pii_filter.scan_output()`` before any write to the cache.
          4. Only PII-checked values are stored and returned.

        Raises :class:`vdg.errors.SecurityError` if ``PIIPolicy.REJECT`` is
        set and the generated value contains PII. In that case nothing is stored.
        """
        key = make_cache_key(
            column_name=column_name,
            dtype=dtype,
            llm_hint=llm_hint,
            data_context=data_context,
            seed=seed,
        )

        cached = self.get(key)
        if cached is not None:
            self.stats.hits += 1
            self._audit.record_cache_hit(
                column=column_name,
                dtype=dtype,
                key_prefix=key[:12],
            )
            return cached

        # Miss path ----------------------------------------------------------
        self.stats.misses += 1
        self._audit.record_cache_miss(
            column=column_name,
            dtype=dtype,
            key_prefix=key[:12],
        )

        raw: str = generate_fn()

        # PII gate: raises SecurityError under REJECT policy.
        # If MASK, returns cleaned string. Must complete BEFORE cache.set().
        try:
            clean: str = self._pii.scan_output(
                raw, location=f"llm_cache:{column_name}"
            )
        except Exception:
            self.stats.pii_blocked += 1
            raise  # re-raise SecurityError; nothing stored

        self.set(key, clean)
        return clean

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    def close(self) -> None:
        """Flush and close the underlying SQLite cache."""
        try:
            self._cache.close()
        except Exception:
            pass

    def __enter__(self) -> "LLMValueCache":
        return self

    def __exit__(self, *_: object) -> None:
        self.close()


__all__ = [
    "CacheStats",
    "LLMValueCache",
    "make_cache_key",
    "stub_generate_value",
]