"""Empirical KPI-006 / NFR-003 load test.

Generates 10,000,000 rows through the full ``vdg generate`` pipeline and
measures peak resident memory (Windows Working Set, equivalent to RSS on
POSIX). The pass criterion is **peak RSS <= 1 GB**, the budget set by
NFR-003 and KPI-006 in the PRD.

Why ``ctypes.GetProcessMemoryInfo`` instead of ``psutil``?
---------------------------------------------------------
This repo ships with a stdlib-only requirements file for the runtime. Adding
``psutil`` just for an offline load script is overkill; ``ctypes`` reaches
the same numbers (``PROCESS_MEMORY_COUNTERS.WorkingSetSize`` and
``PeakWorkingSetSize``) using only the standard library on Windows.

Usage::

    .venv\\Scripts\\python.exe scripts\\load_test_10m.py
    .venv\\Scripts\\python.exe scripts\\load_test_10m.py --rows 1000000 --chunk-size 50000

The script writes its output CSV under a tempdir, deletes it on success,
and exits ``0`` only if peak RSS <= 1 GB.
"""

from __future__ import annotations

import argparse
import ctypes
import ctypes.wintypes as wt
import hashlib
import os
import platform
import sys
import tempfile
import threading
import time
from pathlib import Path

# Make the package importable when this script is run directly.
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from vdg import __version__
from vdg.engine.seed_manager import SeedManager
from vdg.formatters.csv_formatter import CSVFormatter
from vdg.metadata.recorder import MetadataRecorder
from vdg.observability.audit import AuditLogger
from vdg.schemas.input_spec import InputSpec
from vdg.streaming.checkpoint import Checkpoint
from vdg.streaming.chunker import chunk_rows
from vdg.streaming.generator import generate_rows
from vdg.validators.input_validator import InputValidator
from vdg.validators.semantic_validator import SemanticValidator


# ---------------------------------------------------------------------------
# RSS sampling (Windows -- stdlib only)
# ---------------------------------------------------------------------------


class _PROCESS_MEMORY_COUNTERS(ctypes.Structure):
    _fields_ = [
        ("cb", wt.DWORD),
        ("PageFaultCount", wt.DWORD),
        ("PeakWorkingSetSize", ctypes.c_size_t),
        ("WorkingSetSize", ctypes.c_size_t),
        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
        ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
        ("PagefileUsage", ctypes.c_size_t),
        ("PeakPagefileUsage", ctypes.c_size_t),
    ]


def _current_rss_and_peak() -> tuple[int, int]:
    """Return (current_working_set, peak_working_set) in bytes for this process."""
    if platform.system() != "Windows":
        # Fallback on POSIX -- uses resource module.
        import resource
        usage = resource.getrusage(resource.RUSAGE_SELF)
        rss = usage.ru_maxrss
        # Linux reports KB, macOS reports bytes.
        if sys.platform == "linux":
            rss *= 1024
        return (rss, rss)

    psapi = ctypes.WinDLL("psapi.dll")
    kernel32 = ctypes.WinDLL("kernel32.dll")

    kernel32.GetCurrentProcess.restype = wt.HANDLE
    psapi.GetProcessMemoryInfo.argtypes = [
        wt.HANDLE,
        ctypes.POINTER(_PROCESS_MEMORY_COUNTERS),
        wt.DWORD,
    ]
    psapi.GetProcessMemoryInfo.restype = wt.BOOL

    handle = kernel32.GetCurrentProcess()
    counters = _PROCESS_MEMORY_COUNTERS()
    counters.cb = ctypes.sizeof(_PROCESS_MEMORY_COUNTERS)
    if not psapi.GetProcessMemoryInfo(handle, ctypes.byref(counters), counters.cb):
        err = ctypes.get_last_error() or ctypes.GetLastError()
        raise OSError(f"GetProcessMemoryInfo failed (err={err})")
    return counters.WorkingSetSize, counters.PeakWorkingSetSize


