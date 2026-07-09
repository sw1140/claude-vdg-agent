"""Audit log (SEC-004).

Records security-relevant facts for every run, **separately** from the normal
operational log. Each call writes exactly one JSON line so downstream tooling
(SIEMs, log shippers) can ingest the stream with ``jq -c`` or equivalent.

Captured events
---------------
- ``run.started``    — a generation run begins.
- ``run.completed``  — a generation run finishes successfully.
- ``run.failed``     — a generation run aborts with an error.
- ``run.resumed``    — a resume picks up an interrupted run.
- ``chunk.written``  — one chunk has been flushed to disk (rows + sha256).
- ``spec.changed``   — a spec hash mismatch was detected on resume.
- ``pii.blocked``    — the PII filter rejected user-supplied context.

Output destination
------------------
Controlled by the ``VDG_AUDIT_LOG`` environment variable:

- ``stdout`` (default) — write to ``sys.stdout``.
- ``stderr``           — write to ``sys.stderr``.
- ``<file path>``      — append to the given file, one JSON object per line.

The stream is **always-on**: it ignores log-level filtering. Failures while
writing the audit line do **not** raise; they fall back to ``stderr`` so the
calling code path is never blocked by a logging hiccup (SEC-004).
"""

from __future__ import annotations

import json
import os
import sys
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, TextIO

_AUDIT_ENV = "VDG_AUDIT_LOG"
_DEFAULT_DESTINATION = "stdout"

# Module-level lock so concurrent record_*() calls do not interleave bytes
# in the underlying file/stream — audit lines must remain JSONL-parseable.
_LOCK = threading.Lock()


def _utc_now_iso() -> str:
    """Return the current UTC time as an ISO-8601 string with ``Z`` suffix."""
    return datetime.now(tz=timezone.utc).isoformat().replace("+00:00", "Z")


