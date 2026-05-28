"""structlog configuration (NFR-008, FR-013).

Event schema (Implementation Notes §9.1):

    {
      "ts": ISO-8601 UTC,
      "level": "INFO" | "WARNING" | "ERROR" | "DEBUG",
      "event": <event_name>,
      "run_id": <uuid-ish>,
      ...event-specific fields
    }

Key events to emit (§9.2):
    run_started, validation_passed, preview_generated,
    chunk_started, chunk_completed, chunk_failed,
    run_completed, run_failed, resume_started.
"""

from __future__ import annotations


def configure_logging(level: str = "INFO") -> None:
    """Set up the global structlog processors. Call once at process start."""
    raise NotImplementedError("observability.configure_logging — Phase 2 MVP")


def get_logger(name: str) -> object:
    """Return a configured structlog logger bound to ``name``."""
    raise NotImplementedError("observability.get_logger — Phase 2 MVP")
