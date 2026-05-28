"""Property-based tests for vdg.streaming.chunker — data preservation."""

from __future__ import annotations

import math

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from vdg.streaming.chunker import chunk_rows

pytestmark = pytest.mark.property


class TestChunkerProperties:
    @given(
        items=st.lists(st.integers(), max_size=500),
        chunk_size=st.integers(min_value=1, max_value=50),
    )
    @settings(max_examples=100, deadline=None)
    def test_concatenation_recovers_input(self, items: list[int], chunk_size: int) -> None:
        rows = [{"i": x} for x in items]
        chunks = list(chunk_rows(iter(rows), chunk_size=chunk_size))
        flat = [r["i"] for chunk in chunks for r in chunk]
        assert flat == items

    @given(
        items=st.lists(st.integers(), min_size=1, max_size=500),
        chunk_size=st.integers(min_value=1, max_value=50),
    )
    @settings(max_examples=100, deadline=None)
    def test_chunk_count_matches_ceiling_formula(
        self, items: list[int], chunk_size: int
    ) -> None:
        rows = [{"i": x} for x in items]
        chunks = list(chunk_rows(iter(rows), chunk_size=chunk_size))
        assert len(chunks) == math.ceil(len(items) / chunk_size)

    @given(
        items=st.lists(st.integers(), min_size=1, max_size=500),
        chunk_size=st.integers(min_value=1, max_value=50),
    )
    @settings(max_examples=100, deadline=None)
    def test_only_last_chunk_may_be_short(
        self, items: list[int], chunk_size: int
    ) -> None:
        rows = [{"i": x} for x in items]
        chunks = list(chunk_rows(iter(rows), chunk_size=chunk_size))
        # All chunks except possibly the last must be exactly chunk_size.
        for chunk in chunks[:-1]:
            assert len(chunk) == chunk_size
        if chunks:
            assert 1 <= len(chunks[-1]) <= chunk_size

    @given(
        items=st.lists(st.integers(), max_size=200),
        chunk_size=st.integers(min_value=1, max_value=50),
    )
    @settings(max_examples=80, deadline=None)
    def test_order_preserved(self, items: list[int], chunk_size: int) -> None:
        rows = [{"i": x, "pos": k} for k, x in enumerate(items)]
        chunks = list(chunk_rows(iter(rows), chunk_size=chunk_size))
        positions = [r["pos"] for chunk in chunks for r in chunk]
        assert positions == list(range(len(items)))
