"""Typer-based CLI -- the primary user entry point (FR-001, UX-001).

Commands
--------
- ``vdg validate <spec>``  -- schema + semantic validation only (FR-007).
- ``vdg preview  <spec>``  -- 20-row preview to stdout (FR-009, UX-002).
- ``vdg generate <spec>``  -- full streaming generation to file (FR-004, FR-005).
- ``vdg resume   <ckpt>``  -- resume an interrupted run from its checkpoint (FR-011).

The Typer app is exported as ``app`` and wired through ``[project.scripts]``
in ``pyproject.toml`` (entry point: ``vdg = "vdg.cli:app"``).

PowerShell notes
----------------
- Arguments with spaces should be quoted at the shell level (``"path with
  spaces.yaml"``). Typer / Click handle the parsing transparently.
- UTF-8 filenames (Korean etc.) work because Python 3.11+ uses UTF-8 for
  the filesystem on Windows by default (PEP 686). All file I/O in this
  module explicitly passes ``encoding="utf-8"``.
- Exit codes: ``0`` on success, ``2`` on any VDG validation/output error.

Resilience pipeline (FR-011, SEC-002, SEC-004)
----------------------------------------------
Every ``generate`` / ``resume`` run is wrapped in three cross-cutting concerns:

1. ``PIIFilter.scan_input_spec`` runs once before generation begins. The
   default policy rejects any spec whose free-form fields look like real PII.
2. A per-chunk loop hashes each serialized chunk (sha256), writes it to disk,
   then atomically updates the ``<output>.checkpoint.json`` sidecar.
3. ``AuditLogger`` emits ``run.started`` / ``chunk.written`` / ``run.completed``
   / ``run.failed`` / ``run.resumed`` events for every state transition.
"""

from __future__ import annotations

import hashlib
import json
import time
from collections.abc import Iterable, Iterator
from itertools import islice
from pathlib import Path
from typing import Any

import typer
import yaml

from vdg import __version__
from vdg.engine.seed_manager import SeedManager
from vdg.errors import ErrorCode, OutputError, VDGError
from vdg.errors import ValidationError as VDGValidationError
from vdg.formatters.csv_formatter import CSVFormatter
from vdg.formatters.markdown_formatter import MarkdownFormatter, render_markdown_table
from vdg.metadata.recorder import MetadataRecorder
from vdg.observability.audit import AuditLogger
from vdg.schemas.input_spec import InputSpec
from vdg.streaming.checkpoint import Checkpoint
from vdg.streaming.chunker import chunk_rows
from vdg.streaming.generator import generate_rows
from vdg.validators.input_validator import InputValidator
from vdg.validators.pii_filter import PIIFilter
from vdg.validators.semantic_validator import SemanticValidator

PREVIEW_DEFAULT_ROWS = 20
# Per-chunk row budget. Tuned so the in-memory chunk buffer + its serialized
# bytes stay well under 100 MB at 20 columns -- comfortably below NFR-003's
# 1 GB ceiling (see scripts/load_test_10m.py for the actual measurement).
_DEFAULT_GENERATE_CHUNK_SIZE = 50_000

app = typer.Typer(
    name="vdg",
    help="Virtual Data Generator Agent -- spec-driven synthetic data.",
    no_args_is_help=True,
    pretty_exceptions_enable=False,  # we render our own [VDG-Exxx] messages
)


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


def _load_spec(path: Path) -> dict[str, Any]:
    """Read a YAML or JSON spec file. Returns the parsed dict.

    Format is decided by the file extension. Parse failures are wrapped as
    :class:`OutputError` with a VDG-Exxx code so the CLI prints a consistent
    one-line error.
    """
    text = path.read_text(encoding="utf-8")
    suffix = path.suffix.lower()
    if suffix in {".yaml", ".yml"}:
        try:
            data = yaml.safe_load(text)
        except yaml.YAMLError as exc:
            raise OutputError(
                f"failed to parse YAML {path}: {exc}",
                code=ErrorCode.INVALID_VALUE,
            ) from exc
    elif suffix == ".json":
        try:
            data = json.loads(text)
        except json.JSONDecodeError as exc:
            raise OutputError(
                f"failed to parse JSON {path}: {exc}",
                code=ErrorCode.INVALID_VALUE,
            ) from exc
    else:
        raise OutputError(
            f"unsupported spec file extension: {path.suffix} (use .yaml / .yml / .json)",
            code=ErrorCode.INVALID_TYPE,
        )

    if not isinstance(data, dict):
        raise OutputError(
            f"spec file must contain a mapping at the top level, got {type(data).__name__}",
            code=ErrorCode.INVALID_TYPE,
        )
    return data


