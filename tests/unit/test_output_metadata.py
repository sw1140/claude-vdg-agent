"""Unit tests for vdg.schemas.output_metadata — OutputMetadata & ChunkInfo."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

import pytest
from pydantic import ValidationError as PydanticValidationError

from vdg.schemas.input_spec import InputSpec
from vdg.schemas.output_metadata import ChunkInfo, OutputMetadata

pytestmark = pytest.mark.unit


@pytest.fixture
def input_spec(valid_input_spec_dict: dict[str, Any]) -> InputSpec:
    return InputSpec.model_validate(valid_input_spec_dict)


class TestChunkInfo:
    def test_minimal_valid(self) -> None:
        chunk = ChunkInfo(part=0, rows=1000, path="out_000.csv")
        assert chunk.part == 0
        assert chunk.sha256 is None

    def test_valid_sha256(self) -> None:
        digest = "a" * 64
        chunk = ChunkInfo(part=0, rows=1, path="x", sha256=digest)
        assert chunk.sha256 == digest

    def test_invalid_sha256_rejected(self) -> None:
        with pytest.raises(PydanticValidationError):
            ChunkInfo(part=0, rows=1, path="x", sha256="not-hex")

    def test_negative_part_rejected(self) -> None:
        with pytest.raises(PydanticValidationError):
            ChunkInfo(part=-1, rows=1, path="x")

    def test_empty_path_rejected(self) -> None:
        with pytest.raises(PydanticValidationError):
            ChunkInfo(part=0, rows=1, path="")


class TestOutputMetadataHappyPath:
    def test_minimal_valid(self, input_spec: InputSpec) -> None:
        meta = OutputMetadata(
            vdg_version="0.1.0",
            seed=42,
            row_count=1_000,
            column_count=2,
            output_format="csv",
            input_spec=input_spec,
        )
        assert meta.synthetic is True
        assert meta.chunks == []
        assert meta.duration_seconds == 0.0
        # generated_at must default to a UTC datetime.
        assert isinstance(meta.generated_at, datetime)
        assert meta.generated_at.tzinfo is not None
        assert meta.generated_at.tzinfo.utcoffset(meta.generated_at) == timezone.utc.utcoffset(
            meta.generated_at
        )

    def test_with_chunks(self, input_spec: InputSpec) -> None:
        meta = OutputMetadata(
            vdg_version="0.1.0",
            seed=42,
            row_count=2_000,
            column_count=2,
            output_format="csv",
            input_spec=input_spec,
            chunks=[
                ChunkInfo(part=0, rows=1000, path="p0.csv"),
                ChunkInfo(part=1, rows=1000, path="p1.csv"),
            ],
            duration_seconds=12.5,
        )
        assert len(meta.chunks) == 2
        assert meta.duration_seconds == 12.5


class TestOutputMetadataSEC003:
    def test_synthetic_false_rejected(self, input_spec: InputSpec) -> None:
        # SEC-003: synthetic must always be True. Pydantic Literal[True] enforces this.
        with pytest.raises(PydanticValidationError):
            OutputMetadata(
                vdg_version="0.1.0",
                seed=42,
                row_count=1,
                column_count=2,
                output_format="csv",
                input_spec=input_spec,
                synthetic=False,  # type: ignore[arg-type]
            )

    def test_synthetic_defaults_to_true(self, input_spec: InputSpec) -> None:
        meta = OutputMetadata(
            vdg_version="0.1.0",
            seed=42,
            row_count=1,
            column_count=2,
            output_format="csv",
            input_spec=input_spec,
        )
        assert meta.synthetic is True


class TestOutputMetadataRanges:
    def test_negative_duration_rejected(self, input_spec: InputSpec) -> None:
        with pytest.raises(PydanticValidationError):
            OutputMetadata(
                vdg_version="0.1.0",
                seed=42,
                row_count=1,
                column_count=2,
                output_format="csv",
                input_spec=input_spec,
                duration_seconds=-0.1,
            )

    def test_invalid_output_format_rejected(self, input_spec: InputSpec) -> None:
        with pytest.raises(PydanticValidationError):
            OutputMetadata(
                vdg_version="0.1.0",
                seed=42,
                row_count=1,
                column_count=2,
                output_format="parquet",  # type: ignore[arg-type]
                input_spec=input_spec,
            )
