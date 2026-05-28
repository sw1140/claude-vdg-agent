"""Unit tests for vdg.formatters.markdown_formatter — GFM strictness."""

from __future__ import annotations

import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pytest

from vdg.formatters.markdown_formatter import (
    MarkdownFormatter,
    _escape_cell,
    _render_delimiter,
    _render_row,
    render_markdown_table,
)
from vdg.schemas.input_spec import InputSpec
from vdg.schemas.output_metadata import OutputMetadata

pytestmark = pytest.mark.unit


# ---------------------------------------------------------------------------
# _escape_cell
# ---------------------------------------------------------------------------


class TestEscapeCell:
    def test_none_becomes_empty(self) -> None:
        assert _escape_cell(None) == ""

    def test_true_false_serialized(self) -> None:
        assert _escape_cell(True) == "True"
        assert _escape_cell(False) == "False"

    def test_pipe_escaped(self) -> None:
        assert _escape_cell("a|b") == "a\\|b"

    def test_backslash_escaped_before_pipe(self) -> None:
        # ``\`` → ``\\``, then ``|`` → ``\|``. The first pass must not undo
        # the second. Result: ``a\\|b`` (4 chars: a, \\, \\, |) actually
        # ``\\`` + ``\|`` = 4 chars rendered.
        assert _escape_cell("a\\|b") == "a\\\\\\|b"

    def test_newline_becomes_br(self) -> None:
        assert _escape_cell("a\nb") == "a<br>b"

    def test_carriage_return_removed(self) -> None:
        assert _escape_cell("a\r\nb") == "a<br>b"

    def test_tab_becomes_space(self) -> None:
        assert _escape_cell("a\tb") == "a b"

    def test_integer_stringified(self) -> None:
        assert _escape_cell(42) == "42"

    def test_float_stringified(self) -> None:
        assert _escape_cell(3.14) == "3.14"

    def test_unicode_preserved(self) -> None:
        assert _escape_cell("한글") == "한글"
        assert _escape_cell("テスト") == "テスト"


# ---------------------------------------------------------------------------
# _render_row / _render_delimiter
# ---------------------------------------------------------------------------


class TestRenderRow:
    def test_basic_row(self) -> None:
        assert _render_row(["a", "b", "c"]) == "| a | b | c |"

    def test_row_with_special_chars(self) -> None:
        assert _render_row(["x|y", None, True]) == "| x\\|y |  | True |"


class TestRenderDelimiter:
    def test_three_columns(self) -> None:
        assert _render_delimiter(3) == "| --- | --- | --- |"

    def test_one_column(self) -> None:
        assert _render_delimiter(1) == "| --- |"

    def test_zero_columns_rejected(self) -> None:
        from vdg.errors import OutputError

        with pytest.raises(OutputError):
            _render_delimiter(0)


# ---------------------------------------------------------------------------
# render_markdown_table (in-memory helper)
# ---------------------------------------------------------------------------


class TestRenderMarkdownTable:
    def test_simple_table(self) -> None:
        rows = [{"a": 1, "b": "x"}, {"a": 2, "b": "y"}]
        out = render_markdown_table(rows)
        lines = out.split("\n")
        assert lines == [
            "| a | b |",
            "| --- | --- |",
            "| 1 | x |",
            "| 2 | y |",
        ]

    def test_empty_rows_returns_empty_string(self) -> None:
        assert render_markdown_table([]) == ""

    def test_explicit_fieldnames(self) -> None:
        rows = [{"a": 1, "b": 2, "c": 3}]
        out = render_markdown_table(rows, fieldnames=["c", "a"])
        # Order respects fieldnames; "b" is dropped.
        lines = out.split("\n")
        assert lines[0] == "| c | a |"
        assert lines[2] == "| 3 | 1 |"

    def test_with_metadata_comment(self, valid_input_spec_dict: dict[str, Any]) -> None:
        input_spec = InputSpec.model_validate(valid_input_spec_dict)
        meta = OutputMetadata(
            vdg_version="0.1.0",
            generated_at=datetime(2026, 5, 27, 9, 0, 0, tzinfo=timezone.utc),
            seed=42,
            row_count=2,
            column_count=2,
            output_format="markdown",
            input_spec=input_spec,
        )
        rows = [{"a": 1, "b": "x"}]
        out = render_markdown_table(rows, metadata=meta)
        first_line = out.split("\n")[0]
        assert first_line.startswith("<!--")
        assert "VDG Synthetic Data" in first_line
        assert "seed=42" in first_line
        assert "rows=2" in first_line
        assert first_line.endswith("-->")


# ---------------------------------------------------------------------------
# MarkdownFormatter — streaming writer
# ---------------------------------------------------------------------------


