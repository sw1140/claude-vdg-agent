"""Pydantic v2 data models — the canonical internal representation of a VDG job.

Modules
-------
- ``column_spec``     — column definition model (FR-002, DR-004).
- ``input_spec``      — the 6 required user inputs (FR-001, DR-001 ~ DR-006).
- ``output_metadata`` — output metadata schema (FR-006, SEC-003).
"""

from vdg.schemas.column_spec import ColumnDataType, ColumnSpec
from vdg.schemas.input_spec import InputSpec
from vdg.schemas.output_metadata import ChunkInfo, OutputMetadata

__all__ = [
    "ColumnDataType",
    "ColumnSpec",
    "InputSpec",
    "ChunkInfo",
    "OutputMetadata",
]
