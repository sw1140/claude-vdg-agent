"""Unit tests for vdg.metadata.recorder — FR-006 / SEC-003."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

import pytest

from vdg.errors import OutputError
from vdg.metadata.recorder import MetadataRecorder
from vdg.schemas.input_spec import InputSpec
from vdg.schemas.output_metadata import ChunkInfo, OutputMetadata

pytestmark = pytest.mark.unit


@pytest.fixture
def input_spec(valid_input_spec_dict: dict[str, Any]) -> InputSpec:
    return InputSpec.model_validate(valid_input_spec_dict)


@pytest.fixture
def recorder() -> MetadataRecorder:
    return MetadataRecorder(vdg_version="0.1.0")


# ---------------------------------------------------------------------------
# construction
# ---------------------------------------------------------------------------


class TestRecorderConstruction:
    def test_empty_version_rejected(self) -> None:
        with pytest.raises(OutputError):
            MetadataRecorder(vdg_version="")


# ---------------------------------------------------------------------------
# lifecycle
# ---------------------------------------------------------------------------


class TestRecorderLifecycle:
    def test_build_without_start_fails(self, recorder: MetadataRecorder) -> None:
        with pytest.raises(OutputError):
            recorder.build(row_count=10)

    def test_record_chunk_without_start_fails(
        self, recorder: MetadataRecorder
    ) -> None:
        with pytest.raises(OutputError):
            recorder.record_chunk(part=0, rows=10, path="x.csv")

    def test_start_validates_spec_type(
        self, recorder: MetadataRecorder
    ) -> None:
        with pytest.raises(OutputError):
            recorder.start({"not": "a spec"}, seed=0)  # type: ignore[arg-type]

    def test_start_rejects_negative_seed(
        self, recorder: MetadataRecorder, input_spec: InputSpec
    ) -> None:
        with pytest.raises(OutputError):
            recorder.start(input_spec, seed=-1)

    def test_start_resets_chunks(
        self, recorder: MetadataRecorder, input_spec: InputSpec
    ) -> None:
        recorder.start(input_spec, seed=1)
        recorder.record_chunk(part=0, rows=10, path="a.csv")
        # Second start clears the prior run.
        recorder.start(input_spec, seed=2)
        meta = recorder.build(row_count=0)
        assert meta.chunks == []


# ---------------------------------------------------------------------------
# build()
# ---------------------------------------------------------------------------


class TestRecorderBuild:
    def test_build_produces_valid_metadata(
        self, recorder: MetadataRecorder, input_spec: InputSpec
    ) -> None:
        recorder.start(input_spec, seed=42)
        meta = recorder.build(row_count=1000)
        assert isinstance(meta, OutputMetadata)
        assert meta.vdg_version == "0.1.0"
        assert meta.seed == 42
        assert meta.row_count == 1000
        assert meta.column_count == len(input_spec.column_definitions)
        assert meta.output_format == input_spec.output_format
        assert meta.synthetic is True  # SEC-003

    def test_build_accumulates_chunks(
        self, recorder: MetadataRecorder, input_spec: InputSpec
    ) -> None:
        recorder.start(input_spec, seed=1)
        recorder.record_chunk(part=0, rows=500, path="p0.csv")
        recorder.record_chunk(
            part=1, rows=500, path="p1.csv", sha256="a" * 64
        )
        meta = recorder.build(row_count=1000)
        assert len(meta.chunks) == 2
        assert isinstance(meta.chunks[0], ChunkInfo)
        assert meta.chunks[0].part == 0
        assert meta.chunks[1].sha256 == "a" * 64

    def test_duration_is_non_negative(
        self, recorder: MetadataRecorder, input_spec: InputSpec
    ) -> None:
        recorder.start(input_spec, seed=0)
        time.sleep(0.01)
        meta = recorder.build(row_count=0)
        assert meta.duration_seconds > 0

    def test_input_spec_snapshot_preserved(
        self, recorder: MetadataRecorder, input_spec: InputSpec
    ) -> None:
        recorder.start(input_spec, seed=0)
        meta = recorder.build(row_count=0)
        # The model snapshot is a fresh InputSpec instance; field-wise equal.
        assert meta.input_spec.purpose == input_spec.purpose
        assert meta.input_spec.row_count == input_spec.row_count


# ---------------------------------------------------------------------------
# sidecar_path / write_sidecar
# ---------------------------------------------------------------------------


class TestSidecarPath:
    def test_csv_to_meta_json(self) -> None:
        assert (
            MetadataRecorder.sidecar_path(Path("/tmp/foo.csv"))
            == Path("/tmp/foo.meta.json")
        )

    def test_md_to_meta_json(self) -> None:
        assert (
            MetadataRecorder.sidecar_path(Path("foo.md"))
            == Path("foo.meta.json")
        )


class TestWriteSidecar:
    def test_writes_json_next_to_data(
        self,
        recorder: MetadataRecorder,
        input_spec: InputSpec,
        tmp_path: Path,
    ) -> None:
        recorder.start(input_spec, seed=42)
        meta = recorder.build(row_count=100)
        output_path = tmp_path / "data.csv"
        sidecar = recorder.write_sidecar(meta, output_path)
        assert sidecar == tmp_path / "data.meta.json"
        assert sidecar.exists()

        # Parse and verify shape.
        payload = json.loads(sidecar.read_text(encoding="utf-8"))
        assert payload["vdg_version"] == "0.1.0"
        assert payload["seed"] == 42
        assert payload["row_count"] == 100
        assert payload["synthetic"] is True
        assert payload["output_format"] in {"csv", "markdown"}

    def test_creates_missing_parent_dir(
        self,
        recorder: MetadataRecorder,
        input_spec: InputSpec,
        tmp_path: Path,
    ) -> None:
        recorder.start(input_spec, seed=0)
        meta = recorder.build(row_count=0)
        nested = tmp_path / "a" / "b" / "out.csv"
        sidecar = recorder.write_sidecar(meta, nested)
        assert sidecar.exists()
