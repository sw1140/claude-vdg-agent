"""Language detection and unicode script validation (FR-012).

Phase 2 scope
-------------
- ``detect_language``: extract ISO 639-1 language code from spec fields.
- ``check_unicode_script``: acceptance-criteria placeholder for FR-012.
  The function exists and is testable; it is NOT yet wired into the
  generation pipeline (see the commented block in ``context_engine.py``).

Phase 3 activation
------------------
Uncomment the ``check_unicode_script`` gate in ``ContextEngine.pre_generate_column``
once the real LLM is connected.  At that point, a mixed-script result from
the LLM should either trigger a retry or be flagged as a quality warning.

Supported language codes
------------------------
| Code | Language  | Unicode blocks checked                          |
|------|-----------|-------------------------------------------------|
| ko   | Korean    | Hangul syllables + Jamo + ASCII                 |
| en   | English   | ASCII printable only                            |
| ja   | Japanese  | Hiragana + Katakana + CJK unified + ASCII       |
| zh   | Chinese   | CJK unified ideographs + ASCII                  |

Default: ``"ko"`` (matches the project's primary use-case).
"""

from __future__ import annotations

import re

# ---------------------------------------------------------------------------
# Unicode script ranges
# ---------------------------------------------------------------------------

_HANGUL_RANGES = [
    (0xAC00, 0xD7AF),   # Hangul syllables
    (0x1100, 0x11FF),   # Hangul Jamo
    (0x3130, 0x318F),   # Hangul compatibility Jamo
    (0xA960, 0xA97F),   # Hangul Jamo extended-A
    (0xD7B0, 0xD7FF),   # Hangul Jamo extended-B
]
_ASCII_PRINTABLE = [(0x0020, 0x007E)]
_HIRAGANA = [(0x3040, 0x309F)]
_KATAKANA = [(0x30A0, 0x30FF)]
_CJK_UNIFIED = [(0x4E00, 0x9FFF), (0x3400, 0x4DBF), (0xF900, 0xFAFF)]

_ALLOWED_RANGES: dict[str, list[tuple[int, int]]] = {
    "ko": _HANGUL_RANGES + _ASCII_PRINTABLE,
    "en": _ASCII_PRINTABLE,
    "ja": _HIRAGANA + _KATAKANA + _CJK_UNIFIED + _ASCII_PRINTABLE,
    "zh": _CJK_UNIFIED + _ASCII_PRINTABLE,
}

# ---------------------------------------------------------------------------
# Language detection keywords
# ---------------------------------------------------------------------------

_LANG_KEYWORDS: dict[str, list[str]] = {
    "ko": ["korean", "한국어", "ko_kr", "한국", " ko ", "korea"],
    "en": ["english", "영어", "en_us", "en_gb", " en "],
    "ja": ["japanese", "일본어", "ja_jp", "일본", " ja ", "japan"],
    "zh": ["chinese", "중국어", "zh_cn", "zh_tw", "중국", " zh "],
}

_EXPLICIT_PATTERN = re.compile(
    r"(?:language|lang|언어)\s*[:=]\s*([a-z]{2,3})", re.IGNORECASE
)


def detect_language(
    *,
    data_context: str,
    llm_hint: str | None,
) -> str:
    """Return the ISO 639-1 language code for this column.

    Detection priority:
    1. Explicit ``language: <code>`` or ``lang: <code>`` marker in
       ``llm_hint`` or ``data_context``.
    2. Keyword scan across both fields (case-insensitive).
    3. Default: ``"ko"``.

    Examples::

        detect_language(data_context="Korean B2C retail", llm_hint=None)  # -> "ko"
        detect_language(data_context="news", llm_hint="Japanese headlines") # -> "ja"
        detect_language(data_context="...", llm_hint="lang: en")           # -> "en"
    """
    combined = f"{llm_hint or ''} {data_context}".lower()

    # 1. Explicit marker
    m = _EXPLICIT_PATTERN.search(combined)
    if m:
        code = m.group(1).lower()
        if code in _ALLOWED_RANGES:
            return code

    # 2. Keyword scan
    for lang_code, keywords in _LANG_KEYWORDS.items():
        if any(kw in combined for kw in keywords):
            return lang_code

    return "ko"  # project default


def check_unicode_script(text: str, lang_code: str) -> bool:
    """Return True if every character in *text* belongs to an allowed script.

    FR-012 acceptance criterion placeholder.  In Phase 3, apply this check
    to real LLM responses to detect mixed-script contamination.  In Phase 2
    (mock LLM), stub values always pass because they contain only ASCII.

    Args:
        text:      The string to verify (typically an LLM-generated value).
        lang_code: ISO 639-1 code from ``detect_language``.

    Returns:
        ``True``  — all characters are within the allowed unicode ranges.
        ``False`` — at least one character falls outside the allowed ranges
                    (indicates mixed-script or unexpected language).

    Note: Punctuation, digits, and whitespace in the ASCII block (U+0020 –
    U+007E) are always allowed regardless of ``lang_code``.
    """
    if not text:
        return True

    allowed = _ALLOWED_RANGES.get(lang_code, _ASCII_PRINTABLE)

    for char in text:
        cp = ord(char)
        if not any(lo <= cp <= hi for lo, hi in allowed):
            return False
    return True


__all__ = ["detect_language", "check_unicode_script"]