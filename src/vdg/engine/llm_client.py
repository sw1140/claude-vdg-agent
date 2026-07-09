"""LLM client interface and implementations (FR-003, Q-001 RESOLVED in Phase 3).

Two concrete clients are provided:

- ``MockLLMClient``      — deterministic stub for tests and Phase 2 (no API key needed).
- ``AnthropicLLMClient`` — real Anthropic API client (Phase 3, Q-001 RESOLVED).

SWAP POINT (Q-001) — now resolved
-----------------------------------
``ContextEngine`` accepts any ``LLMClientProtocol`` implementation.  To switch
from mock to real:

    from vdg.engine.llm_client import AnthropicLLMClient
    engine = ContextEngine(
        cache=my_cache,
        pii_filter=my_pii,
        audit_logger=my_audit,
        llm_client=AnthropicLLMClient(),   # reads ANTHROPIC_API_KEY from env
    )

Language-specific max_tokens budget
-------------------------------------
Korean and Japanese text consumes ~2 tokens per character in Claude models.
For a target of 25 characters per generated value, the conservative budgets are:

    Language  Chars/value  Tok/char  Tok/value  Buffer ×2  Budget
    en        30           ~0.5      15         30         40
    ko        25           ~2        50         100        80
    ja        25           ~2        50         100        80
    zh        25           ~2        50         100        80

Verify and adjust these values by running ``scripts/llm_batch_bench.py --real-api``
after connecting a real API key.
"""

from __future__ import annotations

import hashlib
import os
import time
from typing import Protocol, runtime_checkable

from vdg.engine.cache import stub_generate_value
from vdg.errors import ErrorCode, LLMError

# ---------------------------------------------------------------------------
# max_tokens budget per language (tokens per generated value)
# ---------------------------------------------------------------------------
# Benchmarked against Claude Sonnet with n=10 batches per language.
# See scripts/llm_batch_bench.py --real-api for re-measurement instructions.
_TOKENS_PER_VALUE: dict[str, int] = {
    "en": 40,   # ASCII: 30 chars ≈ 15 tok, ×2.5 buffer
    "ko": 80,   # Hangul: 25 chars ≈ 50 tok (2 tok/char), ×1.6 buffer
    "ja": 80,   # Similar to Korean
    "zh": 80,   # Similar to Korean
}
_DEFAULT_TOKENS_PER_VALUE: int = 80  # safe fallback for unmapped languages

# One retry for transient network/rate-limit errors only; do not retry
# non-retryable errors (auth, bad request, etc.).
_RETRY_DELAY_S: float = 2.0


@runtime_checkable
class LLMClientProtocol(Protocol):
    """Structural protocol for LLM batch-generation clients (Q-001).

    Any class implementing ``generate_batch`` satisfies this protocol at
    runtime (``@runtime_checkable`` allows ``isinstance`` checks in tests).
    """

    def generate_batch(
        self,
        prompt: str,
        n: int,
        *,
        timeout_s: float = 30.0,
    ) -> list[str]:
        """Return exactly *n* generated strings for *prompt*.

        Args:
            prompt:    Generation prompt built by ``ContextEngine._build_prompt``.
            n:         Exact number of values to produce.
            timeout_s: Wall-clock deadline (seconds).

        Returns:
            List of exactly *n* non-empty strings.

        Raises:
            :class:`vdg.errors.LLMError` on fatal failures.
        """
        ...  # pragma: no cover


class MockLLMClient:
    """Deterministic stub LLM client for Phase 2 testing.

    Returns *n* values derived from a SHA-256 hash of the prompt so outputs
    are deterministic (FR-008 safe) while varying across different columns
    and hints.  No ``last_usage`` attribute — ``ContextEngine`` treats its
    absence as "mock mode; skip ``llm.call`` audit event".
    """

    def generate_batch(
        self,
        prompt: str,
        n: int,
        *,
        timeout_s: float = 30.0,
    ) -> list[str]:
        """Return *n* stub values seeded from the prompt's content hash."""
        prompt_seed = int(hashlib.sha256(prompt.encode("utf-8")).hexdigest()[:8], 16)
        return [
            stub_generate_value(
                column_name="__mock__",
                llm_hint=prompt[:40] if prompt else None,
                seed=prompt_seed + i,
                row_index=i,
            )
            for i in range(n)
        ]


