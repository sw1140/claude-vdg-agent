"""Unit tests — Faker locale support (Work B, Session 8, FR-012).

Verifies:
- B3: Faker output for each supported locale passes check_unicode_script
      for the corresponding language code.
- B4: Mixed-locale specs (e.g. name=ja_JP, address=ko_KR) work correctly
      with per-column locale override.
- B5: locale field validation in ColumnSpec rejects unsupported locales.
"""

from __future__ import annotations

import pytest

from vdg.engine.language_filter import check_unicode_script
from vdg.schemas.column_spec import ColumnSpec, SUPPORTED_LOCALES
from vdg.schemas.input_spec import InputSpec
from vdg.streaming.generator import _get_faker_instance, generate_rows


# ---------------------------------------------------------------------------
# B5: locale field validation in ColumnSpec
# ---------------------------------------------------------------------------

class TestLocaleFieldValidation:
    def test_default_locale_is_ko_kr(self):
        col = ColumnSpec(name="x", dtype="faker", faker_provider="name")
        assert col.locale == "ko_KR"

    def test_valid_locale_en_us(self):
        col = ColumnSpec(name="x", dtype="faker", faker_provider="name", locale="en_US")
        assert col.locale == "en_US"

    def test_valid_locale_ja_jp(self):
        col = ColumnSpec(name="x", dtype="faker", faker_provider="name", locale="ja_JP")
        assert col.locale == "ja_JP"

    def test_all_supported_locales_accepted(self):
        for locale in SUPPORTED_LOCALES:
            col = ColumnSpec(name="x", dtype="faker", faker_provider="name", locale=locale)
            assert col.locale == locale

    def test_unsupported_locale_rejected(self):
        with pytest.raises(Exception):
            ColumnSpec(name="x", dtype="faker", faker_provider="name", locale="xx_XX")

    def test_locale_on_non_faker_column_allowed(self):
        """locale field is available on any column dtype (forward compat)."""
        col = ColumnSpec(name="x", dtype="string", locale="ja_JP")
        assert col.locale == "ja_JP"

    def test_locale_on_integer_column_allowed(self):
        col = ColumnSpec(name="x", dtype="integer", locale="en_US")
        assert col.locale == "en_US"


# ---------------------------------------------------------------------------
# B3: Faker output passes check_unicode_script for each locale
# ---------------------------------------------------------------------------

# Locale → expected language code for check_unicode_script
_LOCALE_TO_LANG = {
    "ko_KR": "ko",
    "ja_JP": "ja",
    "zh_CN": "zh",
    "zh_TW": "zh",
}