def _validate_full(spec_path: Path, *, pii_filter: PIIFilter | None = None) -> InputSpec:
    """Tier 1 (Pydantic) + Tier 2 (semantic) + Tier 3 (PII) validation."""
    raw = _load_spec(spec_path)
    input_spec = InputValidator().validate(raw)
    SemanticValidator().validate(input_spec)
    if pii_filter is not None:
        pii_filter.scan_input_spec(input_spec)
    return input_spec


def _sha256_file(path: Path) -> str:
    """Stream-hash a file. Used to detect spec drift between generate and resume."""
    hasher = hashlib.sha256()
    with open(path, "rb") as fp:
        for block in iter(lambda: fp.read(1 << 20), b""):
            hasher.update(block)
    return hasher.hexdigest()


def _print_error(exc: Exception) -> None:
    """Render an error to stderr in the canonical VDG one-line-per-cause format."""
    if isinstance(exc, VDGValidationError):
        typer.echo(exc.format_all(), err=True)
    elif isinstance(exc, VDGError):
        typer.echo(str(exc), err=True)
    else:
        typer.echo(f"[VDG-E999] unexpected error: {exc}", err=True)


def _stream_csv_with_checkpoint(
    *,
    input_spec: InputSpec,
    seed: int,
    output_path: Path,
    chunk_size: int,
    row_iter: Iterator[dict[str, Any]],
    checkpoint: Checkpoint,
    recorder: MetadataRecorder,
    audit: AuditLogger,
    starting_part: int = 0,
    rows_already_written: int = 0,
    mode: str = "wb",
) -> int:
    """Write ``row_iter`` to CSV in chunks. Hash + checkpoint + audit per chunk.

    Returns the total rows written across **this call** (does not include
    ``rows_already_written``). The caller can sum the two to get a running
    total of rows on disk.

    ``mode`` is the file open mode for the first chunk -- ``"wb"`` for a
    fresh run (truncates), ``"ab"`` for resume (preserves prior chunks).
    Subsequent chunks always open in ``"ab"``.
    """
    fieldnames = [col.name for col in input_spec.column_definitions]
    formatter = CSVFormatter()

    rows_this_call = 0
    current_mode = mode
    write_header = (mode == "wb")

    for relative_idx, chunk in enumerate(
        chunk_rows(row_iter, chunk_size=chunk_size)
    ):
        part = starting_part + relative_idx
        data = formatter.serialize_chunk(
            chunk,
            fieldnames=fieldnames,
            write_header=write_header and relative_idx == 0,
        )
        try:
            with open(output_path, current_mode) as fp:
                fp.write(data)
        except OSError as exc:
            raise OutputError(
                f"failed to write CSV at {output_path}: {exc}",
                code=ErrorCode.OUTPUT_WRITE_FAILED,
            ) from exc

        chunk_sha = hashlib.sha256(data).hexdigest()
        rows_this_call += len(chunk)
        checkpoint.record_chunk(
            part=part, rows=len(chunk), sha256=chunk_sha, nbytes=len(data)
        )
        recorder.record_chunk(
            part=part,
            rows=len(chunk),
            path=str(output_path),
            sha256=chunk_sha,
        )
        audit.record_chunk_written(
            run_id=checkpoint.run_id,
            part=part,
            rows=len(chunk),
            sha256=chunk_sha,
            output_path=str(output_path),
        )
        # After the first chunk, always append (never re-truncate).
        current_mode = "ab"
        write_header = False

    return rows_this_call


# ---------------------------------------------------------------------------
# commands
# ---------------------------------------------------------------------------


