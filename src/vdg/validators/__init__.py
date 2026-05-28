"""Validation layer — 3 tiers (Implementation Notes §8.1).

1. ``input_validator``    — schema-level (Pydantic): types, required, ranges.
2. ``semantic_validator`` — semantic: references / monotonic / examples (FR-010).
3. ``pii_filter``         — input/output PII masking (SEC-002, NFR-005).

Validators raise :class:`vdg.errors.ValidationError` with a stable VDG-Exxx code.
"""

from vdg.validators.input_validator import InputValidator
from vdg.validators.semantic_validator import SemanticValidator

__all__ = ["InputValidator", "SemanticValidator"]
