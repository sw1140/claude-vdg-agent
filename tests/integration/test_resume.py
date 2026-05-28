"""End-to-end integration tests for the ``vdg resume`` command (FR-011)."""

from __future__ import annotations

import hashlib
import json
from copy import deepcopy
from pathlib import Path
from typing import Any

import pytest
import yaml
from typer.testing import CliRunner

from vdg.cli import app
from vdg.streaming.checkpoint import Checkpoint

pytestmark = pytest.mark.integration

runner = CliRunner()


# ---------------------------------------------------------------------------
# fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def spec_dict() -> dict[str, Any]:
    return {
        "purpose": "resume integration test",
        "usage": "verify checkpointed generation can be replayed",
        "column_count": 3,
        "column_definitions": [
            {"name": "id", "dtype": "integer", "min_value": 1, "max_value": 100_000},
            {
                "name": "region",
                "dtype": "categorical",
                "categories": ["seoul", "busan", "daegu"],
            },
            {"name": "amount", "dtype": "float", "min_value": 0.0, "max_value": 1.0},
        ],
        "data_context": "Korean retail mock sales, 2024",
        "row_count": 500,
        "seed": 12345,
        "output_format": "csv",
    }


@pytest.fixture
def spec_path(tmp_path: Path, spec_dict: dict[str, Any]) -> Path:
    p = tmp_path / "spec.yaml"
    p.write_text(yaml.safe_dump(spec_dict), encoding="utf-8")
    return p


# ---------------------------------------------------------------------------
# happy path: full generate produces deterministic CSV;
# a manually-truncated rerun via `resume` reaches the same bytes.
# ---------------------------------------------------------------------------


def _run_full(spec_path: Path, out_dir: Path, chunk_size: int = 100) -> Path:
    """Run ``vdg generate --keep-checkpoint`` and return the CSV path."""
    result = runner.invoke(
        app,
        [
            "generate", str(spec_path),
            "-o", str(out_dir),
            "--no-preview",
            "--chunk-size", str(chunk_size),
            "--keep-checkpoint",
        ],
    )
    assert result.exit_code == 0, result.output
    return out_dir / f"{spec_path.stem}.csv"


class TestResumeHappyPath:
    def test_full_generate_creates_checkpoint(
        self, spec_path: Path, tmp_path: Path
    ) -> None:
        out_dir = tmp_path / "out"
        csv_path = _run_full(spec_path, out_dir, chunk_size=100)
        assert csv_path.exists()
        ckpt = Checkpoint.path_for(csv_path)
        assert ckpt.exists()
        loaded = Checkpoint.load(ckpt)
        # 500 rows / 100 per chunk = 5 chunks (parts 0..4).
        assert loaded.last_completed_part == 4
        assert loaded.rows_written == 500

    def test_resume_no_op_when_already_complete(
        self, spec_path: Path, tmp_path: Path
    ) -> None:
        out_dir = tmp_path / "out"
        _run_full(spec_path, out_dir, chunk_size=100)
        ckpt_path = Checkpoint.path_for(out_dir / f"{spec_path.stem}.csv")
        result = runner.invoke(app, ["resume", str(ckpt_path)])
        assert result.exit_code == 0, result.output
        assert "nothing to do" in result.output

    def test_resume_after_truncation_reaches_same_bytes(
        self, spec_path: Path, tmp_path: Path
    ) -> None:
        """Run the full job, then re-simulate an interrupted run and resume it.

        Strategy:
        1. Run once to capture the reference bytes (canonical full CSV).
        2. Run again with --keep-checkpoint, then forcibly rewind the
           checkpoint + truncate the CSV to where chunk 1 ended.
        3. Invoke resume and verify the result matches the reference bytes.
        """
        ref_dir = tmp_path / "ref"
        canonical_csv = _run_full(spec_path, ref_dir, chunk_size=100)
        canonical_bytes = canonical_csv.read_bytes()

        work_dir = tmp_path / "work"
        work_csv = _run_full(spec_path, work_dir, chunk_size=100)
        work_ckpt_path = Checkpoint.path_for(work_csv)
        loaded = Checkpoint.load(work_ckpt_path)

        # Compute the byte size of the first 2 chunks (header + ~200 rows).
        prefix_bytes = sum(c.bytes for c in loaded.state.chunks[:2])
        with open(work_csv, "rb") as fp:
            preserved = fp.read(prefix_bytes)
        with open(work_csv, "wb") as fp:
            fp.write(preserved)

        # Rewind the checkpoint to "we have written only the first 2 chunks".
        loaded.state.chunks = loaded.state.chunks[:2]
        loaded.state.last_completed_part = 1
        loaded.state.rows_written = sum(c.rows for c in loaded.state.chunks)
        # Persist the rewound state by calling _flush directly (test-only).
        loaded._flush()

        # Now resume.
        result = runner.invoke(
            app,
            ["resume", str(work_ckpt_path), "--keep-checkpoint"],
        )
        assert result.exit_code == 0, result.output

        # Final bytes match the canonical reference.
        assert work_csv.read_bytes() == canonical_bytes

    def test_resume_cleans_up_checkpoint_by_default(
        self, spec_path: Path, tmp_path: Path
    ) -> None:
        out_dir = tmp_path / "out"
        csv = _run_full(spec_path, out_dir, chunk_size=100)
        ckpt_path = Checkpoint.path_for(csv)
        # Rewind to mid-run.
        loaded = Checkpoint.load(ckpt_path)
        prefix_bytes = sum(c.bytes for c in loaded.state.chunks[:1])
        with open(csv, "wb") as fp:
            fp.write(csv.read_bytes()[:prefix_bytes])
        loaded.state.chunks = loaded.state.chunks[:1]
        loaded.state.last_completed_part = 0
        loaded.state.rows_written = loaded.state.chunks[0].rows
        loaded._flush()

        result = runner.invoke(app, ["resume", str(ckpt_path)])
        assert result.exit_code == 0, result.output
        # Default behavior: sidecar is removed after success.
        assert not ckpt_path.exists()