@app.command("validate")
def cmd_validate(
    spec: Path = typer.Argument(
        ...,
        exists=True,
        file_okay=True,
        dir_okay=False,
        readable=True,
        help="Path to a YAML or JSON spec file.",
    ),
    no_pii_check: bool = typer.Option(
        False,
        "--no-pii-check",
        help="Skip the PII scan (SEC-002). For testing only.",
    ),
) -> None:
    """Validate an input spec without generating data."""
    try:
        pii = None if no_pii_check else PIIFilter()
        input_spec = _validate_full(spec, pii_filter=pii)
    except typer.Exit:
        raise
    except VDGError as exc:
        _print_error(exc)
        raise typer.Exit(2) from exc
    except Exception as exc:  # noqa: BLE001 -- final user-facing safety net
        _print_error(exc)
        raise typer.Exit(2) from exc

    typer.echo(
        f"[OK] spec valid: {input_spec.column_count} columns "
        f"x {input_spec.row_count} rows, format={input_spec.output_format}"
    )


@app.command("preview")
def cmd_preview(
    spec: Path = typer.Argument(
        ...,
        exists=True,
        file_okay=True,
        dir_okay=False,
        readable=True,
        help="Path to a YAML or JSON spec file.",
    ),
    rows: int = typer.Option(
        PREVIEW_DEFAULT_ROWS,
        "--rows",
        "-n",
        min=1,
        max=1000,
        help="Number of preview rows (capped at spec.row_count).",
    ),
) -> None:
    """Show a small Markdown-table preview to stdout (FR-009, UX-002)."""
    try:
        input_spec = _validate_full(spec, pii_filter=PIIFilter())
        preview_size = min(rows, input_spec.row_count)
        preview_spec = input_spec.model_copy(update={"row_count": preview_size})
        seed = SeedManager().resolve(input_spec.seed)
        sample_rows = list(generate_rows(preview_spec, seed))
    except typer.Exit:
        raise
    except VDGError as exc:
        _print_error(exc)
        raise typer.Exit(2) from exc
    except Exception as exc:  # noqa: BLE001
        _print_error(exc)
        raise typer.Exit(2) from exc

    # Q-004: counts 모드 컬럼이 있으면 미리보기 결과가 본 생성 첫 N행과 다를 수 있음을 경고.
    # counts 컬럼은 row_count에 의존해 배열을 사전 셔플하므로 preview_spec(row_count=N)과
    # full_spec(row_count=M)에서 RNG 소비 순서가 달라진다.
    if any(col.counts is not None for col in input_spec.column_definitions):
        typer.echo(
            "⚠ 이 스펙은 counts 모드 컬럼을 포함하여 미리보기가 본 생성과 일치하지 않을 수 있습니다",
            err=True,
        )
    typer.echo(render_markdown_table(sample_rows))


