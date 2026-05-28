"""Rule-based value generator (FR-003 rule mode, FR-008).

Deterministic value generation driven by ``numpy.random.Generator`` (PCG64).
Handles all column types that don't need natural-language understanding:
integer, float, datetime, date, boolean, categorical with explicit distributions.

Anti-pattern reminder (Implementation Notes §12.3):
- DO NOT build full columns in memory. Yield values per-row.
"""

from __future__ import annotations


class RuleEngine:
    """Stateless rule-based value generator."""

    def generate_value(self, column: object, rng: object) -> object:
        """Produce one value for ``column`` using the supplied RNG state."""
        raise NotImplementedError("RuleEngine.generate_value — Phase 2 MVP")
