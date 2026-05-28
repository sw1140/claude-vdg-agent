"""Unit tests for vdg.formatters.csv_formatter — NFR-007."""

from __future__ import annotations

import csv
from pathlib import Path

import pytest

from vdg.formatters.csv_formatter import CSVFormatter

pytestmark = pytest.mark.unit


_TRICKY_ROWS = [
    {"a": 1, "b": "plain"},
    {"a": 2, "b": "has,comma"},
    {"a": 3, "b": 'has "quote"'},
    {"a": 4, "b": "has\nnewline"},
    {"a": 5, "b": ""},
    {"a": 6, "b": None},
]


class TestCSVFormatterAppendChunk:
    def test_first_call_writes_header_and_rows(self, tmp_path: Path) -> None:
        path = tmp_path / "out.csv"
        fmt = CSVFormatter()
        written = fmt.append_chunk(
            [{"a": 1, "b": "x"}, {"a": 2, "b": "y"}],
            path,
            write_header=True,
        )
        assert written == 2
        text = path.read_text(encoding="utf-8")
        assert text.startswith("a,b\n")
        assert "1,x" in text and "2,y" in text

    def test_subsequent_call_appends_without_header(self, tmp_path: Path) -> None:
        path = tmp_path / "out.csv"
        fmt = CSVFormatter()
        fmt.append_chunk([{"a": 1, "b": "x"}], path, write_header=True)
        fmt.append_chunk([{"a": 2, "b": "y"}], path, write_header=False)
        rows = list(csv.DictReader(path.open(encoding="utf-8")))
        assert rows == [{"a": "1", "b": "x"}, {"a": "2", "b": "y"}]

    def test_empty_chunk_no_op(self, tmp_path: Path) -> None:
        path = tmp_path / "out.csv"
        fmt = CSVFormatter()
        written = fmt.append_chunk([], path, write_header=False)
        assert written == 0
        assert not path.exists()

    def test_empty_chunk_with_explicit_fieldnames_writes_header(self, tmp_path: Path) -> None:
        path = tmp_path / "out.csv"
        fmt = CSVFormatter()
        written = fmt.append_chunk(
            [],
            path,
            write_header=True,
            fieldnames=["a", "b"],
        )
        assert written == 0
        assert path.read_text(encoding="utf-8").strip() == "a,b"


class TestCSVFormatterRFC4180:
    def test_tricky_values_roundtrip_via_csv_module(self, tmp_path: Path) -> None:
        path = tmp_path / "tricky.csv"
        fmt = CSVFormatter()
        fmt.append_chunk(_TRICKY_ROWS, path, write_header=True)
        rows = list(csv.DictReader(path.open(encoding="utf-8")))
        # csv module reads everything as strings; None becomes empty string.
        assert rows[1] == {"a": "2", "b": "has,comma"}
        assert rows[2] == {"a": "3", "b": 'has "quote"'}
        assert rows[3] == {"a": "4", "b": "has\nnewline"}
        assert rows[5] == {"a": "6", "b": ""}

    def test_utf8_no_bom(self, tmp_path: Path) -> None:
        path = tmp_path / "utf8.csv"
        fmt = CSVFormatter()
        fmt.append_chunk([{"a": "한글", "b": "テスト"}], path, write_header=True)
        raw = path.read_bytes()
        assert not raw.startswith(b"\xef\xbb\xbf")  # no BOM
        # Roundtrip via UTF-8.
        text = raw.decode("utf-8")
        assert "한글" in text and "テスト" in text

    def test_lf_line_terminator_by_default(self, tmp_path: Path) -> None:
        path = tmp_path / "lf.csv"
        fmt = CSVFormatter()
        fmt.append_chunk([{"a": 1}, {"a": 2}], path, write_header=True)
        raw = path.read_bytes()
        assert b"\r\n" not in raw
        assert raw.count(b"\n") == 3  # header + 2 rows


class TestCSVFormatterWriteRows:
    def test_writes_full_stream_to_one_file(self, tmp_path: Path) -> None:
        path = tmp_path / "stream.csv"
        fmt = CSVFormatter()
        total = fmt.write_rows(
            ({"a": i, "b": str(i)} for i in range(123)),
            path,
            chunk_size=10,
        )
        assert total == 123
        rows = list(csv.DictReader(path.open(encoding="utf-8")))
        assert len(rows) == 123
        assert rows[0] == {"a": "0", "b": "0"}
        assert rows[-1] == {"a": "122", "b": "122"}

    def test_empty_stream_produces_empty_file(self, tmp_path: Path) -> None:
        path = tmp_path / "empty.csv"
        fmt = CSVFormatter()
        total = fmt.write_rows(iter([]), path)
        assert total == 0
        assert path.exists()
        assert path.read_text(encoding="utf-8") == ""


class TestCSVFormatterPandasCompat:
    """NFR-007 — output must parse losslessly in Pandas."""

    def test_pandas_reads_basic(self, tmp_path: Path) -> None:
        pd = pytest.importorskip("pandas")
        path = tmp_path / "pd.csv"
        CSVFormatter().append_chunk(
            [{"a": 1, "b": "x"}, {"a": 2, "b": "y"}], path, write_header=True
        )
        df = pd.read_csv(path)
        assert list(df.columns) == ["a", "b"]
        assert df.shape == (2, 2)
        assert df.iloc[0]["a"] == 1
        assert df.iloc[1]["b"] == "y"

    def test_pandas_reads_tricky_values(self, tmp_path: Path) -> None:
        pd = pytest.importorskip("pandas")
        path = tmp_path / "pd_tricky.csv"
        CSVFormatter().append_chunk(_TRICKY_ROWS, path, write_header=True)
        df = pd.read_csv(path)
        assert df.iloc[1]["b"] == "has,comma"
        assert df.iloc[2]["b"] == 'has "quote"'
        assert df.iloc[3]["b"] == "has\nnewline"


class TestCSVFormatterPolarsCompat:
    """NFR-007 — output must parse losslessly in Polars."""

    def test_polars_reads_basic(self, tmp_path: Path) -> None:
        pl = pytest.importorskip("polars")
        path = tmp_path / "pl.csv"
        CSVFormatter().append_chunk(
            [{"a": 1, "b": "x"}, {"a": 2, "b": "y"}], path, write_header=True
        )
        df = pl.read_csv(path)
        assert df.columns == ["a", "b"]
        assert df.shape == (2, 2)
        assert df["a"].to_list() == [1, 2]
        assert df["b"].to_list() == ["x", "y"]

    def test_polars_reads_tricky_values(self, tmp_path: Path) -> None:
        pl = pytest.importorskip("polars")
        path = tmp_path / "pl_tricky.csv"
        CSVFormatter().append_chunk(_TRICKY_ROWS, path, write_header=True)
        df = pl.read_csv(path)
        # Polars treats None as null — column b will be Utf8 with nulls.
        b_values = df["b"].to_list()
        assert "has,comma" in b_values
        assert 'has "quote"' in b_values
        assert "has\nnewline" in b_values