@app.command("generate")
def cmd_generate(
    spec: Path = typer.Argument(
        ...,
        exists=True,
        file_okay=True,
        dir_okay=False,
        readable=True,
        help="Path to a YAML or JSON spec file.",
    ),
    output_dir: Path = typer.Option(
        Path("out"),
        "--output-dir",
        "-o",
        file_okay=False,
        dir_okay=True,
        writable=True,
        help="Directory where the output file and sidecar are written.",
    ),
    no_preview: bool = typer.Option(
        False,
        "--no-preview",
        help="Skip the preview display and confirmation prompt entirely.",
    ),
    yes: bool = typer.Option(
        False,
        "--yes",
        "-y",
        help="Show the preview but auto-confirm (useful for CI / PowerShell scripts).",
    ),
    chunk_size: int = typer.Option(
        _DEFAULT_GENERATE_CHUNK_SIZE,
        "--chunk-size",
        min=1,
        help="Rows per write batch (FR-011, NFR-003). Lower = smaller RAM, more checkpoints.",
    ),
    keep_checkpoint: bool = typer.Option(
        False,
        "--keep-checkpoint",
        help="Retain the .checkpoint.json sidecar after a successful run (debug aid).",
    ),
) -> None:
    """Run full streaming generation. Default flow: preview -> confirm -> write."""
    audit = AuditLogger()
    run_id: str | None = None
    output_path: Path | None = None
    start_time = time.monotonic()
    checkpoint: Checkpoint | None = None
    try:
        input_spec = _validate_full(spec, pii_filter=PIIFilter())
        seed = SeedManager().resolve(input_spec.seed)

        # ---------- preview gate (FR-009, UX-002) ----------
        if not no_preview:
            preview_size = min(PREVIEW_DEFAULT_ROWS, input_spec.row_count)
            preview_spec = input_spec.model_copy(update={"row_count": preview_size})
            preview_rows = list(generate_rows(preview_spec, seed))
            typer.echo("--- preview ---")
            typer.echo(render_markdown_table(preview_rows))
            typer.echo("--- end preview ---")
            if not yes:
                if not typer.confirm("Proceed with full generation?", default=True):
                    typer.echo("Aborted.")
                    raise typer.Exit(0)

        # ---------- output paths ----------
        output_dir.mkdir(parents=True, exist_ok=True)
        extension = ".csv" if input_spec.output_format == "csv" else ".md"
        output_path = output_dir / f"{spec.stem}{extension}"

        # ---------- metadata + write ----------
        recorder = MetadataRecorder(vdg_version=__version__)
        recorder.start(input_spec, seed)

        if input_spec.output_format == "csv":
            spec_sha = _sha256_file(spec)
            checkpoint = Checkpoint.create(
                output_path=output_path,
                spec_path=spec,
                spec_sha256=spec_sha,
                seed=seed,
                chunk_size=chunk_size,
                total_rows_expected=input_spec.row_count,
                output_format="csv",
            )
            run_id = checkpoint.run_id
            audit.record_run_started(
                run_id=run_id,
                seed=seed,
                row_count=input_spec.row_count,
                output_path=str(output_path),
                output_format="csv",
                spec_path=str(spec),
            )
            total = _stream_csv_with_checkpoint(
                input_spec=input_spec,
                seed=seed,
                output_path=output_path,
                chunk_size=chunk_size,
                row_iter=generate_rows(input_spec, seed),
                checkpoint=checkpoint,
                recorder=recorder,
                audit=audit,
                mode="wb",
            )
        else:
            # Markdown writes the HTML metadata comment at the top, so we
            # produce a provisional metadata snapshot using spec.row_count
            # (the expected count). The sidecar JSON below carries the
            # authoritative actual ``row_count`` returned by the formatter.
            # Markdown chunking is not safe (would re-emit header rows), so
            # resume support is CSV-only -- record a synthetic run for audit
            # only, no checkpoint file.
            run_id = "md-" + spec.stem
            audit.record_run_started(
                run_id=run_id,
                seed=seed,
                row_count=input_spec.row_count,
                output_path=str(output_path),
                output_format="markdown",
                spec_path=str(spec),
            )
            provisional = recorder.build(row_count=input_spec.row_count)
            total = MarkdownFormatter().write_rows(
                generate_rows(input_spec, seed),
                output_path,
                metadata=provisional,
            )

        metadata = recorder.build(row_count=total)
        sidecar = recorder.write_sidecar(metadata, output_path)

        duration = time.monotonic() - start_time
        audit.record_run_completed(
            run_id=run_id or "<unknown>",
            rows_written=total,
            output_path=str(output_path),
            duration_seconds=duration,
        )
        if checkpoint is not None and not keep_checkpoint:
            checkpoint.delete()
    except typer.Exit:
        raise
    except VDGError as exc:
        audit.record_run_failed(
            run_id=run_id,
            error_code=exc.code.value,
            message=exc.raw_message,
            output_path=str(output_path) if output_path else None,
        )
        _print_error(exc)
        raise typer.Exit(2) from exc
    except Exception as exc:  # noqa: BLE001
        audit.record_run_failed(
            run_id=run_id,
            error_code=ErrorCode.UNKNOWN.value,
            message=str(exc),
            output_path=str(output_path) if output_path else None,
        )
        _print_error(exc)
        raise typer.Exit(2) from exc

    typer.echo(f"[OK] {total} rows written to {output_path}")
    typer.echo(f"     metadata: {sidecar}")


