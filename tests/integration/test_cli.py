"""End-to-end integration tests for the CLI.

Exercises the full pipeline behind ``vdg validate / preview / generate``:

    YAML/JSON spec → InputValidator → SemanticValidator
    → SeedManager → generate_rows → chunker → CSV/Markdown formatter
    → MetadataRecorder → sidecar JSON

Uses :class:`typer.testing.CliRunner` for in-process invocation, which keeps
the test suite fast and avoids subprocess shell encoding pitfalls. The
PowerShell smoke test in the suite below verifies that the same flow works
when invoked via ``python -m vdg`` from a real shell.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from copy import deepcopy
from pathlib import Path
from typing import Any

import pytest
import yaml
from typer.testing import CliRunner

from vdg.cli import app

pytestmark = pytest.mark.integration

runner = CliRunner()


# ---------------------------------------------------------------------------
# fixtures — a canonical spec used across the suite
# ---------------------------------------------------------------------------


@pytest.fixture
def minimal_spec_dict() -> dict[str, Any]:
    return {
        "purpose": "integration test",
        "usage": "end-to-end CLI smoke",
        "column_count": 3,
        "column_definitions": [
            {"name": "id", "dtype": "integer", "min_value": 1, "max_value": 1_000_000},
            {
                "name": "region",
                "dtype": "categorical",
                "categories": ["seoul", "busan"],
                "distribution": {"seoul": 0.7, "busan": 0.3},
            },
            {"name": "amount", "dtype": "float", "min_value": 0.0, "max_value": 100.0},
        ],
        "data_context": "Korean retail mock sales, 2024",
        "row_count": 50,
        "seed": 42,
        "output_format": "csv",
    }


@pytest.fixture
def yaml_spec(tmp_path: Path, minimal_spec_dict: dict[str, Any]) -> Path:
    path = tmp_path / "spec.yaml"
    path.write_text(yaml.safe_dump(minimal_spec_dict), encoding="utf-8")
    return path


@pytest.fixture
def json_spec(tmp_path: Path, minimal_spec_dict: dict[str, Any]) -> Path:
    path = tmp_path / "spec.json"
    path.write_text(json.dumps(minimal_spec_dict), encoding="utf-8")
    return path


# ---------------------------------------------------------------------------
# vdg validate
# ---------------------------------------------------------------------------


class TestValidateCommand:
    def test_yaml_spec_validates(self, yaml_spec: Path) -> None:
        result = runner.invoke(app, ["validate", str(yaml_spec)])
        assert result.exit_code == 0, result.output
        assert "[OK]" in result.output

    def test_json_spec_validates(self, json_spec: Path) -> None:
        result = runner.invoke(app, ["validate", str(json_spec)])
        assert result.exit_code == 0, result.output
        assert "[OK]" in result.output

    def test_missing_required_field_reports_vdg_e002(
        self, tmp_path: Path, minimal_spec_dict: dict[str, Any]
    ) -> None:
        bad = deepcopy(minimal_spec_dict)
        del bad["purpose"]
        spec = tmp_path / "spec.yaml"
        spec.write_text(yaml.safe_dump(bad), encoding="utf-8")
        result = runner.invoke(app, ["validate", str(spec)])
        assert result.exit_code == 2
        assert "VDG-E002" in result.output

    def test_semantic_failure_reports_correct_code(
        self, tmp_path: Path, minimal_spec_dict: dict[str, Any]
    ) -> None:
        bad = deepcopy(minimal_spec_dict)
        # Make id self-reference itself — should trigger VDG-E202.
        bad["column_definitions"][0]["references"] = "id"
        spec = tmp_path / "spec.yaml"
        spec.write_text(yaml.safe_dump(bad), encoding="utf-8")
        result = runner.invoke(app, ["validate", str(spec)])
        assert result.exit_code == 2
        assert "VDG-E202" in result.output

    def test_unsupported_extension_rejected(self, tmp_path: Path) -> None:
        spec = tmp_path / "spec.txt"
        spec.write_text("not yaml or json", encoding="utf-8")
        result = runner.invoke(app, ["validate", str(spec)])
        assert result.exit_code == 2
        assert "VDG-E" in result.output

    def test_malformed_yaml_reports_parse_error(self, tmp_path: Path) -> None:
        spec = tmp_path / "spec.yaml"
        spec.write_text("not: valid: yaml: : :", encoding="utf-8")
        result = runner.invoke(app, ["validate", str(spec)])
        assert result.exit_code == 2


# ---------------------------------------------------------------------------
# vdg preview
# ---------------------------------------------------------------------------


class TestPreviewCommand:
    def test_default_20_rows(self, yaml_spec: Path) -> None:
        result = runner.invoke(app, ["preview", str(yaml_spec)])
        assert result.exit_code == 0, result.output
        # Header + delimiter + 20 rows = 22 table lines.
        table_lines = [
            line for line in result.output.split("\n")
            if line.startswith("| ")
        ]
        assert len(table_lines) == 22  # header + delimiter + 20 data rows
        assert table_lines[0] == "| id | region | amount |"
        assert table_lines[1] == "| --- | --- | --- |"

    def test_custom_row_count_via_n(self, yaml_spec: Path) -> None:
        result = runner.invoke(app, ["preview", str(yaml_spec), "-n", "5"])
        assert result.exit_code == 0
        table_lines = [
            line for line in result.output.split("\n")
            if line.startswith("| ")
        ]
        # header + delimiter + 5 rows
        assert len(table_lines) == 7

    def test_caps_at_spec_row_count(
        self, tmp_path: Path, minimal_spec_dict: dict[str, Any]
    ) -> None:
        small = deepcopy(minimal_spec_dict)
        small["row_count"] = 3
        spec = tmp_path / "small.yaml"
        spec.write_text(yaml.safe_dump(small), encoding="utf-8")
        # Ask for 20 but only 3 available.
        result = runner.invoke(app, ["preview", str(spec), "-n", "20"])
        assert result.exit_code == 0
        table_lines = [
            line for line in result.output.split("\n")
            if line.startswith("| ")
        ]
        assert len(table_lines) == 5  # 3 rows + header + delimiter


# ---------------------------------------------------------------------------
# vdg generate
# ---------------------------------------------------------------------------


class TestGenerateCSV:
    def test_csv_file_written(self, yaml_spec: Path, tmp_path: Path) -> None:
        outdir = tmp_path / "out"
        result = runner.invoke(
            app,
            ["generate", str(yaml_spec), "-o", str(outdir), "--no-preview"],
        )
        assert result.exit_code == 0, result.output
        csv_path = outdir / "spec.csv"
        assert csv_path.exists()

        # Header + 50 rows.
        lines = csv_path.read_text(encoding="utf-8").rstrip("\n").split("\n")
        assert lines[0] == "id,region,amount"
        assert len(lines) == 51

    def test_metadata_sidecar_written(
        self, yaml_spec: Path, tmp_path: Path
    ) -> None:
        outdir = tmp_path / "out"
        runner.invoke(
            app,
            ["generate", str(yaml_spec), "-o", str(outdir), "--no-preview"],
        )
        meta_path = outdir / "spec.meta.json"
        assert meta_path.exists()
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        assert meta["seed"] == 42
        assert meta["row_count"] == 50
        assert meta["column_count"] == 3
        assert meta["output_format"] == "csv"
        assert meta["synthetic"] is True  # SEC-003

    def test_csv_pandas_compatible(
        self, yaml_spec: Path, tmp_path: Path
    ) -> None:
        pd = pytest.importorskip("pandas")
        outdir = tmp_path / "out"
        runner.invoke(
            app,
            ["generate", str(yaml_spec), "-o", str(outdir), "--no-preview"],
        )
        df = pd.read_csv(outdir / "spec.csv")
        assert list(df.columns) == ["id", "region", "amount"]
        assert df.shape == (50, 3)
        assert set(df["region"].unique()) <= {"seoul", "busan"}

    def test_csv_polars_compatible(
        self, yaml_spec: Path, tmp_path: Path
    ) -> None:
        pl = pytest.importorskip("polars")
        outdir = tmp_path / "out"
        runner.invoke(
            app,
            ["generate", str(yaml_spec), "-o", str(outdir), "--no-preview"],
        )
        df = pl.read_csv(outdir / "spec.csv")
        assert df.columns == ["id", "region", "amount"]
        assert df.shape == (50, 3)


class TestGenerateMarkdown:
    def test_markdown_file_written(
        self, tmp_path: Path, minimal_spec_dict: dict[str, Any]
    ) -> None:
        md_spec_dict = deepcopy(minimal_spec_dict)
        md_spec_dict["output_format"] = "markdown"
        spec = tmp_path / "spec.yaml"
        spec.write_text(yaml.safe_dump(md_spec_dict), encoding="utf-8")
        outdir = tmp_path / "out"
        result = runner.invoke(
            app,
            ["generate", str(spec), "-o", str(outdir), "--no-preview"],
        )
        assert result.exit_code == 0, result.output
        md_path = outdir / "spec.md"
        assert md_path.exists()

        text = md_path.read_text(encoding="utf-8")
        # SEC-003 label
        assert "<!-- VDG Synthetic Data" in text
        # Header + delimiter
        assert "| id | region | amount |" in text
        assert "| --- | --- | --- |" in text
        # Metadata sidecar also written.
        assert (outdir / "spec.meta.json").exists()


class TestGenerateReproducibility:
    """KPI-005 at the CLI boundary — same spec twice yields byte-identical output."""

    def test_same_seed_same_csv(
        self, yaml_spec: Path, tmp_path: Path
    ) -> None:
        a_dir = tmp_path / "a"
        b_dir = tmp_path / "b"
        runner.invoke(
            app, ["generate", str(yaml_spec), "-o", str(a_dir), "--no-preview"]
        )
        runner.invoke(
            app, ["generate", str(yaml_spec), "-o", str(b_dir), "--no-preview"]
        )
        assert (a_dir / "spec.csv").read_bytes() == (b_dir / "spec.csv").read_bytes()


class TestGeneratePreviewGate:
    def test_yes_flag_skips_confirmation(
        self, yaml_spec: Path, tmp_path: Path
    ) -> None:
        outdir = tmp_path / "out"
        result = runner.invoke(
            app,
            ["generate", str(yaml_spec), "-o", str(outdir), "--yes"],
        )
        assert result.exit_code == 0, result.output
        # Preview should be shown in stdout.
        assert "--- preview ---" in result.output
        assert "--- end preview ---" in result.output
        # File still written.
        assert (outdir / "spec.csv").exists()


class TestGenerateErrors:
    def test_invalid_spec_exits_2_no_files(
        self, tmp_path: Path, minimal_spec_dict: dict[str, Any]
    ) -> None:
        bad = deepcopy(minimal_spec_dict)
        bad["row_count"] = -1
        spec = tmp_path / "spec.yaml"
        spec.write_text(yaml.safe_dump(bad), encoding="utf-8")
        outdir = tmp_path / "out"
        result = runner.invoke(
            app,
            ["generate", str(spec), "-o", str(outdir), "--no-preview"],
        )
        assert result.exit_code == 2
        # No CSV should be written when validation fails.
        assert not (outdir / "spec.csv").exists()


# ---------------------------------------------------------------------------
# PowerShell smoke test — same flow via real subprocess
# ---------------------------------------------------------------------------


@pytest.mark.skipif(
    sys.platform != "win32",
    reason="PowerShell smoke test is Windows-specific",
)
class TestPowerShellSmoke:
    """Run the CLI as a subprocess to confirm Windows stdout encoding is sane."""

    def test_validate_via_python_module(
        self, yaml_spec: Path, tmp_path: Path
    ) -> None:
        env = dict(os.environ)
        env["PYTHONIOENCODING"] = "utf-8"
        result = subprocess.run(
            [sys.executable, "-m", "vdg", "validate", str(yaml_spec)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            env=env,
            timeout=30,
            check=False,
        )
        assert result.returncode == 0, (result.stdout, result.stderr)
        assert "[OK]" in result.stdout

    def test_generate_csv_via_python_module(
        self, yaml_spec: Path, tmp_path: Path
    ) -> None:
        outdir = tmp_path / "out"
        env = dict(os.environ)
        env["PYTHONIOENCODING"] = "utf-8"
        result = subprocess.run(
            [
                sys.executable,
                "-m",
                "vdg",
                "generate",
                str(yaml_spec),
                "-o",
                str(outdir),
                "--no-preview",
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            env=env,
            timeout=30,
            check=False,
        )
        assert result.returncode == 0, (result.stdout, result.stderr)
        assert (outdir / "spec.csv").exists()
        assert (outdir / "spec.meta.json").exists()