class TestFakerLocaleUnicodeGate:
    """Verify that Faker-generated values pass check_unicode_script.

    Note: 'name' is the most language-specific provider; other providers
    like email/phone_number often produce ASCII regardless of locale.
    We test 'name' which reliably produces non-ASCII for CJK/Korean.
    """

    def _sample_names(self, locale: str, n: int = 20) -> list[str]:
        """Generate n name values using the given locale's Faker instance."""
        inst = _get_faker_instance(locale)
        assert inst is not None, f"Faker not available for locale {locale}"
        inst.seed_instance(42)  # type: ignore[attr-defined]
        return [str(inst.name()) for _ in range(n)]  # type: ignore[attr-defined]

    def test_ko_kr_names_pass_hangul_gate(self):
        names = self._sample_names("ko_KR")
        # All generated Korean names should consist of Hangul + ASCII
        for name in names:
            assert check_unicode_script(name, "ko"), (
                f"ko_KR name failed unicode gate: {name!r}"
            )

    def test_ja_jp_names_pass_japanese_gate(self):
        names = self._sample_names("ja_JP")
        for name in names:
            assert check_unicode_script(name, "ja"), (
                f"ja_JP name failed unicode gate: {name!r}"
            )

    def test_zh_cn_names_pass_cjk_gate(self):
        names = self._sample_names("zh_CN")
        for name in names:
            assert check_unicode_script(name, "zh"), (
                f"zh_CN name failed unicode gate: {name!r}"
            )

    def test_en_us_names_pass_ascii_gate(self):
        names = self._sample_names("en_US")
        for name in names:
            assert check_unicode_script(name, "en"), (
                f"en_US name failed unicode gate: {name!r}"
            )

    def test_ko_kr_faker_instance_available(self):
        inst = _get_faker_instance("ko_KR")
        assert inst is not None

    def test_ja_jp_faker_instance_available(self):
        inst = _get_faker_instance("ja_JP")
        assert inst is not None

    def test_en_us_faker_instance_available(self):
        inst = _get_faker_instance("en_US")
        assert inst is not None

    def test_locale_cache_reuses_instance(self):
        """_get_faker_instance returns the same object on repeated calls."""
        inst1 = _get_faker_instance("ko_KR")
        inst2 = _get_faker_instance("ko_KR")
        assert inst1 is inst2

    def test_ko_kr_names_actually_contain_hangul(self):
        """ko_KR Faker is genuinely active: at least one name has a Hangul character.

        Without this, test_ko_kr_names_pass_hangul_gate could pass vacuously
        if Faker happened to produce ASCII-only output (e.g. if the locale
        library was not installed correctly). This test confirms the locale
        is actually generating Korean script.
        """
        _HANGUL_SYLLABLES = range(0xAC00, 0xD7AF + 1)
        names = self._sample_names("ko_KR", n=20)
        has_hangul = any(
            any(ord(ch) in _HANGUL_SYLLABLES for ch in name)
            for name in names
        )
        assert has_hangul, (
            f"ko_KR Faker produced no Hangul in 20 samples — locale may not be active. "
            f"Sample: {names[:3]}"
        )

    def test_ja_jp_names_actually_contain_japanese_script(self):
        """ja_JP Faker is genuinely active: at least one name has a non-ASCII character.

        This makes test_ja_jp_names_pass_japanese_gate non-vacuous:
        if ja_JP only produced ASCII, that test would pass trivially (ASCII is
        in the ja allowed ranges), and it would NOT catch Korean contamination.
        Confirming non-ASCII output means the locale is producing real Japanese
        script, so the gate check is meaningful.
        """
        names = self._sample_names("ja_JP", n=20)
        has_non_ascii = any(
            any(ord(ch) > 0x007E for ch in name)
            for name in names
        )
        assert has_non_ascii, (
            f"ja_JP Faker produced only ASCII in 20 samples — locale may not be active. "
            f"Sample: {names[:3]}"
        )

    def test_ja_jp_names_do_not_contain_hangul(self):
        """Explicit cross-locale check: ja_JP output must not contain Hangul syllables.

        This is the direct test for 'ja_JP 컬럼에 한글이 섞이는지'.
        test_ja_jp_names_pass_japanese_gate already covers this via the unicode
        gate, but this test makes the assertion explicit and human-readable.
        """
        _HANGUL_SYLLABLES = range(0xAC00, 0xD7AF + 1)
        names = self._sample_names("ja_JP", n=20)
        for name in names:
            hangul_chars = [ch for ch in name if ord(ch) in _HANGUL_SYLLABLES]
            assert not hangul_chars, (
                f"ja_JP name {name!r} contains Hangul: {hangul_chars}"
            )


# ---------------------------------------------------------------------------
# B4: Mixed-locale specs — per-column locale override in generate_rows
# ---------------------------------------------------------------------------