class _RSSSampler:
    """Background sampler that records peak RSS at a fixed cadence."""

    def __init__(self, interval_seconds: float = 0.2) -> None:
        self._interval = interval_seconds
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.peak_rss = 0
        self.samples: list[tuple[float, int]] = []
        self._start_time = 0.0

    def start(self) -> None:
        self._start_time = time.monotonic()
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=2.0)
        # Final sample so we never miss a late spike.
        current, peak = _current_rss_and_peak()
        self.peak_rss = max(self.peak_rss, current, peak)

    def _loop(self) -> None:
        while not self._stop.wait(self._interval):
            current, peak = _current_rss_and_peak()
            self.peak_rss = max(self.peak_rss, current, peak)
            self.samples.append((time.monotonic() - self._start_time, current))


# ---------------------------------------------------------------------------
# Spec
# ---------------------------------------------------------------------------


def _build_spec(rows: int) -> InputSpec:
    """Build the canonical 5-column spec used for the load test."""
    raw = {
        "purpose": "KPI-006 load test (NFR-003 memory budget)",
        "usage": "Confirm streaming generator stays under 1 GB peak RSS",
        "column_count": 5,
        "column_definitions": [
            {"name": "order_id", "dtype": "integer", "min_value": 1, "max_value": 10_000_000_000},
            {"name": "customer_id", "dtype": "integer", "min_value": 1, "max_value": 1_000_000},
            {
                "name": "region",
                "dtype": "categorical",
                "categories": ["seoul", "gyeonggi", "busan", "incheon", "other"],
            },
            {"name": "amount", "dtype": "float", "min_value": 0.0, "max_value": 1_000_000.0},
            {"name": "order_date", "dtype": "date"},
        ],
        "data_context": "Synthetic Korean retail orders, 2024 calendar year",
        "row_count": rows,
        "seed": 20260528,
        "output_format": "csv",
    }
    spec = InputValidator().validate(raw)
    SemanticValidator().validate(spec)
    return spec


# ---------------------------------------------------------------------------
# Pipeline (mirrors cli._stream_csv_with_checkpoint without typer noise)
# ---------------------------------------------------------------------------


def _run_pipeline(spec: InputSpec, output_path: Path, chunk_size: int) -> tuple[int, int]:
    """Run the full streaming pipeline. Returns (rows_written, total_bytes)."""
    seed = SeedManager().resolve(spec.seed)
    formatter = CSVFormatter()
    recorder = MetadataRecorder(vdg_version=__version__)
    recorder.start(spec, seed)

    # Hash the synthetic spec content to populate the checkpoint, which
    # ensures the load script touches the same code path as ``vdg generate``.
    spec_sha = hashlib.sha256(b"load-test-synthetic-spec").hexdigest()
    checkpoint = Checkpoint.create(
        output_path=output_path,
        spec_path=output_path.with_suffix(".spec.synthetic"),
        spec_sha256=spec_sha,
        seed=seed,
        chunk_size=chunk_size,
        total_rows_expected=spec.row_count,
        output_format="csv",
    )

    audit = AuditLogger(destination=os.devnull)  # silence audit output for the benchmark
    audit.record_run_started(
        run_id=checkpoint.run_id,
        seed=seed,
        row_count=spec.row_count,
        output_path=str(output_path),
        output_format="csv",
        spec_path="<load-test>",
    )

    fieldnames = [col.name for col in spec.column_definitions]
    total_rows = 0
    total_bytes = 0
    current_mode = "wb"
    write_header = True

    for part, chunk in enumerate(
        chunk_rows(generate_rows(spec, seed), chunk_size=chunk_size)
    ):
        data = formatter.serialize_chunk(
            chunk, fieldnames=fieldnames, write_header=write_header
        )
        with open(output_path, current_mode) as fp:
            fp.write(data)
        chunk_sha = hashlib.sha256(data).hexdigest()
        checkpoint.record_chunk(
            part=part, rows=len(chunk), sha256=chunk_sha, nbytes=len(data)
        )
        recorder.record_chunk(
            part=part, rows=len(chunk), path=str(output_path), sha256=chunk_sha
        )
        total_rows += len(chunk)
        total_bytes += len(data)
        current_mode = "ab"
        write_header = False

    metadata = recorder.build(row_count=total_rows)
    recorder.write_sidecar(metadata, output_path)
    audit.record_run_completed(
        run_id=checkpoint.run_id,
        rows_written=total_rows,
        output_path=str(output_path),
        duration_seconds=0.0,
    )
    checkpoint.delete()
    return total_rows, total_bytes


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------


