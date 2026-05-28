"""Streaming layer — the core of NFR-003 (RAM ≤ 1GB at 10M rows).

Modules
-------
- ``generator``  — row-level Python generator (FR-004). One row in memory at a time.
- ``chunker``    — splits the row stream into N-row chunks for output files (FR-011).
- ``checkpoint`` — records last-completed chunk to enable resume (NFR-004).

Anti-pattern reminder (Implementation Notes §12.3): never materialize a full
DataFrame here. Generators yield, chunkers flush, checkpoints record.
"""

from vdg.streaming.chunker import chunk_rows
from vdg.streaming.generator import generate_rows

__all__ = ["generate_rows", "chunk_rows"]