# ---------------------------------------------------------------------------
# failure modes
# ---------------------------------------------------------------------------


class TestResumeFailureModes:
    def test_missing_checkpoint_file(self, tmp_path: Path) -> None:
        # Typer's `exists=True` rejects the path before our code runs.
        result = runner.invoke(app, ["resume", str(tmp_path / "nope.json")])
        assert result.exit_code != 0

    def test_spec_drift_detected(
        self, spec_path: Path, spec_dict: dict[str, Any], tmp_path: Path
    ) -> None:
        out_dir = tmp_path / "out"
        csv = _run_full(spec_path, out_dir, chunk_size=100)
        ckpt_path = Checkpoint.path_for(csv)

        # Force a partial state so resume actually has work to do.
        loaded = Checkpoint.load(ckpt_path)
        prefix_bytes = sum(c.bytes for c in loaded.state.chunks[:1])
        with open(csv, "wb") as fp:
            fp.write(csv.read_bytes()[:prefix_bytes])
        loaded.state.chunks = loaded.state.chunks[:1]
        loaded.state.last_completed_part = 0
        loaded.state.rows_written = loaded.state.chunks[0].rows
        loaded._flush()

        # Mutate the spec file -- its sha256 will no longer match the
        # value captured in the checkpoint.
        mutated = deepcopy(spec_dict)
        mutated["seed"] = 999
        spec_path.write_text(yaml.safe_dump(mutated), encoding="utf-8")

        result = runner.invoke(app, ["resume", str(ckpt_path)])
        assert result.exit_code == 2
        assert "VDG-E405" in result.output  # SPEC_HASH_MISMATCH

    def test_missing_output_file(
        self, spec_path: Path, tmp_path: Path
    ) -> None:
        out_dir = tmp_path / "out"
        csv = _run_full(spec_path, out_dir, chunk_size=100)
        ckpt_path = Checkpoint.path_for(csv)
        # Simulate the user deleting the partial CSV but keeping the checkpoint.
        # Also rewind so the resume path tries to write more rows.
        loaded = Checkpoint.load(ckpt_path)
        loaded.state.chunks = loaded.state.chunks[:1]
        loaded.state.last_completed_part = 0
        loaded.state.rows_written = loaded.state.chunks[0].rows
        loaded._flush()
        csv.unlink()

        result = runner.invoke(app, ["resume", str(ckpt_path)])
        assert result.exit_code == 2
        assert "VDG-E406" in result.output  # OUTPUT_FILE_MISSING


