"""PII filter (SEC-002, NFR-005, R-005).

Defensive scanner applied at two boundaries:

- **Input side**: scan free-form user fields (``purpose`` / ``usage`` /
  ``data_context``) and any per-column ``examples`` before the spec leaves
  validation. The default policy is **reject** — generating synthetic data
  from real PII is exactly the failure mode SEC-002 forbids.
- **Output side**: scan generated string values before they reach disk. The
  default policy is **mask** — generation is statistical, so unexpected hits
  should be neutralised, not fatal.

Patterns (initial set, Implementation Notes §6.3)
-------------------------------------------------
- email addresses
- KR phone numbers (``010-1234-5678`` style and variants)
- KR resident registration numbers (RRN)
- credit card numbers (16 digits, optional separators)

Policy
------
``PIIPolicy.REJECT`` raises :class:`vdg.errors.SecurityError` with
``VDG-E901`` (input) or ``VDG-E902`` (output). ``PIIPolicy.MASK`` replaces
the matched span with a fixed ``[REDACTED-<KIND>]`` token. The default
policy is set per call site (input → REJECT, output → MASK).

This module is regex-driven and intentionally conservative. False positives
are preferable to false negatives for SEC-002; downstream callers can lower
sensitivity through narrower fields rather than weakening the patterns.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import Enum
from typing import Any

from vdg.errors import ErrorCode, SecurityError
from vdg.schemas.column_spec import ColumnDataType, ColumnSpec
from vdg.schemas.input_spec import InputSpec


class PIIPolicy(str, Enum):
    """How to react when a PII pattern matches."""

    REJECT = "reject"
    MASK = "mask"


class PIIKind(str, Enum):
    """Detected PII categories. The token name is used in mask substitutions."""

    EMAIL = "EMAIL"
    PHONE_KR = "PHONE_KR"
    RRN_KR = "RRN_KR"
    CREDIT_CARD = "CREDIT_CARD"


@dataclass(frozen=True)
class PIIMatch:
    """One detected PII span — what was matched, what kind, and where."""

    kind: PIIKind
    value: str
    start: int
    end: int


# ---------------------------------------------------------------------------
# Regexes
# ---------------------------------------------------------------------------
#
# The patterns below are compiled once at module load. Order matters in
# ``_PATTERNS``: more-specific patterns (RRN, credit card) must run before
# generic numeric phone patterns to avoid swallowing them.

_EMAIL_RE = re.compile(
    r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b",
    re.UNICODE,
)

# KR RRN — 6 digits, hyphen, then 7 digits where the first digit is 1-4
# (or 5-8 for foreigners). Tight to avoid colliding with date strings.
_RRN_RE = re.compile(r"\b\d{6}[-]?[1-8]\d{6}\b")

# Credit card — 13–19 digits, optionally separated by spaces or hyphens.
# Lookarounds ensure we do not match digit runs embedded in longer numbers.
_CREDIT_CARD_RE = re.compile(
    r"(?<!\d)(?:\d[ \-]?){12,18}\d(?!\d)"
)

# KR phone numbers — accept the common forms:
#   010-1234-5678 / 02-123-4567 / 031-123-4567 / +82 10-1234-5678
_PHONE_KR_RE = re.compile(
    r"""
    (?<!\d)                       # not part of a longer number
    (?:\+?82[\s\-]?)?             # optional +82 country code
    (?:0?1[016789]|0\d{1,2})      # mobile (010/011/016…) or area code
    [\s\-]?\d{3,4}[\s\-]?\d{4}
    (?!\d)
    """,
    re.VERBOSE,
)

_PATTERNS: tuple[tuple[PIIKind, re.Pattern[str]], ...] = (
    (PIIKind.EMAIL, _EMAIL_RE),
    (PIIKind.RRN_KR, _RRN_RE),
    (PIIKind.CREDIT_CARD, _CREDIT_CARD_RE),
    (PIIKind.PHONE_KR, _PHONE_KR_RE),
)


# ---------------------------------------------------------------------------
# PIIFilter
# ---------------------------------------------------------------------------


class PIIFilter:
    """Bidirectional PII scrubber."""

    def __init__(
        self,
        *,
        input_policy: PIIPolicy = PIIPolicy.REJECT,
        output_policy: PIIPolicy = PIIPolicy.MASK,
    ) -> None:
        self.input_policy = input_policy
        self.output_policy = output_policy

    # ------------------------------------------------------------------
    # raw scanning
    # ------------------------------------------------------------------

    def scan(self, text: str) -> list[PIIMatch]:
        """Return every PII match in ``text``. Pure — no policy is applied."""
        if not isinstance(text, str) or not text:
            return []

        found: list[PIIMatch] = []
        # We resolve overlapping matches by giving precedence to the earlier
        # pattern in ``_PATTERNS`` — that order is intentional.
        claimed: list[tuple[int, int]] = []
        for kind, pattern in _PATTERNS:
            for m in pattern.finditer(text):
                start, end = m.start(), m.end()
                if any(s < end and start < e for s, e in claimed):
                    continue
                claimed.append((start, end))
                found.append(
                    PIIMatch(kind=kind, value=m.group(0), start=start, end=end)
                )
        found.sort(key=lambda x: x.start)
        return found

    def mask(self, text: str) -> str:
        """Return ``text`` with every PII span replaced by a ``[REDACTED-…]`` token."""
        matches = self.scan(text)
        if not matches:
            return text
        out: list[str] = []
        cursor = 0
        for m in matches:
            out.append(text[cursor : m.start])
            out.append(f"[REDACTED-{m.kind.value}]")
            cursor = m.end
        out.append(text[cursor:])
        return "".join(out)

    # ------------------------------------------------------------------
    # boundary helpers
    # ------------------------------------------------------------------

    def scan_input(self, text: str, *, location: str = "<input>") -> str:
        """Scan a single text field. Apply ``input_policy``.

        Returns the (possibly masked) text. Raises :class:`SecurityError`
        with ``VDG-E901`` if any match is found under REJECT policy.
        """
        return self._apply_policy(
            text=text,
            location=location,
            policy=self.input_policy,
            error_code=ErrorCode.PII_DETECTED_IN_INPUT,
        )

    def scan_output(self, value: Any, *, location: str = "<output>") -> Any:
        """Scan one generated value before it reaches disk.

        Non-string values are returned unchanged (numeric / bool / None
        cannot contain string PII). For strings, ``output_policy`` is applied.
        """
        if not isinstance(value, str):
            return value
        return self._apply_policy(
            text=value,
            location=location,
            policy=self.output_policy,
            error_code=ErrorCode.PII_DETECTED_IN_OUTPUT,
        )

    def scan_input_spec(self, spec: InputSpec) -> list[tuple[str, list[PIIMatch]]]:
        """Scan every free-form field on an :class:`InputSpec`.

        Returns a list of ``(location, matches)`` for every field that had
        at least one hit. Applies ``input_policy`` per location and, under
        REJECT, raises a single :class:`SecurityError` summarising all hits.
        """
        findings: list[tuple[str, list[PIIMatch]]] = []

        for field_name in ("purpose", "usage", "data_context"):
            text = getattr(spec, field_name, "")
            matches = self.scan(text)
            if matches:
                findings.append((field_name, matches))

        for idx, col in enumerate(spec.column_definitions):
            findings.extend(self._scan_column(col, idx))

        if findings and self.input_policy is PIIPolicy.REJECT:
            kinds = sorted({m.kind.value for _, ms in findings for m in ms})
            locations = ", ".join(loc for loc, _ in findings)
            raise SecurityError(
                f"PII detected in input spec ({locations}); kinds={kinds}",
                code=ErrorCode.PII_DETECTED_IN_INPUT,
            )

        return findings

    # ------------------------------------------------------------------
    # internals
    # ------------------------------------------------------------------

    def _scan_column(
        self, col: ColumnSpec, idx: int
    ) -> list[tuple[str, list[PIIMatch]]]:
        """Scan a column's llm_hint and example values. Returns matched locations."""
        out: list[tuple[str, list[PIIMatch]]] = []

        # llm_hint is a free-form text field treated at the same PII level as
        # purpose/usage/data_context (SEC-002). Scan it regardless of dtype.
        if col.llm_hint:
            matches = self.scan(col.llm_hint)
            if matches:
                out.append((f"column_definitions.{idx}.llm_hint", matches))

        # examples: only string-like columns can carry string PII; for numeric /
        # categorical columns, an "example" that looks like an email would already
        # fail schema validation, so this is defence in depth.
        if not col.examples:
            return out

        check = col.dtype in {
            ColumnDataType.STRING,
            ColumnDataType.CATEGORICAL,
        }
        if not check:
            return out

        for ex_idx, example in enumerate(col.examples):
            if not isinstance(example, str):
                continue
            matches = self.scan(example)
            if matches:
                out.append(
                    (f"column_definitions.{idx}.examples.{ex_idx}", matches)
                )
        return out

    def _apply_policy(
        self,
        *,
        text: str,
        location: str,
        policy: PIIPolicy,
        error_code: ErrorCode,
    ) -> str:
        matches = self.scan(text)
        if not matches:
            return text
        if policy is PIIPolicy.REJECT:
            kinds = sorted({m.kind.value for m in matches})
            raise SecurityError(
                f"PII detected at {location}; kinds={kinds}",
                code=error_code,
            )
        return self.mask(text)


__all__ = [
    "PIIFilter",
    "PIIKind",
    "PIIMatch",
    "PIIPolicy",
]
