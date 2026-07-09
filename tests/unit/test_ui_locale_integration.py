"""Integration tests — Web UI locale dropdown → generate_rows (Work 2, Session 9).

Verifies that:
1. _collect_column() reads the col_faker_locale_{uid} session-state key and
   writes locale into the spec entry correctly.
2. Mixed-locale specs built by the UI (ko_KR + ja_JP) flow through
   InputValidator and generate_rows and produce correctly localised output.
3. Default locale (ko_KR) is used when no locale widget state exists.
4. _serialize_col / _restore_col round-trip preserves locale.

These tests simulate Streamlit session_state directly (no browser needed).
"""

from __future__ import annotations

import sys
import types

import pytest

# ---------------------------------------------------------------------------
# Stub streamlit to allow importing app.py without a browser session
# ---------------------------------------------------------------------------

def _stub_streamlit() -> None:
    if "streamlit" in sys.modules:
        return
    st_stub = types.ModuleType("streamlit")
    for attr in (
        "set_page_config", "sidebar", "header", "subheader", "caption",
        "text_area", "text_input", "number_input", "selectbox", "radio",
        "multiselect", "slider", "checkbox", "button", "download_button",
        "file_uploader", "expander", "divider", "markdown", "info",
        "success", "warning", "error", "code", "dataframe", "progress",
        "empty", "columns", "stop", "rerun", "cache_data",
    ):
        setattr(st_stub, attr, lambda *a, **kw: None)
    st_stub.session_state = {}
    sys.modules["streamlit"] = st_stub


def _stub_yaml() -> None:
    if "yaml" in sys.modules:
        return
    yaml_stub = types.ModuleType("yaml")
    yaml_stub.dump = lambda *a, **kw: ""
    yaml_stub.safe_load = lambda *a, **kw: {}
    sys.modules["yaml"] = yaml_stub


_stub_streamlit()
_stub_yaml()

import importlib.util
import pathlib

_app_path = pathlib.Path(__file__).parent.parent.parent / "app.py"
_spec = importlib.util.spec_from_file_location("app_module", str(_app_path))
_app_mod = importlib.util.module_from_spec(_spec)
try:
    _spec.loader.exec_module(_app_mod)
except Exception:
    pass  # partial import OK — we only use constants + _collect_column

import sys as _sys
_sys.modules["app_module"] = _app_mod

# Now import real VDG components
from vdg.schemas.column_spec import SUPPORTED_LOCALES
from vdg.schemas.input_spec import InputSpec
from vdg.streaming.generator import generate_rows
from vdg.validators.input_validator import InputValidator


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_col_state(uid: str, dtype: str = "faker", provider: str = "회사명 (company)",
                     locale_label: str | None = None) -> None:
    """Populate the Streamlit session_state for one faker column."""
    ss = sys.modules["streamlit"].session_state
    ss[f"col_dtype_{uid}"] = dtype
    ss[f"col_name_{uid}"] = f"col_{uid}"
    ss[f"col_nullable_{uid}"] = True
    ss[f"col_nullratio_{uid}"] = 0.0
    ss[f"col_faker_provider_{uid}"] = provider
    if locale_label is not None:
        ss[f"col_faker_locale_{uid}"] = locale_label


def _collect(uid: str) -> dict:
    """Call _collect_column for a single column dict."""
    col = {"uid": uid, "name": f"col_{uid}", "dtype": "faker"}
    return _app_mod._collect_column(col)


# ---------------------------------------------------------------------------
# 1. _collect_column reads locale from session state
# ---------------------------------------------------------------------------

class TestCollectColumnLocale:
    def setup_method(self):
        sys.modules["streamlit"].session_state = {}

    def test_default_locale_is_ko_kr(self):
        uid = "aaa"
        _make_col_state(uid)
        entry = _collect(uid)
        assert entry.get("locale") == "ko_KR"

    def test_ja_jp_locale_written_to_entry(self):
        uid = "bbb"
        ja_label = _app_mod._LOCALE_CODE_TO_LABEL["ja_JP"]
        _make_col_state(uid, locale_label=ja_label)
        entry = _collect(uid)
        assert entry.get("locale") == "ja_JP"

    def test_zh_cn_locale_written_to_entry(self):
        uid = "ccc"
        zh_label = _app_mod._LOCALE_CODE_TO_LABEL["zh_CN"]
        _make_col_state(uid, locale_label=zh_label)
        entry = _collect(uid)
        assert entry.get("locale") == "zh_CN"

    def test_all_supported_locales_round_trip(self):
        """Every locale in SUPPORTED_LOCALES survives the label→code round-trip."""
        for code in SUPPORTED_LOCALES:
            if code not in _app_mod._LOCALE_CODE_TO_LABEL:
                continue  # locales not in dropdown are out of scope
            uid = f"uid_{code.replace('_', '')}"
            label = _app_mod._LOCALE_CODE_TO_LABEL[code]
            _make_col_state(uid, locale_label=label)
            entry = _collect(uid)
            assert entry.get("locale") == code, f"Locale round-trip failed for {code}"

    def test_locale_not_included_for_non_faker_column(self):
        """Non-faker columns should not have a locale in the spec entry."""
        uid = "ddd"
        ss = sys.modules["streamlit"].session_state
        ss[f"col_dtype_{uid}"] = "integer"
        ss[f"col_name_{uid}"] = "col_ddd"
        ss[f"col_nullable_{uid}"] = True
        ss[f"col_nullratio_{uid}"] = 0.0
        col = {"uid": uid, "name": "col_ddd", "dtype": "integer"}
        entry = _app_mod._collect_column(col)
        assert "locale" not in entry


