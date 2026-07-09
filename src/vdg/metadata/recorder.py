"""MetadataRecorder — builds and persists OutputMetadata (FR-006, SEC-003).

Q-002 OPEN: 산출물 보관 기간/삭제 정책 대기 (보안·플랫폼 팀 합의 필요)
  잠정 방침: VDG 도구는 파일 생성만 담당하며 삭제·보관 정책을 강제하지 않음.
             운영 인프라(스토리지 TTL, 아카이브 정책)에 위임.
  결정 완료 시: lifecycle_policy() 메서드를 추가해 만료된 파일 삭제를 지원할 것.

Lifecycle::

    recorder = MetadataRecorder(vdg_version="0.1.0")
    recorder.start(input_spec, seed)
    # ... write data ...
    # for chunk in chunks:  recorder.record_chunk(part=i, rows=..., path=..., sha256=...)
    metadata = recorder.build(row_count=total_rows_written)
    sidecar_path = recorder.write_sidecar(metadata, output_path)

Captured per run
----------------
- ``vdg_version``         — set at construction time.
- ``generated_at``        — UTC timestamp recorded at :meth:`start`.
- ``seed``                — the resolved seed from :class:`SeedManager`.
- ``row_count``           — final actual rows written; passed to :meth:`build`.
- ``column_count``        — derived from the spec.
- ``output_format``       — taken from the spec.
- ``synthetic: true``     — hardcoded by :class:`OutputMetadata` (SEC-003).
- ``chunks``              — per-chunk summaries appended via :meth:`record_chunk`.
- ``input_spec``          — full snapshot of the user's spec.
- ``duration_seconds``    — computed at :meth:`build` from ``start`` to now.

Sidecar location
----------------
For ``output_path = foo/bar.csv`` the sidecar is ``foo/bar.meta.json`` — the
data file's suffix is replaced with ``.meta.json``. Matches the convention
documented in Implementation Notes §7.1.
"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from vdg.errors import ErrorCode, OutputError
from vdg.schemas.input_spec import InputSpec
from vdg.schemas.output_metadata import ChunkInfo, OutputMetadata


def _now_utc() -> datetime:
    return datetime.now(tz=timezone.utc)


class MetadataRecorder:
    """Builds the metadata document and writes it to disk."""

    def __init__(self, vdg_version: str) -> None:
        if not vdg_version:
            raise OutputError(
                "vdg_version is required",
                code=ErrorCode.MISSING_REQUIRED_FIELD,
            )
        self._vdg_version = vdg_version
        self._reset()

    def _reset(self) -> None:
        self._start_time: datetime | None = None
        self._spec: InputSpec | None = None
        self._seed: int | None = None
        self._chunks: list[ChunkInfo] = []

    # ------------------------------------------------------------------
    # lifecycle
    # ------------------------------------------------------------------

    def start(self, spec: InputSpec, seed: int) -> None:
        """Begin a run — record start time, spec, and resolved seed."""
        if not isinstance(spec, InputSpec):
            raise OutputError(
                f"spec must be an InputSpec, got {type(spec).__name__}",
                code=ErrorCode.INVALID_TYPE,
            )
        if not isinstance(seed, int) or isinstance(seed, bool) or seed < 0:
            raise OutputError(
                f"seed must be a non-negative int, got {seed!r}",
                code=ErrorCode.INVALID_TYPE,
            )
        self._reset()
        self._start_time = _now_utc()
        self._spec = spec
        self._seed = seed

    def record_chunk(
        self,
        *,
        part: int,
        rows: int,
        path: str,
        sha256: str | None = None,
    ) -> None:
        """Append one chunk's summary. Validates via :class:`ChunkInfo`."""
        self._ensure_started()
        self._chunks.append(
            ChunkInfo(part=part, rows=rows, path=path, sha256=sha256)
        )

    def build(self, row_count: int) -> OutputMetadata:
        """Finalize metadata. ``row_count`` is the actual rows written."""
        self._ensure_started()
        assert self._start_time is not None  # for type-checker
        assert self._spec is not None
        assert self._seed is not None

        duration = (_now_utc() - self._start_time).total_seconds()
        return OutputMetadata(
            vdg_version=self._vdg_version,
            generated_at=self._start_time,
            seed=self._seed,
            row_count=row_count,
            column_count=len(self._spec.column_definitions),
            output_format=self._spec.output_format,
            chunks=list(self._chunks),
            input_spec=self._spec,
            duration_seconds=duration,
        )

    def write_sidecar(self, metadata: OutputMetadata, output_path: Path) -> Path:
        """Write the metadata JSON sidecar next to ``output_path``. Returns its path."""
        sidecar = self.sidecar_path(output_path)
        try:
            sidecar.parent.mkdir(parents=True, exist_ok=True)
            sidecar.write_text(
                metadata.model_dump_json(indent=2),
                encoding="utf-8",
            )
        except OSError as exc:
            raise OutputError(
                f"failed to write metadata sidecar at {sidecar}: {exc}",
                code=ErrorCode.UNKNOWN,
            ) from exc
        return sidecar

    # ------------------------------------------------------------------
    # helpers
    # ------------------------------------------------------------------

    @staticmethod
    def sidecar_path(output_path: Path) -> Path:
        """Return the canonical sidecar path: ``foo/bar.csv`` → ``foo/bar.meta.json``."""
        return output_path.with_suffix(".meta.json")

    def _ensure_started(self) -> None:
        if self._start_time is None:
            raise OutputError(
                "MetadataRecorder.start() must be called before this operation",
                code=ErrorCode.UNKNOWN,
            )


__all__ = ["MetadataRecorder"]