@app.command("resume")
def cmd_resume(
    checkpoint_path: Path = typer.Argument(
        ...,
        exists=True,
        file_okay=True,
        dir_okay=False,
        readable=True,
        help="Path to a <output>.checkpoint.json file produced by a prior generate run.",
    ),
    keep_checkpoint: bool = typer.Option(
        False,
        "--keep-checkpoint",
        help="Retain the .checkpoint.json sidecar after a successful resume (debug aid).",
    ),
    dry_run: bool = typer.Option(
        False,
        "--dry-run",
        help=(
            "Print the resume plan (which chunk would be next, how many rows remain) "
            "and exit. No bytes are written to disk and no audit events are emitted "
            "for the would-be run. Pre-flight checks (spec drift, missing output) "
            "still run and still exit 2 on failure."
        ),
    ),
) -> None:
    """Resume an interrupted run from its checkpoint sidecar (FR-011)."""
    audit = AuditLogger()
    start_time = time.monotonic()
    checkpoint: Checkpoint | None = None
    output_path: Path | None = None
    run_id: str | None = None
    try:
        checkpoint = Checkpoint.load(checkpoint_path)
        run_id = checkpoint.run_id
        output_path = Path(checkpoint.state.output_path)
        spec_path = Path(checkpoint.state.spec_path)

        if checkpoint.state.output_format != "csv":
            raise OutputError(
                f"resume is only supported for CSV output, got "
                f"{checkpoint.state.output_format!r}",
                code=ErrorCode.RESUME_UNSUPPORTED_FORMAT,
            )

        if not spec_path.exists():
            raise OutputError(
                f"spec file referenced by checkpoint no longer exists: {spec_path}",
                code=ErrorCode.CHECKPOINT_CORRUPT,
            )
        if not output_path.exists():
            raise OutputError(
                f"output file referenced by checkpoint no longer exists: {output_path}",
                code=ErrorCode.OUTPUT_FILE_MISSING,
            )

        # Spec drift check -- generation is only safe to resume against the
        # exact spec that produced the checkpoint (same column shape, same
        # bounds, same seed).
        actual_sha = _sha256_file(spec_path)
        if actual_sha != checkpoint.state.spec_sha256:
            audit.record_spec_changed(
                run_id=run_id,
                spec_path=str(spec_path),
                expected_sha256=checkpoint.state.spec_sha256,
                actual_sha256=actual_sha,
            )
            raise OutputError(
                f"spec file {spec_path} has changed since the run started "
                f"(checkpoint sha256 != current sha256). Restart with `vdg generate`.",
                code=ErrorCode.SPEC_HASH_MISMATCH,
            )

        input_spec = _validate_full(spec_path, pii_filter=PIIFilter())

        rows_already = checkpoint.rows_written
        remaining = input_spec.row_count - rows_already
        if remaining <= 0:
            if dry_run:
                typer.echo(
                    f"[DRY RUN] checkpoint already at {rows_already}/"
                    f"{input_spec.row_count} rows -- resume would be a no-op. "
                    f"No files modified."
                )
                return
            typer.echo(
                f"[OK] checkpoint already at {rows_already}/{input_spec.row_count} "
                f"rows -- nothing to do."
            )
            if not keep_checkpoint:
                checkpoint.delete()
            return

        if dry_run:
            _print_resume_plan(
                checkpoint=checkpoint,
                input_spec=input_spec,
                output_path=output_path,
                rows_already=rows_already,
                remaining=remaining,
            )
            return

        audit.record_run_resumed(
            run_id=run_id,
            from_part=checkpoint.last_completed_part + 1,
            rows_already_written=rows_already,
            output_path=str(output_path),
        )

        # Rebuild the deterministic stream from seed 0; discard the first
        # ``rows_already`` rows so the RNG state matches where we left off.
        # PCG64 reproduces the exact same draws every time (KPI-005), so this
        # restores the post-chunk-N state without persisting RNG state itself.
        gen = generate_rows(input_spec, checkpoint.state.seed)
        _exhaust(islice(gen, rows_already))

        recorder = MetadataRecorder(vdg_version=__version__)
        recorder.start(input_spec, checkpoint.state.seed)
        # Replay already-flushed chunks into the recorder so the final sidecar
        # JSON contains every chunk's hash (FR-006 + FR-011 coupling).
        for prior in checkpoint.state.chunks:
            recorder.record_chunk(
                part=prior.part,
                rows=prior.rows,
                path=str(output_path),
                sha256=prior.sha256,
            )

        added = _stream_csv_with_checkpoint(
            input_spec=input_spec,
            seed=checkpoint.state.seed,
            output_path=output_path,
            chunk_size=checkpoint.state.chunk_size,
            row_iter=gen,
            checkpoint=checkpoint,
            recorder=recorder,
            audit=audit,
            starting_part=checkpoint.last_completed_part + 1,
            rows_already_written=rows_already,
            mode="ab",  # never truncate the existing CSV
        )

        total = rows_already + added
        metadata = recorder.build(row_count=total)
        sidecar = recorder.write_sidecar(metadata, output_path)

        duration = time.monotonic() - start_time
        audit.record_run_completed(
            run_id=run_id,
            rows_written=total,
            output_path=str(output_path),
            duration_seconds=duration,
        )
        if not keep_checkpoint:
            checkpoint.delete()
    except typer.Exit:
        raise
    except VDGError as exc:
        audit.record_run_failed(
            run_id=run_id,
            error_code=exc.code.value,
            message=exc.raw_message,
            output_path=str(output_path) if output_path else None,
        )
        _print_error(exc)
        raise typer.Exit(2) from exc
    except Exception as exc:  # noqa: BLE001
        audit.record_run_failed(
            run_id=run_id,
            error_code=ErrorCode.UNKNOWN.value,
            message=str(exc),
            output_path=str(output_path) if output_path else None,
        )
        _print_error(exc)
        raise typer.Exit(2) from exc

    typer.echo(
        f"[OK] resumed -- now {total} rows written to {output_path}"
    )
    typer.echo(f"     metadata: {sidecar}")