class TestMixedLocaleSpec:
    def _make_spec(self, col_defs: list[dict], row_count: int = 5) -> InputSpec:
        cols = [ColumnSpec(**d) for d in col_defs]
        return InputSpec(
            purpose="Mixed locale test",
            usage="Unit test",
            column_count=len(cols),
            column_definitions=cols,
            data_context="FR-012 multilingual unit test",
            row_count=row_count,
            seed=42,
        )

    def test_mixed_locale_ko_and_ja(self):
        """Two faker columns with different locales produce values from each locale."""
        spec = self._make_spec([
            {"name": "ko_name", "dtype": "faker", "faker_provider": "name", "locale": "ko_KR"},
            {"name": "ja_name", "dtype": "faker", "faker_provider": "name", "locale": "ja_JP"},
        ])
        rows = list(generate_rows(spec, seed=42))
        assert len(rows) == 5
        for row in rows:
            assert isinstance(row["ko_name"], str)
            assert isinstance(row["ja_name"], str)

    def test_ko_name_passes_hangul_gate_in_mixed_spec(self):
        spec = self._make_spec([
            {"name": "ko_name", "dtype": "faker", "faker_provider": "name", "locale": "ko_KR"},
            {"name": "ja_name", "dtype": "faker", "faker_provider": "name", "locale": "ja_JP"},
        ], row_count=10)
        rows = list(generate_rows(spec, seed=42))
        for row in rows:
            assert check_unicode_script(row["ko_name"], "ko"), (
                f"ko_name failed hangul gate: {row['ko_name']!r}"
            )

    def test_ja_name_passes_japanese_gate_in_mixed_spec(self):
        spec = self._make_spec([
            {"name": "ko_name", "dtype": "faker", "faker_provider": "name", "locale": "ko_KR"},
            {"name": "ja_name", "dtype": "faker", "faker_provider": "name", "locale": "ja_JP"},
        ], row_count=10)
        rows = list(generate_rows(spec, seed=42))
        for row in rows:
            assert check_unicode_script(row["ja_name"], "ja"), (
                f"ja_name failed japanese gate: {row['ja_name']!r}"
            )

    def test_mixed_locale_with_non_faker_columns(self):
        """Locale field on non-faker columns is ignored without errors."""
        spec = self._make_spec([
            {"name": "id", "dtype": "integer", "min_value": 1, "max_value": 100, "locale": "en_US"},
            {"name": "name", "dtype": "faker", "faker_provider": "name", "locale": "ko_KR"},
        ])
        rows = list(generate_rows(spec, seed=42))
        assert len(rows) == 5
        for row in rows:
            assert isinstance(row["id"], int)
            assert isinstance(row["name"], str)

    def test_mixed_locale_three_locales(self):
        """Three different locales work in a single spec."""
        spec = self._make_spec([
            {"name": "ko_name", "dtype": "faker", "faker_provider": "name", "locale": "ko_KR"},
            {"name": "ja_name", "dtype": "faker", "faker_provider": "name", "locale": "ja_JP"},
            {"name": "en_name", "dtype": "faker", "faker_provider": "name", "locale": "en_US"},
        ], row_count=5)
        rows = list(generate_rows(spec, seed=42))
        assert len(rows) == 5

    def test_same_seed_same_output_with_locale(self):
        """Determinism holds with locale field — same seed → same output (FR-008)."""
        spec = self._make_spec([
            {"name": "name", "dtype": "faker", "faker_provider": "name", "locale": "ja_JP"},
        ], row_count=5)

        rows1 = list(generate_rows(spec, seed=42))
        rows2 = list(generate_rows(spec, seed=42))
        assert [r["name"] for r in rows1] == [r["name"] for r in rows2]

    def test_default_locale_ko_kr_unchanged(self):
        """Columns without explicit locale use ko_KR (backward compat)."""
        spec = self._make_spec([
            {"name": "name", "dtype": "faker", "faker_provider": "name"},
        ], row_count=5)
        # Verify ko_KR output passes hangul gate
        rows = list(generate_rows(spec, seed=42))
        for row in rows:
            assert check_unicode_script(row["name"], "ko"), (
                f"Default ko_KR name failed hangul gate: {row['name']!r}"
            )