# ---------------------------------------------------------------------------
# audit log integration
# ---------------------------------------------------------------------------


class TestAuditLogIntegration:
    def test_audit_records_run_lifecycle(
        self,
        spec_path: Path,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        audit_log = tmp_path / "audit.log"
        monkeypatch.setenv("VDG_AUDIT_LOG", str(audit_log))

        out_dir = tmp_path / "out"
        result = runner.invoke(
            app,
            [
                "generate", str(spec_path),
                "-o", str(out_dir),
                "--no-preview",
                "--chunk-size", "200",
            ],
        )
        assert result.exit_code == 0, result.output
        assert audit_log.exists()
        events = [
            json.loads(line)
            for line in audit_log.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        event_names = [e["event"] for e in events]
        assert event_names[0] == "run.started"
        assert event_names[-1] == "run.completed"
        assert "chunk.written" in event_names

    def test_audit_records_resume(
        self,
        spec_path: Path,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        # Phase 1: generate with keep-checkpoint.
        out_dir = tmp_path / "out"
        csv = _run_full(spec_path, out_dir, chunk_size=100)
        ckpt_path = Checkpoint.path_for(csv)

        # Rewind to mid-run.
        loaded = Checkpoint.load(ckpt_path)
        prefix_bytes = sum(c.bytes for c in loaded.state.chunks[:1])
        with open(csv, "wb") as fp:
            fp.write(csv.read_bytes()[:prefix_bytes])
        loaded.state.chunks = loaded.state.chunks[:1]
        loaded.state.last_completed_part = 0
        loaded.state.rows_written = loaded.state.chunks[0].rows
        loaded._flush()

        # Phase 2: resume with a fresh audit log so we only see resume events.
        audit_log = tmp_path / "audit-resume.log"
        monkeypatch.setenv("VDG_AUDIT_LOG", str(audit_log))
        result = runner.invoke(app, ["resume", str(ckpt_path)])
        assert result.exit_code == 0, result.output
        events = [
            json.loads(line)
            for line in audit_log.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        event_names = [e["event"] for e in events]
        assert "run.resumed" in event_names
        assert "chunk.written" in event_names
        assert event_names[-1] == "run.completed"


# ---------------------------------------------------------------------------
# --dry-run -- inspect-only resume
# ---------------------------------------------------------------------------


class TestResumeDryRun:
    """`vdg resume --dry-run` must surface the plan WITHOUT touching disk."""

    def _rewound_state(
        self, spec_path: Path, tmp_path: Path
    ) -> tuple[Path, Path, bytes, bytes]:
        """Set up a half-finished checkpoint and snapshot disk state.

        Returns (csv_path, checkpoint_path, csv_bytes_before, ckpt_bytes_before).
        """
        out_dir = tmp_path / "out"
        csv = _run_full(spec_path, out_dir, chunk_size=100)
        ckpt_path = Checkpoint.path_for(csv)

        # Rewind to "2 of 5 chunks written".
        loaded = Checkpoint.load(ckpt_path)
        prefix_bytes = sum(c.bytes for c in loaded.state.chunks[:2])
        with open(csv, "wb") as fp:
            fp.write(csv.read_bytes()[:prefix_bytes])
        loaded.state.chunks = loaded.state.chunks[:2]
        loaded.state.last_completed_part = 1
        loaded.state.rows_written = sum(c.rows for c in loaded.state.chunks)
        loaded._flush()

        return csv, ckpt_path, csv.read_bytes(), ckpt_path.read_bytes()

    def test_dry_run_does_not_modify_csv_or_checkpoint(
        self, spec_path: Path, tmp_path: Path
    ) -> None:
        csv, ckpt_path, csv_before, ckpt_before = self._rewound_state(
            spec_path, tmp_path
        )

        result = runner.invoke(app, ["resume", str(ckpt_path), "--dry-run"])
        assert result.exit_code == 0, result.output

        # Disk untouched.
        assert csv.read_bytes() == csv_before
        assert ckpt_path.read_bytes() == ckpt_before

    def test_dry_run_output_contains_plan_fields(
        self, spec_path: Path, tmp_path: Path
    ) -> None:
        _, ckpt_path, _, _ = self._rewound_state(spec_path, tmp_path)
        result = runner.invoke(app, ["resume", str(ckpt_path), "--dry-run"])
        assert result.exit_code == 0, result.output

        # Plan must reveal both current state and would-be next chunk.
        assert "DRY RUN" in result.output
        assert "would resume from part: 2" in result.output
        assert "200 / 500" in result.output  # rows_already / row_count
        assert "no files were modified" in result.output

    def test_dry_run_emits_no_resume_or_chunk_audit_events(
        self,
        spec_path: Path,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        _, ckpt_path, _, _ = self._rewound_state(spec_path, tmp_path)

        audit_log = tmp_path / "audit-dry.log"
        monkeypatch.setenv("VDG_AUDIT_LOG", str(audit_log))
        result = runner.invoke(app, ["resume", str(ckpt_path), "--dry-run"])
        assert result.exit_code == 0, result.output

        events: list[str] = []
        if audit_log.exists():
            events = [
                json.loads(line)["event"]
                for line in audit_log.read_text(encoding="utf-8").splitlines()
                if line.strip()
            ]
        # No state-changing events should fire on dry-run.
        assert "run.resumed" not in events
        assert "chunk.written" not in events
        assert "run.completed" not in events

    def test_dry_run_still_detects_spec_drift(
        self,
        spec_path: Path,
        spec_dict: dict[str, Any],
        tmp_path: Path,
    ) -> None:
        """Pre-flight checks must still fail dry-run -- silence would mislead."""
        _, ckpt_path, _, _ = self._rewound_state(spec_path, tmp_path)

        mutated = deepcopy(spec_dict)
        mutated["seed"] = 999
        spec_path.write_text(yaml.safe_dump(mutated), encoding="utf-8")

        result = runner.invoke(app, ["resume", str(ckpt_path), "--dry-run"])
        assert result.exit_code == 2
        assert "VDG-E405" in result.output

    def test_dry_run_still_detects_missing_output(
        self, spec_path: Path, tmp_path: Path
    ) -> None:
        csv, ckpt_path, _, _ = self._rewound_state(spec_path, tmp_path)
        csv.unlink()

        result = runner.invoke(app, ["resume", str(ckpt_path), "--dry-run"])
        assert result.exit_code == 2
        assert "VDG-E406" in result.output

    def test_dry_run_on_already_complete_checkpoint(
        self, spec_path: Path, tmp_path: Path
    ) -> None:
        """A finished checkpoint + --dry-run says no-op without deleting it."""
        out_dir = tmp_path / "out"
        csv = _run_full(spec_path, out_dir, chunk_size=100)
        ckpt_path = Checkpoint.path_for(csv)
        ckpt_before = ckpt_path.read_bytes()

        result = runner.invoke(app, ["resume", str(ckpt_path), "--dry-run"])
        assert result.exit_code == 0, result.output
        assert "DRY RUN" in result.output
        assert "no-op" in result.output

        # Even for a no-op resume, --dry-run must not delete the checkpoint.
        assert ckpt_path.exists()
        assert ckpt_path.read_bytes() == ckpt_before


# ---------------------------------------------------------------------------
# PII gate -- generate must reject specs with embedded PII
# ---------------------------------------------------------------------------


class TestPIIGate:
    def test_generate_rejects_email_in_data_context(
        self,
        tmp_path: Path,
        spec_dict: dict[str, Any],
    ) -> None:
        import base64

        # Build the email at runtime so the source file stays clean.
        email = base64.b64decode("YWxpY2VAZXhhbXBsZS5jb20=").decode("ascii")
        bad = deepcopy(spec_dict)
        bad["data_context"] = f"contact us at {email} for support"
        spec_path = tmp_path / "bad.yaml"
        spec_path.write_text(yaml.safe_dump(bad), encoding="utf-8")

        out_dir = tmp_path / "out"
        result = runner.invoke(
            app,
            [
                "generate", str(spec_path),
                "-o", str(out_dir),
                "--no-preview",
            ],
        )
        assert result.exit_code == 2
        assert "VDG-E901" in result.output