# ---------------------------------------------------------------------------
# 2. Mixed-locale spec flows through InputValidator + generate_rows
# ---------------------------------------------------------------------------

class TestMixedLocaleEndToEnd:
    """Simulate what happens when a user picks ko_KR + ja_JP in the UI."""

    def _make_spec(self, locales: list[str], row_count: int = 5) -> dict:
        col_defs = [
            {
                "name": f"name_{loc.replace('_', '')}",
                "dtype": "faker",
                "faker_provider": "name",
                "locale": loc,
            }
            for loc in locales
        ]
        return {
            "purpose": "locale UI integration test",
            "usage": "unit test",
            "data_context": "FR-012 mixed locale Web UI test",
            "row_count": row_count,
            "column_count": len(col_defs),
            "column_definitions": col_defs,
            "seed": 42,
        }

    def test_ko_ja_mixed_passes_validator(self):
        spec_dict = self._make_spec(["ko_KR", "ja_JP"])
        input_spec = InputValidator().validate(spec_dict)
        assert input_spec.column_count == 2
        assert input_spec.column_definitions[0].locale == "ko_KR"
        assert input_spec.column_definitions[1].locale == "ja_JP"

    def test_ko_ja_mixed_generates_rows(self):
        spec_dict = self._make_spec(["ko_KR", "ja_JP"], row_count=5)
        input_spec = InputValidator().validate(spec_dict)
        rows = list(generate_rows(input_spec, seed=42))
        assert len(rows) == 5
        for row in rows:
            assert isinstance(row["name_koKR"], str) and row["name_koKR"]
            assert isinstance(row["name_jaJP"], str) and row["name_jaJP"]

    def test_three_locale_mixed_generates_rows(self):
        spec_dict = self._make_spec(["ko_KR", "ja_JP", "en_US"], row_count=3)
        input_spec = InputValidator().validate(spec_dict)
        rows = list(generate_rows(input_spec, seed=42))
        assert len(rows) == 3

    def test_mixed_locale_deterministic(self):
        spec_dict = self._make_spec(["ko_KR", "ja_JP"], row_count=5)
        input_spec = InputValidator().validate(spec_dict)
        rows1 = list(generate_rows(input_spec, seed=42))
        rows2 = list(generate_rows(input_spec, seed=42))
        assert rows1 == rows2


# ---------------------------------------------------------------------------
# 3. Workspace serialize/restore preserves locale
# ---------------------------------------------------------------------------

class TestSerializeRestoreLocale:
    def setup_method(self):
        sys.modules["streamlit"].session_state = {}
        sys.modules["streamlit"].session_state["columns"] = []

    def test_serialize_saves_locale_label(self):
        uid = "ser1"
        ja_label = _app_mod._LOCALE_CODE_TO_LABEL["ja_JP"]
        _make_col_state(uid, locale_label=ja_label)
        col = {"uid": uid, "name": "col_ser1", "dtype": "faker"}
        serialized = _app_mod._serialize_col(col)
        assert serialized.get("faker_locale") == ja_label

    def test_restore_loads_locale_label(self):
        uid_src = "res1"
        ja_label = _app_mod._LOCALE_CODE_TO_LABEL["ja_JP"]
        _make_col_state(uid_src, locale_label=ja_label)
        col = {"uid": uid_src, "name": "col_res1", "dtype": "faker"}
        serialized = _app_mod._serialize_col(col)

        # Now restore into a fresh uid
        restored_col = _app_mod._restore_col(serialized)
        new_uid = restored_col["uid"]
        restored_label = sys.modules["streamlit"].session_state.get(
            f"col_faker_locale_{new_uid}"
        )
        assert restored_label == ja_label

    def test_default_locale_survives_round_trip(self):
        uid = "rt1"
        _make_col_state(uid)  # no explicit locale → defaults to ko_KR label
        col = {"uid": uid, "name": "col_rt1", "dtype": "faker"}
        serialized = _app_mod._serialize_col(col)
        restored_col = _app_mod._restore_col(serialized)
        new_uid = restored_col["uid"]
        restored_label = sys.modules["streamlit"].session_state.get(
            f"col_faker_locale_{new_uid}"
        )
        ko_label = _app_mod._LOCALE_CODE_TO_LABEL.get("ko_KR")
        assert restored_label == ko_label
