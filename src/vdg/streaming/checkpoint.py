"""Run checkpoints for resume (FR-011, NFR-004).

After each chunk is successfully flushed to disk, the checkpoint file is
**atomically** updated with:

- ``run_id``
- ``last_completed_part``
- ``rows_written``
- ``sha256`` and byte size of each completed chunk

If the process is killed mid-run, ``vdg resume <checkpoint.json>`` reads the
file and continues at ``last_completed_part + 1`` with the same seed and
spec. The PCG64 RNG is deterministic, so we replay the row generator and
discard the first ``rows_written`` rows before resuming writes.

On-disk shape (``<output>.checkpoint.json``)::

    {
      "schema_version":      "1",
      "run_id":              "<uuid hex>",
      "created_at":          "<ISO-8601 UTC>",
      "updated_at":          "<ISO-8601 UTC>",
      "spec_path":           "examples/sales_spec.yaml",
      "spec_sha256":         "<64-hex>",
      "output_path":         "out/sales_spec.csv",
      "output_format":       "csv",
      "seed":                12345,
      "chunk_size":          50000,
      "total_rows_expected": 10000000,
      "rows_written":        500000,
      "last_completed_part": 9,
      "chunks": [
        {"part": 0, "rows": 50000, "sha256": "...", "bytes": 1234567},
        ...
      ]
    }

Atomic write contract
---------------------
Every update writes ``<file>.tmp`` then ``os.replace()``s it into place.
``os.replace`` is atomic on POSIX and on NTFS — a crash mid-write leaves
either the old state or the new state, never a half-written file (NFR-004).
"""

from __future__ import annotations

import json
import os
import tempfile
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from vdg.errors import ErrorCode, OutputError

_SCHEMA_VERSION = "1"


def _utc_now_iso() -> str:
    return datetime.now(tz=timezone.utc).isoformat().replace("+00:00", "Z")


def _new_run_id() -> str:
    """Filesystem-safe 32-char hex run identifier."""
    return uuid.uuid4().hex


@dataclass
class ChunkRecord:
    """One completed chunk's metadata. Mirrors the on-disk JSON shape."""

    part: int
    rows: int
    sha256: str
    bytes: int  # noqa: A003 — match the on-disk key exactly


@dataclass
class CheckpointState:
    """In-memory checkpoint state. Serialised verbatim to JSON."""

    schema_version: str
    run_id: str
    created_at: str
    updated_at: str
    spec_path: str
    spec_sha256: str
    output_path: str
    output_format: str
    seed: int
    chunk_size: int
    total_rows_expected: int
    rows_written: int = 0
    last_completed_part: int = -1
    chunks: list[ChunkRecord] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        # ``chunks`` is a list of dataclasses — ``asdict`` already recurses.
        return payload


