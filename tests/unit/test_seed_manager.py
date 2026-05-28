"""Unit tests for vdg.engine.seed_manager — FR-008 / KPI-005."""

from __future__ import annotations

import numpy as np
import pytest

from vdg.engine.seed_manager import SeedManager
from vdg.errors import ErrorCode, GenerationError

pytestmark = pytest.mark.unit


_MAX_SEED = 2**64 - 1


class TestSeedManagerResolve:
    def test_explicit_seed_returned(self) -> None:
        assert SeedManager().resolve(42) == 42

    def test_seed_zero_accepted(self) -> None:
        assert SeedManager().resolve(0) == 0

    def test_seed_max_accepted(self) -> None:
        assert SeedManager().resolve(_MAX_SEED) == _MAX_SEED

    def test_none_seed_auto_generates_in_range(self) -> None:
        sm = SeedManager()
        for _ in range(10):
            seed = sm.resolve(None)
            assert isinstance(seed, int)
            assert 0 <= seed <= _MAX_SEED

    def test_negative_seed_rejected(self) -> None:
        with pytest.raises(GenerationError) as exc_info:
            SeedManager().resolve(-1)
        assert exc_info.value.code is ErrorCode.VALUE_OUT_OF_RANGE

    def test_seed_above_max_rejected(self) -> None:
        with pytest.raises(GenerationError) as exc_info:
            SeedManager().resolve(_MAX_SEED + 1)
        assert exc_info.value.code is ErrorCode.VALUE_OUT_OF_RANGE

    def test_bool_seed_rejected(self) -> None:
        # bool is a subclass of int — make sure we don't silently accept True.
        with pytest.raises(GenerationError) as exc_info:
            SeedManager().resolve(True)  # type: ignore[arg-type]
        assert exc_info.value.code is ErrorCode.INVALID_TYPE

    def test_non_int_seed_rejected(self) -> None:
        with pytest.raises(GenerationError) as exc_info:
            SeedManager().resolve("42")  # type: ignore[arg-type]
        assert exc_info.value.code is ErrorCode.INVALID_TYPE


class TestSeedManagerRng:
    def test_rng_is_numpy_generator(self) -> None:
        rng = SeedManager().rng(0)
        assert isinstance(rng, np.random.Generator)

    def test_same_seed_same_stream(self) -> None:
        """KPI-005: byte-identical output across two ``rng(seed)`` calls."""
        sm = SeedManager()
        a = sm.rng(123456).integers(0, 1_000_000, size=1000).tolist()
        b = sm.rng(123456).integers(0, 1_000_000, size=1000).tolist()
        assert a == b

    def test_different_seeds_different_streams(self) -> None:
        sm = SeedManager()
        a = sm.rng(1).integers(0, 1_000_000, size=100).tolist()
        b = sm.rng(2).integers(0, 1_000_000, size=100).tolist()
        # Probabilistic but overwhelmingly likely to differ.
        assert a != b

    def test_rng_seed_out_of_range_rejected(self) -> None:
        with pytest.raises(GenerationError):
            SeedManager().rng(-1)
        with pytest.raises(GenerationError):
            SeedManager().rng(_MAX_SEED + 1)


class TestSeedManagerAutoGeneration:
    def test_auto_seeds_are_diverse(self) -> None:
        # 64-bit random — collisions across a few dozen draws should not happen.
        seeds = {SeedManager().resolve(None) for _ in range(50)}
        assert len(seeds) == 50