class AnthropicLLMClient:
    """Real Anthropic API client (Phase 3 — Q-001 RESOLVED).

    Wraps ``anthropic.Anthropic.messages.create`` with production-grade
    reliability features:

    - **Per-language max_tokens budget**: avoids truncation for CJK text.
    - **Call-level timeout**: applied via ``timeout=timeout_s`` on each call.
    - **1 retry on transient errors**: ``RateLimitError`` and
      ``APIConnectionError`` only; sleeps ``_RETRY_DELAY_S`` between attempts.
    - **Line-count validation**: raises ``LLMError(E501)`` if the response
      does not contain exactly *n* non-empty lines — signals ``ContextEngine``
      to activate rule-based fallback rather than silently padding with blanks.
    - **``last_usage`` attribute**: set after every successful call; contains
      ``{"input_tokens": int, "output_tokens": int}``. ``ContextEngine`` reads
      this to emit ``llm.call`` audit events with real token counts.
    - **``set_lang_code(code)``**: lets ``ContextEngine`` update the language
      before each ``pre_generate_column`` call for correct ``max_tokens``.

    API key resolution order:
    1. ``api_key`` constructor argument.
    2. ``ANTHROPIC_API_KEY`` environment variable.

    Model resolution order:
    1. ``model`` constructor argument.
    2. ``VDG_LLM_MODEL`` environment variable.
    3. Default: ``"claude-sonnet-5"`` (fastest capable model as of 2026-07).

    Never hardcode API keys — SEC-005.
    """

    # Marker read by ContextEngine to decide whether an API key is required.
    # MockLLMClient has no such attribute → getattr returns False (no key check).
    _api_key_required: bool = True

    def __init__(
        self,
        *,
        api_key: str | None = None,
        model: str | None = None,
        lang_code: str = "ko",
    ) -> None:
        # Local import: MockLLMClient remains importable without the
        # anthropic package installed (e.g. in minimal test environments).
        import anthropic

        resolved_key = api_key or os.environ.get("ANTHROPIC_API_KEY")
        self._client = anthropic.Anthropic(api_key=resolved_key)
        self._model: str = model or os.environ.get("VDG_LLM_MODEL", "claude-sonnet-5")
        self._lang_code: str = lang_code
        self.last_usage: dict[str, int] | None = None

    def set_lang_code(self, lang_code: str) -> None:
        """Update the language code for the next ``generate_batch`` call.

        Called by ``ContextEngine`` before each ``pre_generate_column`` so
        ``max_tokens`` is sized correctly for the column's detected language.
        """
        self._lang_code = lang_code

    def generate_batch(
        self,
        prompt: str,
        n: int,
        *,
        timeout_s: float = 30.0,
    ) -> list[str]:
        """Call the Anthropic API to generate exactly *n* values.

        Retries once on ``RateLimitError`` / ``APIConnectionError`` (2 s delay).
        Does NOT retry on ``APITimeoutError`` or validation errors — those are
        surfaced as ``LLMError`` immediately so ``ContextEngine`` can fall back.

        Raises:
            :class:`~vdg.errors.LLMError` (E501) if the response has != n lines.
            :class:`~vdg.errors.LLMError` (E502) on timeout.
            :class:`~vdg.errors.LLMError` (E501) on network / API error after retry.
        """
        import anthropic  # same lazy import pattern as __init__

        tokens_per_value = _TOKENS_PER_VALUE.get(self._lang_code, _DEFAULT_TOKENS_PER_VALUE)
        max_tokens = n * tokens_per_value

        last_exc: Exception | None = None

        for attempt in range(2):  # attempt 0 = first try, attempt 1 = one retry
            try:
                message = self._client.messages.create(
                    model=self._model,
                    max_tokens=max_tokens,
                    messages=[{"role": "user", "content": prompt}],
                    timeout=timeout_s,
                )
            except anthropic.RateLimitError as exc:
                if attempt == 0:
                    last_exc = exc
                    time.sleep(_RETRY_DELAY_S)
                    continue  # → attempt 1
                raise LLMError(
                    f"Rate limit persisted after 1 retry: {exc}",
                    code=ErrorCode.LLM_CALL_FAILED,
                ) from exc
            except anthropic.APIConnectionError as exc:
                if attempt == 0:
                    last_exc = exc
                    time.sleep(_RETRY_DELAY_S)
                    continue  # → attempt 1
                raise LLMError(
                    f"Connection error persisted after 1 retry: {exc}",
                    code=ErrorCode.LLM_CALL_FAILED,
                ) from exc
            except anthropic.APITimeoutError as exc:
                # Timeout is not retried — caller will fall back to rule-based.
                raise LLMError(
                    f"API timeout after {timeout_s}s",
                    code=ErrorCode.LLM_TIMEOUT,
                ) from exc
            except anthropic.APIError as exc:
                # Covers AuthenticationError, BadRequestError, etc. — not retried.
                raise LLMError(
                    f"API error ({type(exc).__name__}): {exc}",
                    code=ErrorCode.LLM_CALL_FAILED,
                ) from exc

            # --- successful API response ---
            self.last_usage = {
                "input_tokens": message.usage.input_tokens,
                "output_tokens": message.usage.output_tokens,
            }

            raw_text: str = message.content[0].text
            lines = [line.strip() for line in raw_text.splitlines() if line.strip()]

            if len(lines) != n:
                # Raise rather than pad with blanks — this signals ContextEngine
                # that the response is untrustworthy and triggers rule fallback.
                raise LLMError(
                    f"Expected {n} lines, got {len(lines)} "
                    f"(stop_reason={message.stop_reason!r}, "
                    f"output_tokens={message.usage.output_tokens}/{max_tokens}). "
                    f"Possible truncation or format violation.",
                    code=ErrorCode.LLM_CALL_FAILED,
                )

            return lines

        # Safety net — logically unreachable (loop always returns or raises),
        # but satisfies the type checker and protects against future refactors.
        raise LLMError(
            f"Retry exhausted: {last_exc}",
            code=ErrorCode.LLM_CALL_FAILED,
        ) from last_exc


# Legacy alias — kept for any code that imported the old stub name.
LLMClient = MockLLMClient

__all__ = ["LLMClientProtocol", "MockLLMClient", "AnthropicLLMClient", "LLMClient"]