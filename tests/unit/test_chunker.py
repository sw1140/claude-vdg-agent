"""Unit tests for vdg.streaming.chunker."""

from __future__ import annotations

import pytest

from vdg.errors import ErrorCode, GenerationError
from vdg.streaming.chunker import chunk_rows

pytestmark = pytest.mark.unit


def _rows(n: int) -> list[dict[str, int]]:
    return [{"i": k} for k in range(n)]


class TestChunkerBasic:
    def test_exact_multiple(self) -> None:
        chunks = list(chunk_rows(_rows(10), chunk_size=5))
        assert [len(c) for c in chunks] == [5, 5]

    def test_remainder(self) -> None:
        chunks = list(chunk_rows(_rows(7), chunk_size=3))
        assert [len(c) for c in chunks] == [3, 3, 1]

    def test_smaller_than_chunk(self) -> None:
        chunks = list(chunk_rows(_rows(2), chunk_size=10))
        assert [len(c) for c in chunks] == [2]

    def test_empty_input_yields_nothing(self) -> None:
        assert list(chunk_rows(_rows(0), chunk_size=10)) == []

    def test_preserves_row_order(self) -> None:
        chunks = list(chunk_rows(_rows(15), chunk_size=4))
        flat = [r["i"] for c in chunks for r in c]
        assert flat == list(range(15))


class TestChunkerInvalidArgs:
    def test_zero_chunk_size_rejected(self) -> None:
        with pytest.raises(GenerationError) as exc_info:
            list(chunk_rows(_rows(3), chunk_size=0))
        assert exc_info.value.code is ErrorCode.VALUE_OUT_OF_RANGE

    def test_negative_chunk_size_rejected(self) -> None:
        with pytest.raises(GenerationError) as exc_info:
            list(chunk_rows(_rows(3), chunk_size=-1))
        assert exc_info.value.code is ErrorCode.VALUE_OUT_OF_RANGE

    def test_non_int_chunk_size_rejected(self) -> None:
        with pytest.raises(GenerationError) as exc_info:
            list(chunk_rows(_rows(3), chunk_size=1.5))  # type: ignore[arg-type]
        assert exc_info.value.code is ErrorCode.INVALID_TYPE


class TestChunkerLaziness:
    def test_does_not_consume_upstream_before_iteration(self) -> None:
        consumed: list[int] = []

        def gen():
            for i in range(100):
                consumed.append(i)
                yield {"i": i}

        chunks_iter = chunk_rows(gen(), chunk_size=10)
        # No upstream consumption until we iterate.
        assert consumed == []
        first = next(chunks_iter)
        assert len(first) == 10
        # Exactly the first 10 consumed — no overshoot.
        assert consumed == list(range(10))

    def test_old_chunk_unreferenced_after_yield(self) -> None:
        """Sanity: chunker uses fresh list, not list.clear() that would mutate the yielded chunk."""
        chunks = list(chunk_rows(_rows(6), chunk_size=2))
        # If clear() had been used the first chunk would be empty by the time
        # we got here. Make sure it survived.
        assert chunks[0] == [{"i": 0}, {"i": 1}]
        assert chunks[2] == [{"i": 4}, {"i": 5}]