class AuditLogger:
    """Emits audit events as JSONL. Always-on; level filters do not apply.

    Resolution of the destination is per-instance: the destination is captured
    at construction time, not on every write. This matches the unit-test
    pattern of constructing one logger per test and inspecting its output.
    """

    def __init__(self, destination: str | None = None) -> None:
        # Explicit argument wins; otherwise consult the env var.
        self._destination = destination or os.environ.get(
            _AUDIT_ENV, _DEFAULT_DESTINATION
        )

    # ------------------------------------------------------------------
    # public event API
    # ------------------------------------------------------------------

    def record_run_started(
        self,
        *,
        run_id: str,
        seed: int,
        row_count: int,
        output_path: str,
        output_format: str,
        spec_path: str | None = None,
        caller: str | None = None,
    ) -> None:
        """Emit a ``run.started`` event when generation begins."""
        self._emit(
            event="run.started",
            run_id=run_id,
            seed=seed,
            row_count=row_count,
            output_path=output_path,
            output_format=output_format,
            spec_path=spec_path,
            caller=self._resolve_caller(caller),
        )

    def record_run_completed(
        self,
        *,
        run_id: str,
        rows_written: int,
        output_path: str,
        duration_seconds: float,
    ) -> None:
        """Emit a ``run.completed`` event when generation finishes."""
        self._emit(
            event="run.completed",
            run_id=run_id,
            rows_written=rows_written,
            output_path=output_path,
            duration_seconds=round(duration_seconds, 6),
        )

    def record_run_failed(
        self,
        *,
        run_id: str | None,
        error_code: str,
        message: str,
        output_path: str | None = None,
    ) -> None:
        """Emit a ``run.failed`` event when generation aborts."""
        self._emit(
            event="run.failed",
            run_id=run_id,
            error_code=error_code,
            message=message,
            output_path=output_path,
        )

    def record_run_resumed(
        self,
        *,
        run_id: str,
        from_part: int,
        rows_already_written: int,
        output_path: str,
        caller: str | None = None,
    ) -> None:
        """Emit a ``run.resumed`` event when resuming an interrupted run."""
        self._emit(
            event="run.resumed",
            run_id=run_id,
            from_part=from_part,
            rows_already_written=rows_already_written,
            output_path=output_path,
            caller=self._resolve_caller(caller),
        )

    def record_chunk_written(
        self,
        *,
        run_id: str,
        part: int,
        rows: int,
        sha256: str,
        output_path: str,
    ) -> None:
        """Emit a ``chunk.written`` event after one chunk is flushed."""
        self._emit(
            event="chunk.written",
            run_id=run_id,
            part=part,
            rows=rows,
            sha256=sha256,
            output_path=output_path,
        )

    def record_spec_changed(
        self,
        *,
        run_id: str,
        spec_path: str,
        expected_sha256: str,
        actual_sha256: str,
    ) -> None:
        """Emit a ``spec.changed`` event when resume detects spec drift."""
        self._emit(
            event="spec.changed",
            run_id=run_id,
            spec_path=spec_path,
            expected_sha256=expected_sha256,
            actual_sha256=actual_sha256,
        )

    def record_pii_blocked(
        self,
        *,
        location: str,
        kinds: list[str],
        caller: str | None = None,
    ) -> None:
        """Emit a ``pii.blocked`` event when the PII filter rejects input."""
        self._emit(
            event="pii.blocked",
            location=location,
            kinds=sorted(set(kinds)),
            caller=self._resolve_caller(caller),
        )

    def record_cache_hit(
        self,
        *,
        column: str,
        dtype: str,
        key_prefix: str,
    ) -> None:
        """Emit a ``cache.hit`` event when an LLM value is served from cache (R-001)."""
        self._emit(
            event="cache.hit",
            column=column,
            dtype=dtype,
            key_prefix=key_prefix,
        )

    def record_cache_miss(
        self,
        *,
        column: str,
        dtype: str,
        key_prefix: str,
    ) -> None:
        """Emit a ``cache.miss`` event when no cached LLM value exists (R-001)."""
        self._emit(
            event="cache.miss",
            column=column,
            dtype=dtype,
            key_prefix=key_prefix,
        )

    def record_llm_fallback(
        self,
        *,
        column: str,
        error_type: str,
        row_index: int | None = None,
    ) -> None:
        """Emit an ``llm.fallback`` event when LLM call fails and rule-based fallback is used."""
        self._emit(
            event="llm.fallback",
            column=column,
            error_type=error_type,
            row_index=row_index,
        )

    def record_llm_call(
        self,
        *,
        column: str,
        batch_size: int,
        input_tokens: int,
        output_tokens: int,
        model: str | None = None,
        cache_hits_preceding: int = 0,
    ) -> None:
        """Emit an ``llm.call`` event recording real API usage for one batch.

        Args:
            column:               Column name being generated.
            batch_size:           Number of values requested in this batch.
            input_tokens:         Prompt tokens consumed (from ``message.usage``).
            output_tokens:        Completion tokens produced (from ``message.usage``).
            model:                Model ID used (e.g. ``"claude-sonnet-5"``).
            cache_hits_preceding: Cache hits that occurred before this LLM call
                                  within the same ``pre_generate_column`` invocation
                                  (i.e. how many rows were served from cache before
                                  this batch of misses triggered an API call).
        """
        self._emit(
            event="llm.call",
            column=column,
            batch_size=batch_size,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            model=model,
            cache_hits_preceding=cache_hits_preceding,
        )

    # ------------------------------------------------------------------
    # internals
    # ------------------------------------------------------------------

    def _emit(self, *, event: str, **fields: Any) -> None:
        """Write one JSON line. Never raises — audit must not block callers."""
        payload: dict[str, Any] = {
            "ts": _utc_now_iso(),
            "event": event,
        }
        for k, v in fields.items():
            if v is not None:
                payload[k] = v
        try:
            line = json.dumps(payload, ensure_ascii=False, sort_keys=False)
        except (TypeError, ValueError):
            # Last-resort serialization — never let an unserializable payload
            # silence the audit channel.
            line = json.dumps(
                {"ts": payload["ts"], "event": event, "_error": "serialize_failed"}
            )
        self._write_line(line)

    def _write_line(self, line: str) -> None:
        with _LOCK:
            try:
                stream = self._open_stream()
            except (OSError, ValueError) as exc:
                # ValueError catches embedded-NUL paths and similar parsing
                # failures that bypass OSError on Windows.
                self._fallback_write(line, f"open_failed: {exc}")
                return
            try:
                stream.write(line + "\n")
                stream.flush()
            except (OSError, ValueError) as exc:
                self._fallback_write(line, f"write_failed: {exc}")
            finally:
                self._close_if_owned(stream)

    def _open_stream(self) -> TextIO:
        dest = self._destination
        if dest == "stdout":
            return sys.stdout
        if dest == "stderr":
            return sys.stderr
        path = Path(dest)
        path.parent.mkdir(parents=True, exist_ok=True)
        return open(path, "a", encoding="utf-8")  # noqa: SIM115 — closed in _close_if_owned

    def _close_if_owned(self, stream: TextIO) -> None:
        # Only close streams we opened ourselves — never stdout/stderr.
        if stream is sys.stdout or stream is sys.stderr:
            return
        try:
            stream.close()
        except OSError:
            pass

    def _fallback_write(self, original_line: str, reason: str) -> None:
        """Last-resort write to stderr if the configured destination is broken."""
        try:
            sys.stderr.write(
                json.dumps(
                    {
                        "ts": _utc_now_iso(),
                        "event": "audit.fallback",
                        "reason": reason,
                        "payload": original_line,
                    }
                )
                + "\n"
            )
            sys.stderr.flush()
        except Exception:  # noqa: BLE001 — absolute final safety net
            pass

    @staticmethod
    def _resolve_caller(explicit: str | None) -> str:
        """Resolve a caller identity for audit fields.

        Falls back to ``USERNAME`` / ``USER`` env vars. SEC-001 wiring (SSO)
        will replace this once authentication is finalised.
        """
        if explicit:
            return explicit
        return (
            os.environ.get("USERNAME")
            or os.environ.get("USER")
            or "unknown"
        )


__all__ = ["AuditLogger"]
