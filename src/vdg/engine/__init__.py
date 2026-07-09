"""Value-generation engines (FR-003).

Hybrid strategy (Implementation Notes §6.1):
- ``rule_engine``      — distribution / range-driven RNG. Free, fast, deterministic.
- ``context_engine``   — LLM-assisted for natural-language columns. Cached, batched.
- ``llm_client``       — LLM client protocol + MockLLMClient (Q-001 SWAP POINT).
- ``language_filter``  — language detection + unicode script validation (FR-012).
- ``seed_manager``     — seed generation, propagation, recording (FR-008, KPI-005).

The streaming layer pulls values from these engines one row at a time.
"""

from vdg.engine.cache import LLMValueCache, make_cache_key, stub_generate_value
from vdg.engine.context_engine import ContextEngine
from vdg.engine.language_filter import check_unicode_script, detect_language
from vdg.engine.llm_client import AnthropicLLMClient, LLMClientProtocol, MockLLMClient
from vdg.engine.seed_manager import SeedManager

__all__ = [
    "AnthropicLLMClient",
    "ContextEngine",
    "LLMClientProtocol",
    "LLMValueCache",
    "MockLLMClient",
    "SeedManager",
    "check_unicode_script",
    "detect_language",
    "make_cache_key",
    "stub_generate_value",
]