class TestMarkdownFormatterWrite:
    def test_writes_header_delimiter_rows(self, tmp_path: Path) -> None:
        path = tmp_path / "t.md"
        fmt = MarkdownFormatter()
        total = fmt.write_rows(
            [{"a": 1, "b": "x"}, {"a": 2, "b": "y"}],
            path,
        )
        assert total == 2
        lines = path.read_text(encoding="utf-8").rstrip("\n").split("\n")
        assert lines == [
            "| a | b |",
            "| --- | --- |",
            "| 1 | x |",
            "| 2 | y |",
        ]

    def test_writes_metadata_comment_when_provided(
        self, valid_input_spec_dict: dict[str, Any], tmp_path: Path
    ) -> None:
        input_spec = InputSpec.model_validate(valid_input_spec_dict)
        meta = OutputMetadata(
            vdg_version="0.1.0",
            generated_at=datetime(2026, 5, 27, tzinfo=timezone.utc),
            seed=42,
            row_count=1,
            column_count=2,
            output_format="markdown",
            input_spec=input_spec,
        )
        path = tmp_path / "t.md"
        fmt = MarkdownFormatter()
        fmt.write_rows([{"a": 1, "b": "x"}], path, metadata=meta)
        text = path.read_text(encoding="utf-8")
        assert text.startswith("<!-- VDG Synthetic Data")
        # Blank line between comment and table.
        assert "\n\n| a | b |" in text

    def test_empty_rows_no_fieldnames_writes_empty_file(self, tmp_path: Path) -> None:
        path = tmp_path / "empty.md"
        total = MarkdownFormatter().write_rows([], path)
        assert total == 0
        assert path.exists()
        assert path.read_text(encoding="utf-8") == ""

    def test_explicit_fieldnames_with_empty_rows_writes_header(
        self, tmp_path: Path
    ) -> None:
        path = tmp_path / "header_only.md"
        total = MarkdownFormatter().write_rows([], path, fieldnames=["a", "b"])
        assert total == 0
        text = path.read_text(encoding="utf-8")
        assert "| a | b |" in text
        assert "| --- | --- |" in text

    def test_utf8_no_bom(self, tmp_path: Path) -> None:
        path = tmp_path / "k.md"
        MarkdownFormatter().write_rows([{"a": "한글"}], path)
        raw = path.read_bytes()
        assert not raw.startswith(b"\xef\xbb\xbf")
        assert "한글".encode("utf-8") in raw

    def test_special_chars_escaped_in_cell(self, tmp_path: Path) -> None:
        path = tmp_path / "esc.md"
        MarkdownFormatter().write_rows(
            [{"a": "has|pipe", "b": "has\nnewline"}],
            path,
        )
        text = path.read_text(encoding="utf-8")
        # Pipe inside cell must be escaped, and newline replaced with <br>.
        assert "has\\|pipe" in text
        assert "has<br>newline" in text


# ---------------------------------------------------------------------------
# GFM parsing roundtrip — emulate a downstream extractor
# ---------------------------------------------------------------------------


def _parse_gfm(text: str) -> list[dict[str, str]]:
    """Minimal GFM table parser. Returns list of row dicts as strings."""
    # Strip metadata comment lines and blank lines.
    content_lines = [
        line for line in text.split("\n")
        if line and not line.startswith("<!--")
    ]
    # First line is header, second is delimiter; rest are rows.
    header = [c.strip() for c in content_lines[0].strip("|").split("|")]
    rows = []
    for line in content_lines[2:]:
        if not line.strip():
            continue
        cells = [c.strip() for c in line.strip("|").split("|")]
        rows.append(dict(zip(header, cells, strict=True)))
    return rows


class TestMarkdownGFMRoundtrip:
    def test_simple_roundtrip(self, tmp_path: Path) -> None:
        original = [
            {"name": "alice", "age": "30"},
            {"name": "bob", "age": "25"},
        ]
        path = tmp_path / "rt.md"
        MarkdownFormatter().write_rows(original, path)
        parsed = _parse_gfm(path.read_text(encoding="utf-8"))
        assert parsed == original

    def test_table_layout_is_well_formed(self, tmp_path: Path) -> None:
        path = tmp_path / "wf.md"
        MarkdownFormatter().write_rows(
            [{"a": 1, "b": 2}, {"a": 3, "b": 4}],
            path,
        )
        text = path.read_text(encoding="utf-8")
        # Every non-blank, non-comment line must start with '| ' and end with ' |'.
        for line in text.split("\n"):
            if not line or line.startswith("<!--"):
                continue
            assert line.startswith("| "), line
            assert line.endswith(" |"), line

    def test_delimiter_has_correct_column_count(self, tmp_path: Path) -> None:
        path = tmp_path / "dl.md"
        MarkdownFormatter().write_rows(
            [{"x": 1, "y": 2, "z": 3}],
            path,
        )
        text = path.read_text(encoding="utf-8")
        delimiter_line = text.split("\n")[1]
        # Three "---" cells expected.
        assert delimiter_line.count("---") == 3


# ---------------------------------------------------------------------------
# HTML comment safety
# ---------------------------------------------------------------------------


class TestMetadataCommentSafety:
    def test_double_dash_replaced(
        self, valid_input_spec_dict: dict[str, Any]
    ) -> None:
        # Construct a metadata whose vdg_version contains '--', which would
        # otherwise terminate the HTML comment early.
        input_spec = InputSpec.model_validate(valid_input_spec_dict)
        meta = OutputMetadata(
            vdg_version="0.1--evil",
            generated_at=datetime(2026, 5, 27, tzinfo=timezone.utc),
            seed=1,
            row_count=0,
            column_count=2,
            output_format="markdown",
            input_spec=input_spec,
        )
        out = render_markdown_table([], metadata=meta)
        # The comment should still be a single well-formed <!-- ... --> block.
        assert out.startswith("<!--")
        assert out.endswith("-->")
        # '--' inside content must be neutralized.
        inner = out[4:-3]  # strip '<!--' and '-->'
        assert "--" not in inner
        assert "0.1__evil" in inner