class Checkpoint:
    """Persists per-run checkpoint state to disk (sidecar JSON).

    Construct one via :meth:`create` for a fresh run, or :meth:`load` to
    resume an existing run. Each successful chunk write calls
    :meth:`record_chunk`, which atomically rewrites the sidecar.
    """

    def __init__(self, path: Path, state: CheckpointState) -> None:
        self.path = path
        self.state = state

    # ------------------------------------------------------------------
    # construction
    # ------------------------------------------------------------------

    @classmethod
    def create(
        cls,
        *,
        output_path: Path,
        spec_path: Path,
        spec_sha256: str,
        seed: int,
        chunk_size: int,
        total_rows_expected: int,
        output_format: str,
        run_id: str | None = None,
    ) -> Checkpoint:
        """Initialise a new checkpoint and write the first sidecar to disk."""
        now = _utc_now_iso()
        state = CheckpointState(
            schema_version=_SCHEMA_VERSION,
            run_id=run_id or _new_run_id(),
            created_at=now,
            updated_at=now,
            spec_path=str(spec_path),
            spec_sha256=spec_sha256,
            output_path=str(output_path),
            output_format=output_format,
            seed=seed,
            chunk_size=chunk_size,
            total_rows_expected=total_rows_expected,
        )
        ckpt = cls(cls.path_for(output_path), state)
        ckpt._flush()
        return ckpt

    @classmethod
    def load(cls, checkpoint_path: Path) -> Checkpoint:
        """Load an existing checkpoint from disk. Raises on missing / corrupt files."""
        if not checkpoint_path.exists():
            raise OutputError(
                f"checkpoint not found: {checkpoint_path}",
                code=ErrorCode.CHECKPOINT_READ_FAILED,
            )
        try:
            raw = checkpoint_path.read_text(encoding="utf-8")
            payload = json.loads(raw)
        except (OSError, json.JSONDecodeError) as exc:
            raise OutputError(
                f"failed to read checkpoint {checkpoint_path}: {exc}",
                code=ErrorCode.CHECKPOINT_READ_FAILED,
            ) from exc

        if not isinstance(payload, dict):
            raise OutputError(
                f"checkpoint at {checkpoint_path} is not a JSON object",
                code=ErrorCode.CHECKPOINT_CORRUPT,
            )

        schema = payload.get("schema_version")
        if schema != _SCHEMA_VERSION:
            raise OutputError(
                f"checkpoint schema_version={schema!r} unsupported "
                f"(expected {_SCHEMA_VERSION!r})",
                code=ErrorCode.CHECKPOINT_CORRUPT,
            )

        try:
            chunks = [
                ChunkRecord(**item) for item in payload.pop("chunks", [])
            ]
            state = CheckpointState(**payload, chunks=chunks)
        except TypeError as exc:
            raise OutputError(
                f"checkpoint at {checkpoint_path} has unexpected fields: {exc}",
                code=ErrorCode.CHECKPOINT_CORRUPT,
            ) from exc

        return cls(checkpoint_path, state)

    # ------------------------------------------------------------------
    # mutation
    # ------------------------------------------------------------------

    def record_chunk(
        self,
        *,
        part: int,
        rows: int,
        sha256: str,
        nbytes: int,
    ) -> None:
        """Append a completed-chunk entry and atomically rewrite the sidecar."""
        if part != self.state.last_completed_part + 1:
            raise OutputError(
                f"chunk part {part} is not sequential after "
                f"{self.state.last_completed_part}",
                code=ErrorCode.CHECKPOINT_WRITE_FAILED,
            )
        if rows < 0 or nbytes < 0:
            raise OutputError(
                f"non-negative rows/bytes required (got rows={rows}, bytes={nbytes})",
                code=ErrorCode.CHECKPOINT_WRITE_FAILED,
            )
        if not isinstance(sha256, str) or len(sha256) != 64:
            raise OutputError(
                f"expected 64-char sha256 digest, got {sha256!r}",
                code=ErrorCode.CHECKPOINT_WRITE_FAILED,
            )

        self.state.chunks.append(
            ChunkRecord(part=part, rows=rows, sha256=sha256, bytes=nbytes)
        )
        self.state.last_completed_part = part
        self.state.rows_written += rows
        self.state.updated_at = _utc_now_iso()
        self._flush()

    # ------------------------------------------------------------------
    # cleanup
    # ------------------------------------------------------------------

    def delete(self) -> None:
        """Remove the checkpoint sidecar after a successful run."""
        try:
            self.path.unlink(missing_ok=True)
        except OSError as exc:
            raise OutputError(
                f"failed to remove checkpoint {self.path}: {exc}",
                code=ErrorCode.CHECKPOINT_WRITE_FAILED,
            ) from exc

    # ------------------------------------------------------------------
    # helpers
    # ------------------------------------------------------------------

    @property
    def run_id(self) -> str:
        return self.state.run_id

    @property
    def rows_written(self) -> int:
        return self.state.rows_written

    @property
    def last_completed_part(self) -> int:
        return self.state.last_completed_part

    @staticmethod
    def path_for(output_path: Path) -> Path:
        """Return ``<output>.checkpoint.json`` regardless of the data suffix."""
        return output_path.with_suffix(output_path.suffix + ".checkpoint.json")

    def _flush(self) -> None:
        """Atomic write — temp file in same dir, then ``os.replace``."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(self.state.to_dict(), indent=2, ensure_ascii=False)
        # ``delete=False`` because we need the file to survive the close() call
        # so ``os.replace`` can move it. Same directory => atomic on POSIX/NTFS.
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=self.path.parent,
                prefix=f".{self.path.name}.",
                suffix=".tmp",
                delete=False,
            ) as tmp:
                tmp.write(payload)
                tmp.flush()
                os.fsync(tmp.fileno())
                tmp_path = Path(tmp.name)
            os.replace(tmp_path, self.path)
        except OSError as exc:
            raise OutputError(
                f"failed to write checkpoint {self.path}: {exc}",
                code=ErrorCode.CHECKPOINT_WRITE_FAILED,
            ) from exc


__all__ = ["Checkpoint", "CheckpointState", "ChunkRecord"]
