"""pytest fixtures shared across all test layers."""

from __future__ import annotations

from typing import Any

import pytest


@pytest.fixture
def valid_column_dict() -> dict[str, Any]:
    """A minimal but valid ColumnSpec input dict."""
    return {
        "name": "order_id",
        "dtype": "integer",
        "min_value": 1,
        "max_value": 1_000_000,
    }


@pytest.fixture
def valid_categorical_column_dict() -> dict[str, Any]:
    """A categorical column with explicit distribution."""
    return {
        "name": "region",
        "dtype": "categorical",
        "categories": ["seoul", "busan"],
        "distribution": {"seoul": 0.7, "busan": 0.3},
    }


@pytest.fixture
def valid_input_spec_dict(
    valid_column_dict: dict[str, Any],
    valid_categorical_column_dict: dict[str, Any],
) -> dict[str, Any]:
    """A complete valid input spec dict the InputValidator should accept."""
    return {
        "purpose": "SQL model unit testing",
        "usage": "Validate sales aggregation queries",
        "column_count": 2,
        "column_definitions": [valid_column_dict, valid_categorical_column_dict],
        "data_context": "Korean retail sales, 2024",
        "row_count": 1_000,
        "seed": 42,
        "output_format": "csv",
    }
