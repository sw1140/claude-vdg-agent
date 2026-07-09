"""Unit tests — Work 3 & Work 4 pure-function logic (Session 9).

Work 3 (API 키 배너):
    - _llm_fallback_columns(input_spec) is a pure function extracted from the
      Streamlit handler; it returns the names of columns that requested
      generation_mode="llm" or "hybrid" and will silently fall back to rule-
      based generation when ANTHROPIC_API_KEY is absent.
    - The st.info() banner and st.warning() calls themselves are UI-layer
      side-effects that require a running Streamlit session and are not tested
      here (consistent with how other UI helpers are handled in this suite).

Work 4 (counts 모드 즉시 경고):
    - The triggering condition is `cat_mode == "정확한 건수"` — a single string
      comparison on a st.radio() return value. There is no meaningful pure
      function to extract: extracting it would produce
      `_is_counts_mode(s) -> bool: return s == "정확한 건수"`, which is a
      verbatim copy of the condition. Such a test verifies that a string equals
      itself, not any real behavior. Therefore no unit test is added for Work 4,
      and this module documents that decision explicitly.
    - The downstream effect (preview ≠ full-generation) is already covered by
      the Q-004 tests in the integration suite via has_counts_cols checks.
"""

from __future__ import annotations

import pytest

from vdg.schemas.column_spec import ColumnSpec
from vdg.schemas.input_spec import InputSpec


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_spec(col_defs: list[dict], row_count: int = 10) -> InputSpec:
    cols = [ColumnSpec(**d) for d in col_defs]
    return InputSpec(
        purpose="work3 unit test",
        usage="unit test",
        data_context="work3 test context",
        row_count=row_count,
        column_count=len(cols),
        column_definitions=cols,
    )


def _load_fn():
    """Import _llm_fallback_columns from app.py without starting Streamlit."""
    import sys, types, importlib.util, pathlib

    if "streamlit" not in sys.modules:
        st = types.ModuleType("streamlit")
        for attr in (
            "set_page_config", "sidebar", "header", "subheader", "caption",
            "text_area", "text_input", "number_input", "selectbox", "radio",
            "multiselect", "slider", "checkbox", "button", "download_button",
            "file_uploader", "expander", "divider", "markdown", "info",
            "success", "warning", "error", "code", "dataframe", "progress",
            "empty", "columns", "stop", "rerun", "cache_data",
        ):
            setattr(st, attr, lambda *a, **kw: None)
        st.session_state = {}
        sys.modules["streamlit"] = st

    if "yaml" not in sys.modules:
        yaml = types.ModuleType("yaml")
        yaml.dump = lambda *a, **kw: ""
        yaml.safe_load = lambda *a, **kw: {}
        sys.modules["yaml"] = yaml

    path = pathlib.Path(__file__).parent.parent.parent / "app.py"
    spec = importlib.util.spec_from_file_location("_app_w3", str(path))
    mod = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(mod)
    except Exception:
        pass
    return mod._llm_fallback_columns


_fn = _load_fn()


# ---------------------------------------------------------------------------
# Work 3: _llm_fallback_columns
# ---------------------------------------------------------------------------

class TestLlmFallbackColumns:
    def test_empty_when_all_rule(self):
        spec = _make_spec([
            {"name": "id", "dtype": "integer", "min_value": 1, "max_value": 9},
            {"name": "name", "dtype": "faker", "faker_provider": "name"},
        ])
        assert _fn(spec) == []

    def test_returns_llm_column_name(self):
        spec = _make_spec([
            {"name": "desc", "dtype": "string", "generation_mode": "llm",
             "llm_hint": "짧은 제품 설명"},
        ])
        assert _fn(spec) == ["desc"]

    def test_returns_hybrid_column_name(self):
        spec = _make_spec([
            {"name": "comment", "dtype": "string", "generation_mode": "hybrid",
             "llm_hint": "고객 리뷰"},
        ])
        assert _fn(spec) == ["comment"]

    def test_returns_multiple_llm_hybrid_names(self):
        spec = _make_spec([
            {"name": "a", "dtype": "string", "generation_mode": "llm",
             "llm_hint": "hint"},
            {"name": "b", "dtype": "string", "generation_mode": "rule"},
            {"name": "c", "dtype": "string", "generation_mode": "hybrid",
             "llm_hint": "hint2"},
        ])
        result = _fn(spec)
        assert result == ["a", "c"]

    def test_excludes_rule_columns(self):
        spec = _make_spec([
            {"name": "x", "dtype": "string", "generation_mode": "rule"},
        ])
        assert _fn(spec) == []

    def test_preserves_order(self):
        spec = _make_spec([
            {"name": "first", "dtype": "string", "generation_mode": "llm",
             "llm_hint": "h"},
            {"name": "second", "dtype": "string", "generation_mode": "hybrid",
             "llm_hint": "h"},
            {"name": "third", "dtype": "string", "generation_mode": "rule"},
        ])
        assert _fn(spec) == ["first", "second"]

    def test_single_column_spec(self):
        spec = _make_spec([
            {"name": "only", "dtype": "string", "generation_mode": "llm",
             "llm_hint": "hint"},
        ])
        assert _fn(spec) == ["only"]

    def test_all_llm_hybrid(self):
        spec = _make_spec([
            {"name": "p", "dtype": "string", "generation_mode": "llm",
             "llm_hint": "h"},
            {"name": "q", "dtype": "string", "generation_mode": "hybrid",
             "llm_hint": "h"},
        ])
        assert set(_fn(spec)) == {"p", "q"}

    def test_returns_list_not_generator(self):
        spec = _make_spec([
            {"name": "n", "dtype": "string", "generation_mode": "llm",
             "llm_hint": "x"},
        ])
        result = _fn(spec)
        assert isinstance(result, list)

    def test_empty_spec_returns_empty(self):
        """Edge case: spec with no column definitions."""
        import pydantic
        try:
            spec = _make_spec([])
        except (pydantic.ValidationError, Exception):
            pytest.skip("Empty column list not supported by InputSpec")
        assert _fn(spec) == []
