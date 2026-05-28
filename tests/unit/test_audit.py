"""Unit tests for vdg.observability.audit — SEC-004."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from vdg.observability.audit import AuditLogger

pytestmark = pytest.mark.unit


# ---------------------------------------------------------------------------
# destination resolution
# ---------------------------------------------------------------------------


class TestAuditDestination:
    def test_explicit_destination_wins_over_env(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("VDG_AUDIT_LOG", "stdout")
        f = tmp_path / "explicit.log"
        AuditLogger(destination=str(f)).record_run_started(
            run_id="r1",
            seed=1,
            row_count=10,
            output_path="out.csv",
            output_format="csv",
        )
        assert f.exists()
        lines = f.read_text(encoding="utf-8").rstrip("\n").split("\n")
        assert len(lines) == 1
        assert json.loads(lines[0])["event"] == "run.started"

    def test_env_var_used_when_no_argument(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        f = tmp_path / "env.log"
        monkeypatch.setenv("VDG_AUDIT_LOG", str(f))
        AuditLogger().record_run_completed(
            run_id="r1", rows_written=10, output_path="out.csv", duration_seconds=0.1
        )
        assert f.exists()

    def test_stdout_default(self, capsys: pytest.CaptureFixture[str]) -> None:
        # Force stdout regardless of inherited env.
        AuditLogger(destination="stdout").record_run_completed(
            run_id="r1", rows_written=1, output_path="o.csv", duration_seconds=0.0
        )
        captured = capsys.readouterr()
        assert '"event": "run.completed"' in captured.out


# ---------------------------------------------------------------------------
# event shape
# ---------------------------------------------------------------------------


def _read_lines(path: Path) -> list[dict]:
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


class TestEventShape:
    def test_run_started_fields(self, tmp_path: Path) -> None:
        f = tmp_path / "a.log"
        AuditLogger(destination=str(f)).record_run_started(
            run_id="abc",
            seed=42,
            row_count=1000,
            output_path="out/x.csv",
            output_format="csv",
            spec_path="examples/x.yaml",
            caller="alice",
        )
        [entry] = _read_lines(f)
        assert entry["event"] == "run.started"
        assert entry["run_id"] == "abc"
        assert entry["seed"] == 42
        assert entry["row_count"] == 1000
        assert entry["output_format"] == "csv"
        assert entry["caller"] == "alice"
        assert entry["ts"].endswith("Z")

    def test_chunk_written_fields(self, tmp_path: Path) -> None:
        f = tmp_path / "a.log"
        AuditLogger(destination=str(f)).record_chunk_written(
            run_id="abc",
            part=3,
            rows=50000,
            sha256="a" * 64,
            output_path="out/x.csv",
        )
        [entry] = _read_lines(f)
        assert entry["event"] == "chunk.written"
        assert entry["part"] == 3
        assert entry["sha256"] == "a" * 64

    def test_run_failed_includes_error_code(self, tmp_path: Path) -> None:
        f = tmp_path / "a.log"
        AuditLogger(destination=str(f)).record_run_failed(
            run_id="abc",
            error_code="VDG-E402",
            message="checkpoint write failed",
        )
        [entry] = _read_lines(f)
        assert entry["error_code"] == "VDG-E402"
        assert entry["event"] == "run.failed"

    def test_run_resumed_emits(self, tmp_path: Path) -> None:
        f = tmp_path / "a.log"
        AuditLogger(destination=str(f)).record_run_resumed(
            run_id="abc",
            from_part=5,
            rows_already_written=250_000,
            output_path="out/x.csv",
        )
        [entry] = _read_lines(f)
        assert entry["event"] == "run.resumed"
        assert entry["from_part"] == 5

    def test_none_fields_dropped(self, tmp_path: Path) -> None:
        # ``caller=None`` is replaced by USER/USERNAME; ``spec_path=None`` is
        # dropped entirely.
        f = tmp_path / "a.log"
        AuditLogger(destination=str(f)).record_run_started(
            run_id="abc",
            seed=1,
            row_count=1,
            output_path="o.csv",
            output_format="csv",
            spec_path=None,
        )
        [entry] = _read_lines(f)
        assert "spec_path" not in entry
        assert "caller" in entry  # resolved from env or "unknown"


# ---------------------------------------------------------------------------
# JSONL discipline
# ---------------------------------------------------------------------------


class TestJSONLDiscipline:
    def test_multiple_calls_one_line_each(self, tmp_path: Path) -> None:
        f = tmp_path / "a.log"
        a = AuditLogger(destination=str(f))
        a.record_run_started(
            run_id="r1", seed=1, row_count=10, output_path="o.csv", output_format="csv"
        )
        a.record_chunk_written(
            run_id="r1", part=0, rows=10, sha256="b" * 64, output_path="o.csv"
        )
        a.record_run_completed(
            run_id="r1", rows_written=10, output_path="o.csv", duration_seconds=0.5
        )
        entries = _read_lines(f)
        assert [e["event"] for e in entries] == [
            "run.started",
            "chunk.written",
            "run.completed",
        ]

    def test_existing_lines_preserved_on_append(self, tmp_path: Path) -> None:
        f = tmp_path / "a.log"
        # Pre-seed the file with a manual line.
        f.write_text('{"existing": true}\n', encoding="utf-8")
        AuditLogger(destination=str(f)).record_run_completed(
            run_id="r1", rows_written=1, output_path="o.csv", duration_seconds=0.0
        )
        text = f.read_text(encoding="utf-8")
        assert text.startswith('{"existing": true}\n')
        assert text.count("\n") == 2


# ---------------------------------------------------------------------------
# robustness
# ---------------------------------------------------------------------------


class TestAuditRobustness:
    def test_never_raises_on_serialize_failure(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        f = tmp_path / "a.log"
        # Pass an unserialisable object (bytes inside a list inside fields).
        # The logger should swallow the serialization error.
        a = AuditLogger(destination=str(f))
        # Force an unserialisable field via a bytes value -- ensure_ascii cannot
        # turn bytes into JSON; the logger falls back to a small placeholder.
        a._emit(event="custom", payload=b"\xff\x00")  # noqa: SLF001
        text = f.read_text(encoding="utf-8")
        assert text  # something was written
        entry = json.loads(text.splitlines()[-1])
        assert entry["event"] == "custom" or entry.get("_error") == "serialize_failed"

    def test_invalid_dir_falls_back_to_stderr(
        self, capsys: pytest.CaptureFixture[str]
    ) -> None:
        a = AuditLogger(destination=os.path.join("\0bad", "audit.log"))
        a.record_run_completed(
            run_id="r1", rows_written=1, output_path="o.csv", duration_seconds=0.0
        )
        captured = capsys.readouterr()
        assert "audit.fallback" in captured.err
