"""Anthropic Claude client with disk-backed cache (R-001 mitigation).

Interface only — the concrete backend wiring depends on Q-001
(direct API vs internal gateway), so implementation is deferred to Phase 3.

Defaults (subject to Q-001):
- Model: ``claude-sonnet-4-6`` (overridable via VDG_LLM_MODEL).
- Cache: diskcache at VDG_CACHE_DIR.
- API key: from ANTHROPIC_API_KEY (never hardcoded — SEC-005).

Caching key: SHA256(prompt + model + relevant params). Cache hits return
without an API call, which is the dominant R-001 mitigation.
"""

from __future__ import annotations


class LLMClient:
    """Cached Anthropic client. Interface stable across Q-001 resolution."""

    def complete(self, prompt: str, *, max_tokens: int = 1024) -> str:
        """Return a single completion. Cached by (prompt, model)."""
        raise NotImplementedError("LLMClient.complete — Phase 3 (Q-001 pending)")
