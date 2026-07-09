"""VDG error code definitions (FR-007, UX-003).

Error message standard (Implementation Notes §8.2):

    [VDG-Exxx] <short reason>. <hint or actionable suggestion>.

Each user-facing error MUST carry a stable ``code`` prefix so users and
downstream tooling can grep / route reliably. One line, one root cause; for
multi-error cases, emit one line per cause.

Code category map
-----------------
    E0xx — cross-cutting validation errors (shared across layers)
    E1xx — schema / parsing (Tier-1: InputValidator)
    E2xx — semantic validation (Tier-2: SemanticValidator, reserved)
    E3xx — generation runtime (reserved)
    E4xx — output / IO (reserved)
    E5xx — LLM / context engine (reserved)
    E9xx — security / PII / auth
    E999 — unknown / fallback
"""

from __future__ import annotations

from collections.abc import Iterable
from enum import Enum


class ErrorCode(str, Enum):
    """Stable error code registry. Add new codes here, never reuse retired ones."""

    # ----- E0xx — cross-cutting -----
    INVALID_DISTRIBUTION = "VDG-E001"
    MISSING_REQUIRED_FIELD = "VDG-E002"
    UNSUPPORTED_COLUMN_TYPE = "VDG-E003"

    # ----- E1xx — schema / parsing -----
    INVALID_TYPE = "VDG-E101"
    VALUE_OUT_OF_RANGE = "VDG-E102"
    INVALID_LENGTH = "VDG-E103"
    INVALID_PATTERN = "VDG-E104"
    INVALID_VALUE = "VDG-E105"
    DUPLICATE_COLUMN_NAME = "VDG-E106"
    COLUMN_COUNT_MISMATCH = "VDG-E107"
    INVALID_OUTPUT_FORMAT = "VDG-E108"
    EXTRA_FIELD_FORBIDDEN = "VDG-E109"

    # ----- E2xx — semantic validation (cross-column / domain-level) -----
    REFERENCE_NOT_FOUND = "VDG-E201"
    REFERENCE_CYCLE = "VDG-E202"
    REFERENCE_TYPE_MISMATCH = "VDG-E203"
    MONOTONIC_NOT_APPLICABLE = "VDG-E204"
    MONOTONIC_RANGE_MISSING = "VDG-E205"
    EXAMPLE_VIOLATES_CONSTRAINT = "VDG-E206"
    COUNTS_SUM_MISMATCH = "VDG-E207"
    GENERATION_MODE_DTYPE_INCOMPATIBLE = "VDG-E208"
    GENERATION_MODE_REFERENCE_CONFLICT = "VDG-E209"

    # ----- E5xx — LLM / context engine -----
    LLM_CALL_FAILED = "VDG-E501"
    LLM_TIMEOUT = "VDG-E502"
    LLM_FALLBACK_ACTIVATED = "VDG-E503"
    LLM_LANGUAGE_MISMATCH = "VDG-E504"

    # ----- E4xx — output / IO / checkpoint -----
    OUTPUT_WRITE_FAILED = "VDG-E401"
    CHECKPOINT_WRITE_FAILED = "VDG-E402"
    CHECKPOINT_READ_FAILED = "VDG-E403"
    CHECKPOINT_CORRUPT = "VDG-E404"
    SPEC_HASH_MISMATCH = "VDG-E405"
    OUTPUT_FILE_MISSING = "VDG-E406"
    RESUME_UNSUPPORTED_FORMAT = "VDG-E407"

    # ----- E9xx — security / PII / auth -----
    PII_DETECTED_IN_INPUT = "VDG-E901"
    PII_DETECTED_IN_OUTPUT = "VDG-E902"
    SYNTHETIC_LABEL_MISSING = "VDG-E903"
    AUDIT_LOG_FAILED = "VDG-E904"

    # ----- E999 — fallback -----
    UNKNOWN = "VDG-E999"


class FieldError:
    """One per-field error inside a :class:`ValidationError`.

    Holds the dotted path to the offending field, the matched VDG code, and
    a short human-readable message. Use :meth:`format` to render the canonical
    one-line representation.
    """

    __slots__ = ("loc", "code", "message")

    def __init__(self, loc: tuple[str | int, ...], code: ErrorCode, message: str) -> None:
        self.loc = loc
        self.code = code
        self.message = message

    @property
    def loc_str(self) -> str:
        """Dotted path, e.g. ``column_definitions.0.name``."""
        return ".".join(str(p) for p in self.loc) if self.loc else "<root>"

    def format(self) -> str:
        """Canonical one-line rendering: ``[VDG-Exxx] <loc>: <message>``."""
        return f"[{self.code.value}] {self.loc_str}: {self.message}"

    def __repr__(self) -> str:
        return f"FieldError(loc={self.loc!r}, code={self.code.value!r}, message={self.message!r})"


class VDGError(Exception):
    """Base exception. All raised errors subclass this and carry a code."""

    code: ErrorCode

    def __init__(self, message: str, code: ErrorCode = ErrorCode.UNKNOWN) -> None:
        super().__init__(f"[{code.value}] {message}")
        self.code = code
        self.raw_message = message

    def __repr__(self) -> str:
        return f"{type(self).__name__}(code={self.code.value!r}, message={self.raw_message!r})"


class ValidationError(VDGError):
    """Raised by the validation layer (input / semantic / compatibility).

    ``errors`` carries the full list of per-field failures so callers can
    enumerate them all at once (UX-003: surface every cause, one per line).
    The base ``code`` reflects the first / primary error for ergonomics.
    """

    def __init__(
        self,
        message: str,
        code: ErrorCode = ErrorCode.UNKNOWN,
        errors: Iterable[FieldError] | None = None,
    ) -> None:
        super().__init__(message, code)
        self.errors: list[FieldError] = list(errors or [])

    def format_all(self) -> str:
        """Multi-line rendering: one ``FieldError.format()`` per line."""
        if not self.errors:
            return f"[{self.code.value}] {self.raw_message}"
        return "\n".join(fe.format() for fe in self.errors)


class GenerationError(VDGError):
    """Raised during streaming generation runtime."""


class OutputError(VDGError):
    """Raised by formatters or IO writers."""


class LLMError(VDGError):
    """Raised by context engine / LLM client."""


class SecurityError(VDGError):
    """Raised for PII detection, missing synthetic labels, etc."""


__all__ = [
    "ErrorCode",
    "FieldError",
    "VDGError",
    "ValidationError",
    "GenerationError",
    "OutputError",
    "LLMError",
    "SecurityError",
]