def _exhaust(it: Iterable[Any]) -> None:
    """Walk an iterator to completion, discarding values. O(1) memory."""
    for _ in it:
        pass


def _print_resume_plan(
    *,
    checkpoint: Checkpoint,
    input_spec: InputSpec,
    output_path: Path,
    rows_already: int,
    remaining: int,
) -> None:
    """Render a `--dry-run` preview of what `vdg resume` would do.

    All pre-flight checks (spec drift, missing output, format support) have
    already passed by the time this is called -- we are reporting an
    actually-executable plan, not just a wish.
    """
    chunk_size = checkpoint.state.chunk_size
    next_part = checkpoint.last_completed_part + 1
    chunks_on_disk = len(checkpoint.state.chunks)
    bytes_on_disk = sum(c.bytes for c in checkpoint.state.chunks)
    # Best-effort estimates -- the final chunk may be short, but that's
    # within rounding noise for a plan display.
    full_chunks_remaining = remaining // chunk_size
    tail_rows = remaining - full_chunks_remaining * chunk_size
    chunks_remaining = full_chunks_remaining + (1 if tail_rows else 0)
    avg_bytes_per_row = (bytes_on_disk / rows_already) if rows_already else 0.0
    est_remaining_bytes = int(avg_bytes_per_row * remaining)

    pct = (rows_already / input_spec.row_count) * 100.0

    typer.echo("[DRY RUN] resume plan")
    typer.echo(f"  run_id:                 {checkpoint.run_id}")
    typer.echo(f"  spec:                   {checkpoint.state.spec_path} (sha256 OK)")
    typer.echo(f"  output:                 {output_path}")
    typer.echo(f"  output format:          {checkpoint.state.output_format}")
    typer.echo(f"  chunk size:             {chunk_size:,}")
    typer.echo(f"  chunks already on disk: {chunks_on_disk} (parts 0..{next_part - 1})")
    typer.echo(
        f"  rows already written:   {rows_already:,} / {input_spec.row_count:,} "
        f"({pct:.1f}%)"
    )
    typer.echo(f"  bytes already on disk:  {bytes_on_disk:,} B")
    typer.echo(f"  -- if resumed now --")
    typer.echo(f"  would resume from part: {next_part}")
    typer.echo(
        f"  remaining rows:         {remaining:,} "
        f"(~{chunks_remaining:,} more chunks)"
    )
    if rows_already > 0:
        typer.echo(f"  est. remaining bytes:   ~{est_remaining_bytes:,} B")
    typer.echo("  no files were modified; no audit events emitted.")
