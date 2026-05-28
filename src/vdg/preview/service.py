"""Preview service implementation (FR-009).

Reuses the same engine + streaming pipeline as full generation, but caps
the row count at ``preview_size`` (default 20) and returns the rows in-memory.

Seed coupling with full generation (Q-004 — open):
- Provisional choice: option A. Same seed → preview rows are byte-equal to
  the first ``preview_size`` rows of the full run.
- Once Q-004 is resolved, update this docstring and the SeedManager contract.

Performance: must return within ~3 seconds for rule-only specs.
"""

from __future__ import annotations


class PreviewService:
    """Bounded-row generator used as the safety gate before a full run."""

    def preview(self, spec: object, preview_size: int = 20) -> list[dict[str, object]]:
        """Return ``preview_size`` rows produced by the normal pipeline."""
        raise NotImplementedError("PreviewService.preview — Phase 2 MVP")
