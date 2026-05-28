"""Value-generation engines (FR-003).

Hybrid strategy (Implementation Notes §6.1):
- ``rule_engine``    — distribution / range-driven RNG. Free, fast, deterministic.
- ``context_engine`` — LLM-assisted for natural-language columns. Cached, batched.
- ``llm_client``     — Anthropic Claude wrapper with diskcache (R-001 mitigation).
- ``seed_manager``   — seed generation, propagation, recording (FR-008, KPI-005).

The streaming layer pulls values from these engines one row at a time.
"""

from vdg.engine.seed_manager import SeedManager

__all__ = ["SeedManager"]