def _fmt_bytes(n: int) -> str:
    if n < 1024:
        return f"{n} B"
    units = ["KiB", "MiB", "GiB"]
    val = float(n) / 1024.0
    for u in units:
        if val < 1024 or u == "GiB":
            return f"{val:.2f} {u}"
        val /= 1024.0
    return f"{val:.2f} GiB"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rows", type=int, default=10_000_000)
    parser.add_argument("--chunk-size", type=int, default=50_000)
    parser.add_argument(
        "--keep-output",
        action="store_true",
        help="Keep the generated CSV (default: delete on exit).",
    )
    parser.add_argument(
        "--budget-bytes",
        type=int,
        default=1024 * 1024 * 1024,
        help="Peak-RSS budget in bytes (default: 1 GiB).",
    )
    args = parser.parse_args()

    print("=" * 72)
    print("VDG load test -- KPI-006 / NFR-003")
    print("=" * 72)
    print(f"  rows:        {args.rows:,}")
    print(f"  chunk_size:  {args.chunk_size:,}")
    print(f"  budget:      {_fmt_bytes(args.budget_bytes)}")
    print(f"  python:      {sys.version.split()[0]}")
    print(f"  platform:    {platform.platform()}")
    print("-" * 72)

    spec = _build_spec(args.rows)

    with tempfile.TemporaryDirectory(prefix="vdg-load-") as tmp:
        out = Path(tmp) / "load_test.csv"

        sampler = _RSSSampler(interval_seconds=0.25)
        baseline_rss, _ = _current_rss_and_peak()
        sampler.start()
        t_start = time.perf_counter()

        try:
            rows, nbytes = _run_pipeline(spec, out, args.chunk_size)
        finally:
            sampler.stop()

        elapsed = time.perf_counter() - t_start
        on_disk = out.stat().st_size if out.exists() else 0

        if args.keep_output and out.exists():
            keep_path = Path.cwd() / out.name
            out.replace(keep_path)
            kept_at = str(keep_path)
        else:
            kept_at = None

    peak = sampler.peak_rss
    delta = max(0, peak - baseline_rss)

    print(f"  rows written:       {rows:,}")
    print(f"  csv bytes:          {_fmt_bytes(nbytes)} (file size {_fmt_bytes(on_disk)})")
    print(f"  elapsed:            {elapsed:.2f} s")
    print(f"  throughput:         {rows / elapsed:,.0f} rows/s")
    print(f"  baseline RSS:       {_fmt_bytes(baseline_rss)}")
    print(f"  peak working set:   {_fmt_bytes(peak)}")
    print(f"  peak delta:         {_fmt_bytes(delta)}")
    print(f"  budget:             {_fmt_bytes(args.budget_bytes)}")
    if kept_at:
        print(f"  kept output at:     {kept_at}")
    print("-" * 72)

    if peak <= args.budget_bytes:
        print(f"PASS -- peak {_fmt_bytes(peak)} <= budget {_fmt_bytes(args.budget_bytes)}")
        return 0
    else:
        print(f"FAIL -- peak {_fmt_bytes(peak)} exceeds budget {_fmt_bytes(args.budget_bytes)}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
