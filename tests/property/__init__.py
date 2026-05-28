"""Property-based tests (hypothesis).

Targets the invariants that ordinary example-based tests miss:
- KPI-005 reproducibility: same (seed, spec) → byte-equal output.
- KPI-001 schema fidelity: output columns/types always match spec.
- Distribution shape stays within tolerance across seeds.
"""
