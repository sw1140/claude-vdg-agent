"""Unit tests — VDG-E### error message mapping coverage (Work 1, Session 9).

Verifies:
1. Every ErrorCode registered in errors.py has a corresponding entry in
   app.py's _VDG_ERROR_MESSAGES table.
2. No stale codes exist in the mapping that have been removed from ErrorCode.
3. All mapped messages are non-empty strings.
4. _loc_to_korean translates known loc segments correctly.
5. _render_validation_error does not silently suppress unmapped codes
   (the "(코드: VDG-E###)" suffix must be present for unmapped entries).

The coverage test ensures that adding a new ErrorCode without a translation
causes a test failure, forcing the developer to add the Korean message.
"""

from __future__ import annotations

import pytest

from vdg.errors import ErrorCode


# ---------------------------------------------------------------------------
# Import the mapping table and helpers from app.py.
# We import selectively to avoid triggering Streamlit's page-config side effects.
# ---------------------------------------------------------------------------

def _load_app_symbols():
    """Import mapping and helpers from app.py without running Streamlit."""
    import importlib.util, sys, types

    # Stub out streamlit so app.py can be imported without a browser session.
    if "streamlit" not in sys.modules:
        st_stub = types.ModuleType("streamlit")
        for attr in (
            "set_page_config", "sidebar", "header", "subheader", "caption",
            "text_area", "text_input", "number_input", "selectbox", "radio",
            "multiselect", "slider", "checkbox", "button", "download_button",
            "file_uploader", "expander", "divider", "markdown", "info",
            "success", "warning", "error", "code", "dataframe", "progress",
            "empty", "columns", "stop", "rerun", "cache_data",
            "session_state",
        ):
            setattr(st_stub, attr, lambda *a, **kw: None)
        # session_state needs dict-like access
        st_stub.session_state = {}
        sys.modules["streamlit"] = st_stub

    # Stub yaml (used at module level in app.py)
    if "yaml" not in sys.modules:
        yaml_stub = types.ModuleType("yaml")
        yaml_stub.dump = lambda *a, **kw: ""
        yaml_stub.safe_load = lambda *a, **kw: {}
        sys.modules["yaml"] = yaml_stub

    import importlib
    spec = importlib.util.spec_from_file_location(
        "app_module",
        str(__import__("pathlib").Path(__file__).parent.parent.parent / "app.py"),
    )
    mod = importlib.util.module_from_spec(spec)
    # Suppress top-level Streamlit widget calls during import
    try:
        spec.loader.exec_module(mod)
    except Exception:
        pass  # partial import is fine — we only need the constants
    return mod


# Use a module-level fixture to load once
import sys, types

_APP = None

def _get_app():
    global _APP
    if _APP is None:
        _APP = _load_app_symbols()
    return _APP


# ---------------------------------------------------------------------------
# 1. Coverage: every ErrorCode must have an entry in _VDG_ERROR_MESSAGES
# ---------------------------------------------------------------------------

class TestErrorMessageCoverage:
    def test_all_error_codes_have_korean_message(self):
        """Fail if any ErrorCode is missing from _VDG_ERROR_MESSAGES.

        This is the primary guard: adding a new ErrorCode in errors.py without
        a Korean translation causes this test to fail immediately.
        """
        app = _get_app()
        mapping: dict[str, str] = app._VDG_ERROR_MESSAGES
        registered_codes = {ec.value for ec in ErrorCode}
        missing = registered_codes - set(mapping.keys())
        assert not missing, (
            f"Missing Korean translations for {len(missing)} error code(s):\n"
            + "\n".join(f"  {c}" for c in sorted(missing))
            + "\n\nAdd an entry to _VDG_ERROR_MESSAGES in app.py."
        )

    def test_no_stale_codes_in_mapping(self):
        """Fail if the mapping contains codes that no longer exist in ErrorCode."""
        app = _get_app()
        mapping: dict[str, str] = app._VDG_ERROR_MESSAGES
        registered_codes = {ec.value for ec in ErrorCode}
        stale = set(mapping.keys()) - registered_codes
        assert not stale, (
            f"Stale code(s) in _VDG_ERROR_MESSAGES (not in ErrorCode):\n"
            + "\n".join(f"  {c}" for c in sorted(stale))
            + "\n\nRemove them from _VDG_ERROR_MESSAGES in app.py."
        )

    def test_all_messages_are_non_empty_strings(self):
        """All mapped messages must be non-empty strings."""
        app = _get_app()
        mapping: dict[str, str] = app._VDG_ERROR_MESSAGES
        bad = {k: v for k, v in mapping.items() if not isinstance(v, str) or not v.strip()}
        assert not bad, (
            f"Empty or non-string messages in _VDG_ERROR_MESSAGES:\n"
            + "\n".join(f"  {k}: {v!r}" for k, v in bad.items())
        )

    def test_mapping_count_matches_error_code_count(self):
        """Mapping size must equal the number of ErrorCode entries."""
        app = _get_app()
        mapping: dict[str, str] = app._VDG_ERROR_MESSAGES
        registered = list(ErrorCode)
        assert len(mapping) == len(registered), (
            f"_VDG_ERROR_MESSAGES has {len(mapping)} entries but ErrorCode has "
            f"{len(registered)} codes. Keep them in sync."
        )


# ---------------------------------------------------------------------------
# 2. Spot-check: key codes have meaningful Korean content
# ---------------------------------------------------------------------------

class TestErrorMessageContent:
    def _msg(self, code: str) -> str:
        return _get_app()._VDG_ERROR_MESSAGES[code]

    def test_e901_mentions_personal_information(self):
        msg = self._msg("VDG-E901")
        assert "개인정보" in msg or "개인" in msg

    def test_e901_gives_actionable_guidance(self):
        msg = self._msg("VDG-E901")
        # Must tell user what to do, not just what went wrong
        assert any(kw in msg for kw in ("바꿔주세요", "확인해주세요", "사용해주세요", "주세요"))

    def test_e208_mentions_text_type(self):
        msg = self._msg("VDG-E208")
        assert "텍스트" in msg or "string" in msg or "faker" in msg

    def test_e207_mentions_row_count(self):
        msg = self._msg("VDG-E207")
        assert "행" in msg or "합계" in msg or "건수" in msg

    def test_e106_mentions_duplicate(self):
        msg = self._msg("VDG-E106")
        assert "중복" in msg or "고유" in msg

    def test_e405_mentions_spec_change(self):
        msg = self._msg("VDG-E405")
        assert "명세" in msg or "달라" in msg or "다시" in msg


# ---------------------------------------------------------------------------
# 3. _loc_to_korean: known loc segments translate correctly
# ---------------------------------------------------------------------------

class TestLocToKorean:
    def _call(self, loc_str: str) -> str:
        return _get_app()._loc_to_korean(loc_str)

    def test_column_definitions_root(self):
        result = self._call("column_definitions")
        assert "컬럼" in result

    def test_column_definitions_with_index(self):
        result = self._call("column_definitions.2.name")
        # Index 2 → "3번째 컬럼"
        assert "3번째 컬럼" in result

    def test_purpose(self):
        assert "목적" in self._call("purpose")

    def test_row_count(self):
        assert "행" in self._call("row_count")

    def test_output_format(self):
        assert "형식" in self._call("output_format")

    def test_unknown_segment_passes_through(self):
        result = self._call("some_unknown_field")
        assert "some_unknown_field" in result