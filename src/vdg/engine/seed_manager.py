"""Seed management (FR-008, KPI-005).

Single source of truth for all randomness in VDG. The contract:

- Auto-generate a 64-bit unsigned seed when the user does not supply one
  (``int.from_bytes(os.urandom(8), "big")``, Implementation Notes §5).
- Record the resolved seed in the run metadata (FR-006) so the run is
  reproducible.
- Hand out a :class:`numpy.random.Generator` backed by PCG64 — chosen because
  numpy guarantees PCG64 stream stability across versions, which is exactly
  the property KPI-005 needs.

Preview / full-generation seed coupling is Q-004 (open). Provisional choice:
**option A** — same seed, so the preview rows equal the first N rows of the
full run. This module simply hands the same seed back; the consumer enforces
the coupling.
"""

from __future__ import annotations

import os

import numpy as np

from vdg.errors import ErrorCode, GenerationError

_MAX_SEED = 2**64 - 1


class SeedManager:
    """Stateless helper for seed lifecycle.

    Instantiated rather than used as module-level functions so future
    enhancements (telemetry, per-run seed registry) can attach state without
    breaking callers.
    """

    def resolve(self, user_seed: int | None) -> int:
        """Return ``user_seed`` if given, else a freshly generated 64-bit unsigned seed.

        Raises :class:`vdg.errors.GenerationError` if ``user_seed`` is outside
        the supported range.
        """
        if user_seed is None:
            return int.from_bytes(os.urandom(8), "big")

        if not isinstance(user_seed, int) or isinstance(user_seed, bool):
            raise GenerationError(
                f"seed must be an int, got {type(user_seed).__name__}",
                code=ErrorCode.INVALID_TYPE,
            )
        if user_seed < 0 or user_seed > _MAX_SEED:
            raise GenerationError(
                f"seed {user_seed} out of range [0, {_MAX_SEED}]",
                code=ErrorCode.VALUE_OUT_OF_RANGE,
            )
        return user_seed

    def rng(self, seed: int) -> np.random.Generator:
        """Construct a deterministic ``numpy.random.Generator(PCG64)`` for ``seed``.

        Two calls with the same ``seed`` return generators whose streams are
        byte-identical (this is the KPI-005 invariant).
        """
        if seed < 0 or seed > _MAX_SEED:
            raise GenerationError(
                f"seed {seed} out of range [0, {_MAX_SEED}]",
                code=ErrorCode.VALUE_OUT_OF_RANGE,
            )
        # ``default_rng`` returns a Generator backed by PCG64, which numpy
        # commits to keeping stream-stable. Do not switch to a different
        # BitGenerator without bumping the schema and CI regression set.
        return np.random.default_rng(seed)


__all__ = ["SeedManager"]
