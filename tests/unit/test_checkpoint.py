"""Unit tests for vdg.streaming.checkpoint — FR-011, NFR-004."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from vdg.errors import ErrorCode, OutputError
from vdg.streaming.checkpoint import Checkpoint, ChunkRecord

pytestmark = pytest.mark.unit


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------
# create + load
# ---------------------------------------------------------------------------


class TestCreate:
    def test_writes_sidecar_immediately(self, tmp_path: Path) -> None:
        out = tmp_path / "data.csv"
        ckpt = Checkpoint.create(
            output_path=out,
            spec_path=tmp_path / "spec.yaml",
            spec_sha256="a" * 64,
            seed=42,
            chunk_size=1000,
            total_rows_expected=10_000,
            output_format="csv",
        )
        assert ckpt.path.exists()
        assert ckpt.path == tmp_path / "data.csv.checkpoint.json"
        assert ckpt.run_id  # non-empty
        assert ckpt.last_completed_part == -1
        assert ckpt.rows_written == 0

    def test_explicit_run_id_honoured(self, tmp_path: Path) -> None:
        out = tmp_path / "data.csv"
        ckpt = Checkpoint.create(
            output_path=out,
            spec_path=tmp_path / "spec.yaml",
            spec_sha256="a" * 64,
            seed=1,
            chunk_size=10,
            total_rows_expected=100,
            output_format="csv",
            run_id="custom-run",
        )
        assert ckpt.run_id == "custom-run"

    def test_path_for_helper(self) -> None:
        assert Checkpoint.path_for(Path("/tmp/foo.csv")) == Path(
            "/tmp/foo.csv.checkpoint.json"
        )
        assert Checkpoint.path_for(Path("foo.md")) == Path("foo.md.checkpoint.json")


class TestLoad:
    def test_missing_file_raises(self, tmp_path: Path) -> None:
        with pytest.raises(OutputError) as exc_info:
            Checkpoint.load(tmp_path / "nope.json")
        assert exc_info.value.code is ErrorCode.CHECKPOINT_READ_FAILED

    def test_invalid_json_raises(self, tmp_path: Path) -> None:
        f = tmp_path / "bad.json"
        f.write_text("not json at all", encoding="utf-8")
        with pytest.raises(OutputError) as exc_info:
            Checkpoint.load(f)
        assert exc_info.value.code is ErrorCode.CHECKPOINT_READ_FAILED

    def test_non_object_payload_raises(self, tmp_path: Path) -> None:
        f = tmp_path / "list.json"
        f.write_text("[1,2,3]", encoding="utf-8")
        with pytest.raises(OutputError) as exc_info:
            Checkpoint.load(f)
        assert exc_info.value.code is ErrorCode.CHECKPOINT_CORRUPT

    def test_wrong_schema_version_raises(self, tmp_path: Path) -> None:
        f = tmp_path / "wrong.json"
        f.write_text(
            json.dumps({"schema_version": "99", "run_id": "x"}),
            encoding="utf-8",
        )
        with pytest.raises(OutputError) as exc_info:
            Checkpoint.load(f)
        assert exc_info.value.code is ErrorCode.CHECKPOINT_CORRUPT

    def test_roundtrip_preserves_state(self, tmp_path: Path) -> None:
        out = tmp_path / "data.csv"
        ckpt = Checkpoint.create(
            output_path=out,
            spec_path=tmp_path / "spec.yaml",
            spec_sha256="b" * 64,
            seed=7,
            chunk_size=100,
            total_rows_expected=500,
            output_format="csv",
        )
        ckpt.record_chunk(part=0, rows=100, sha256=_sha("first"), nbytes=4096)
        ckpt.record_chunk(part=1, rows=100, sha256=_sha("second"), nbytes=4099)

        loaded = Checkpoint.load(ckpt.path)
        assert loaded.run_id == ckpt.run_id
        assert loaded.rows_written == 200
        assert loaded.last_completed_part == 1
        assert len(loaded.state.chunks) == 2
        assert loaded.state.chunks[0].sha256 == _sha("first")
        assert loaded.state.spec_sha256 == "b" * 64


# ---------------------------------------------------------------------------
# record_chunk
# ---------------------------------------------------------------------------


class TestRecordChunk:
    def _new(self, tmp_path: Path) -> Checkpoint:
        return Checkpoint.create(
            output_path=tmp_path / "data.csv",
            spec_path=tmp_path / "spec.yaml",
            spec_sha256="c" * 64,
            seed=0,
            chunk_size=10,
            total_rows_expected=100,
            output_format="csv",
        )

    def test_sequential_parts_only(self, tmp_path: Path) -> None:
        ckpt = self._new(tmp_path)
        ckpt.record_chunk(part=0, rows=10, sha256=_sha("a"), nbytes=10)
        # Skipping part=2 must be rejected.
        with pytest.raises(OutputError) as exc_info:
            ckpt.record_chunk(part=2, rows=10, sha256=_sha("b"), nbytes=10)
        assert exc_info.value.code is ErrorCode.CHECKPOINT_WRITE_FAILED

    def test_negative_rows_rejected(self, tmp_path: Path) -> None:
        ckpt = self._new(tmp_path)
        with pytest.raises(OutputError):
            ckpt.record_chunk(part=0, rows=-1, sha256=_sha("a"), nbytes=10)

    def test_negative_bytes_rejected(self, tmp_path: Path) -> None:
        ckpt = self._new(tmp_path)
        with pytest.raises(OutputError):
            ckpt.record_chunk(part=0, rows=10, sha256=_sha("a"), nbytes=-1)

    def test_invalid_sha256_rejected(self, tmp_path: Path) -> None:
        ckpt = self._new(tmp_path)
        with pytest.raises(OutputError):
            ckpt.record_chunk(part=0, rows=10, sha256="short", nbytes=10)
        with pytest.raises(OutputError):
            ckpt.record_chunk(part=0, rows=10, sha256=123, nbytes=10)  # type: ignore[arg-type]

    def test_rows_written_accumulates(self, tmp_path: Path) -> None:
        ckpt = self._new(tmp_path)
        ckpt.record_chunk(part=0, rows=10, sha256=_sha("a"), nbytes=1)
        ckpt.record_chunk(part=1, rows=7, sha256=_sha("b"), nbytes=1)
        ckpt.record_chunk(part=2, rows=5, sha256=_sha("c"), nbytes=1)
        assert ckpt.rows_written == 22
        assert ckpt.last_completed_part == 2

    def test_updated_at_changes_between_records(self, tmp_path: Path) -> None:
        import time
        ckpt = self._new(tmp_path)
        first = ckpt.state.updated_at
        time.sleep(0.005)
        ckpt.record_chunk(part=0, rows=1, sha256=_sha("a"), nbytes=1)
        assert ckpt.state.updated_at != first


# ---------------------------------------------------------------------------
# atomic write + cleanup
# ---------------------------------------------------------------------------


class TestAtomicWrite:
    def test_no_lingering_tmp_files_after_records(self, tmp_path: Path) -> None:
        ckpt = Checkpoint.create(
            output_path=tmp_path / "data.csv",
            spec_path=tmp_path / "spec.yaml",
            spec_sha256="d" * 64,
            seed=0,
            chunk_size=1,
            total_rows_expected=10,
            output_format="csv",
        )
        for i in range(5):
            ckpt.record_chunk(
                part=i, rows=1, sha256=_sha(str(i)), nbytes=1
            )
        # All .tmp files must have been replaced. Only the final json remains.
        tmp_files = list(tmp_path.glob(".data.csv.checkpoint.json.*.tmp"))
        assert tmp_files == []
        assert ckpt.path.exists()

    def test_payload_is_valid_json(self, tmp_path: Path) -> None:
        ckpt = Checkpoint.create(
            output_path=tmp_path / "data.csv",
            spec_path=tmp_path / "spec.yaml",
            spec_sha256="e" * 64,
            seed=1,
            chunk_size=1,
            total_rows_expected=1,
            output_format="csv",
        )
        ckpt.record_chunk(part=0, rows=1, sha256=_sha("x"), nbytes=1)
        payload = json.loads(ckpt.path.read_text(encoding="utf-8"))
        assert payload["seed"] == 1
        assert payload["chunks"][0]["part"] == 0
        assert payload["chunks"][0]["bytes"] == 1


class TestDelete:
    def test_delete_removes_sidecar(self, tmp_path: Path) -> None:
        ckpt = Checkpoint.create(
            output_path=tmp_path / "data.csv",
            spec_path=tmp_path / "spec.yaml",
            spec_sha256="f" * 64,
            seed=0,
            chunk_size=1,
            total_rows_expected=1,
            output_format="csv",
        )
        assert ckpt.path.exists()
        ckpt.delete()
        assert not ckpt.path.exists()

    def test_delete_when_missing_is_safe(self, tmp_path: Path) -> None:
        ckpt = Checkpoint.create(
            output_path=tmp_path / "data.csv",
            spec_path=tmp_path / "spec.yaml",
            spec_sha256="f" * 64,
            seed=0,
            chunk_size=1,
            total_rows_expected=1,
            output_format="csv",
        )
        ckpt.path.unlink()
        # Should not raise even though file is gone.
        ckpt.delete()


# ---------------------------------------------------------------------------
# ChunkRecord round-trips through asdict
# ---------------------------------------------------------------------------


class TestChunkRecord:
    def test_fields(self) -> None:
        rec = ChunkRecord(part=2, rows=100, sha256=_sha("hello"), bytes=4096)
        assert rec.part == 2
        assert rec.rows == 100
        assert rec.bytes == 4096
        assert len(rec.sha256) == 64
