"""Metadata recording (FR-006, UX-005, SEC-003).

Produces the ``OutputMetadata`` document that travels with every run
(see ``vdg.schemas.output_metadata``). One recorder per run, written atomically
at the end (CSV: sidecar .meta.json; Markdown: HTML comment header).
"""

from vdg.metadata.recorder import MetadataRecorder

__all__ = ["MetadataRecorder"]
