"""Context-aware value generator (FR-003 LLM mode, FR-012).

Used for columns whose realism depends on natural-language understanding
(e.g. "Japanese news headline", "Korean retail product name"). All LLM
traffic goes through ``llm_client`` so it can be cached and batched.

Cost mitigation (R-001, Implementation Notes §6.2):
- Cache by (context fingerprint, column spec).
- Batch 50–500 values per LLM call.
- Always fall back to rule-based mode when LLM is unavailable.
"""

from __future__ import annotations


class ContextEngine:
    """LLM-assisted value generator for natural-language columns."""

    def generate_batch(self, column: object, n: int, context: str) -> list[str]:
        """Generate ``n`` values for ``column`` in one batched LLM call."""
        raise NotImplementedError("ContextEngine.generate_batch — Phase 3")
