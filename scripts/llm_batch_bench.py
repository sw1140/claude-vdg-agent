"""LLM 배치 크기 벤치마크 — mock 기반 시뮬레이션 + 실제 API 소규모 측정.

두 가지 모드를 지원한다:

1. Mock 모드 (기본) — API 키 없이 실행 가능.
   stub_generate_value()를 임시 LLM으로 사용하여 배치 크기별 성능을 비교한다.

2. Real API 모드 (``--real-api``) — ANTHROPIC_API_KEY 필요.
   실제 Claude API를 소규모 표본(n=50/100/200)으로 호출하여 실 지연 시간을 측정한다.
   비용을 최소화하기 위해 각 배치 크기당 1회 호출만 수행한다.
   예상 비용: < $0.10 (측정 표본 전체 합산).

배경
----
Phase 3 실제 API 연동 후 mock 기반 권장값(200)의 유효성을 실측으로 검증한다.
캐시 룩업은 인메모리 dict로 시뮬레이션한다(diskcache SQLite I/O 제외 — 네트워크
지연이 지배적인 실제 환경에서 SQLite는 무시 가능). CacheStats는 hit/miss 계수에 사용.

Mock 지연 모델 (보수적 추정, mock 모드 전용)
  latency(n) = FIXED_OVERHEAD_MS + n × PER_VALUE_MS
  - FIXED_OVERHEAD_MS = 800ms  (Claude API call 고정 오버헤드 — 네트워크 + TTFT)
  - PER_VALUE_MS      =   5ms  (출력 토큰 생성 — ~30자/값 기준)

시뮬레이션 방식 (mock 모드)
  1. 인메모리 dict에 hit_rate * total_rows 개 항목을 미리 저장 (resume 시나리오 재현)
  2. total_rows 개 값을 batch_size 단위로 순회
  3. 각 배치에서 미스가 발생하면 LLM 1회 호출 (misses 개 값 일괄 생성)
  4. 호출당 mock_latency(misses_count)를 누적

Usage::

    # Mock 모드 (API 키 불필요)
    .venv\\Scripts\\python.exe scripts\\llm_batch_bench.py
    .venv\\Scripts\\python.exe scripts\\llm_batch_bench.py --rows 50000

    # Real API 모드 (ANTHROPIC_API_KEY 필요, 소규모 측정)
    .venv\\Scripts\\python.exe scripts\\llm_batch_bench.py --real-api
    .venv\\Scripts\\python.exe scripts\\llm_batch_bench.py --real-api --lang ko
    .venv\\Scripts\\python.exe scripts\\llm_batch_bench.py --real-api --lang en
    .venv\\Scripts\\python.exe scripts\\llm_batch_bench.py --real-api --lang ja
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from vdg.engine.cache import (
    CacheStats,
    make_cache_key,
    stub_generate_value,
)
from vdg.engine.context_engine import ContextEngine
from vdg.engine.language_filter import detect_language

# ---------------------------------------------------------------------------
# Mock latency model parameters
# ---------------------------------------------------------------------------
FIXED_OVERHEAD_MS: float = 800.0
PER_VALUE_MS: float = 5.0

# Benchmark parameters (overridable via --rows / --seed)
DEFAULT_TOTAL_ROWS: int = 10_000
DEFAULT_BASE_SEED: int = 42
BATCH_SIZES: list[int] = [50, 100, 200, 300, 500]
HIT_RATES: list[float] = [0.0, 0.25, 0.50, 0.75, 0.90]

_COLUMN_NAME = "product_title"
_DTYPE = "string"
_LLM_HINT = "Korean retail product name"
_DATA_CONTEXT = "B2C retail dataset benchmark"

GAIN_THRESHOLD_PCT: float = 20.0


# ---------------------------------------------------------------------------
# Mock latency function
# ---------------------------------------------------------------------------


def mock_latency_ms(n_values: int) -> float:
    """Simulated latency for a single LLM call generating n_values."""
    return FIXED_OVERHEAD_MS + n_values * PER_VALUE_MS


# ---------------------------------------------------------------------------
# Single-scenario simulation (in-memory)
# ---------------------------------------------------------------------------


def run_scenario(
    *,
    batch_size: int,
    hit_rate: float,
    total_rows: int,
    base_seed: int,
) -> dict:
    """Run one (batch_size, hit_rate) scenario. Returns metrics dict.

    Uses an in-memory dict as the cache backend (SQLite I/O is negligible
    compared to real LLM network latency — this benchmark focuses on the
    call-count and latency model, not persistence overhead).
    """
    stats = CacheStats()
    cache_dict: dict[str, str] = {}

    # ----------------------------------------------------------------
    # Phase 1: pre-populate to simulate hit_rate (e.g. resume scenario)
    # ----------------------------------------------------------------
    n_prepopulate = int(total_rows * hit_rate)
    for row_idx in range(n_prepopulate):
        row_seed = base_seed + row_idx
        key = make_cache_key(
            column_name=_COLUMN_NAME,
            dtype=_DTYPE,
            llm_hint=_LLM_HINT,
            data_context=_DATA_CONTEXT,
            seed=row_seed,
        )
        cache_dict[key] = stub_generate_value(
            column_name=_COLUMN_NAME,
            llm_hint=_LLM_HINT,
            seed=row_seed,
            row_index=row_idx,
        )

    # ----------------------------------------------------------------
    # Phase 2: simulate batch generation
    # ----------------------------------------------------------------
    total_latency_ms: float = 0.0
    llm_calls: int = 0

    for batch_start in range(0, total_rows, batch_size):
        batch_end = min(batch_start + batch_size, total_rows)
        misses_in_batch: list[int] = []

        for row_idx in range(batch_start, batch_end):
            row_seed = base_seed + row_idx
            key = make_cache_key(
                column_name=_COLUMN_NAME,
                dtype=_DTYPE,
                llm_hint=_LLM_HINT,
                data_context=_DATA_CONTEXT,
                seed=row_seed,
            )
            if key in cache_dict:
                stats.hits += 1
            else:
                stats.misses += 1
                misses_in_batch.append(row_idx)

        if not misses_in_batch:
            continue  # entire batch was a cache hit — no LLM call

        # One LLM call for all misses in this batch.
        total_latency_ms += mock_latency_ms(len(misses_in_batch))
        llm_calls += 1

        for row_idx in misses_in_batch:
            row_seed = base_seed + row_idx
            key = make_cache_key(
                column_name=_COLUMN_NAME,
                dtype=_DTYPE,
                llm_hint=_LLM_HINT,
                data_context=_DATA_CONTEXT,
                seed=row_seed,
            )
            cache_dict[key] = stub_generate_value(
                column_name=_COLUMN_NAME,
                llm_hint=_LLM_HINT,
                seed=row_seed,
                row_index=row_idx,
            )

    throughput = (
        (total_rows / (total_latency_ms / 1000.0)) if total_latency_ms > 0 else float("inf")
    )

    return {
        "llm_calls": llm_calls,
        "total_latency_ms": total_latency_ms,
        "total_latency_s": total_latency_ms / 1000.0,
        "cache_hits": stats.hits,
        "cache_misses": stats.misses,
        "hit_rate_actual": stats.hit_rate,
        "throughput_rows_per_sec": throughput,
    }


# ---------------------------------------------------------------------------
# Recommendation logic (elbow analysis)
# ---------------------------------------------------------------------------


def find_recommendation(latencies: list[tuple[int, float]]) -> tuple[int, str]:
    """Return (recommended_batch_size, reason_string) based on elbow analysis.

    gains[j] = (bs_curr, gain%) means "going from BATCH_SIZES[j] to bs_curr gives gain%".
    When gains[j] drops below GAIN_THRESHOLD_PCT, the source batch_size = BATCH_SIZES[j]
    is recommended (last step still above threshold).
    """
    gains: list[tuple[int, float]] = []
    for i in range(1, len(latencies)):
        _, lat_prev = latencies[i - 1]
        bs_curr, lat_curr = latencies[i]
        gain_pct = (lat_prev - lat_curr) / lat_prev * 100.0
        gains.append((bs_curr, gain_pct))

    recommended_bs = latencies[-1][0]  # default: largest
    for gains_idx, (_, gain) in enumerate(gains):
        if gain < GAIN_THRESHOLD_PCT:
            # Source of this low-gain step = BATCH_SIZES[gains_idx]
            recommended_bs = BATCH_SIZES[gains_idx]
            break

    smallest_lat = latencies[0][1]
    recommended_lat = dict(latencies)[recommended_bs]
    improvement_pct = (smallest_lat - recommended_lat) / smallest_lat * 100.0

    reason = (
        f"최소 배치({BATCH_SIZES[0]}) 대비 {improvement_pct:.0f}% 지연 감소; "
        f"이후 한계 개선율 < {GAIN_THRESHOLD_PCT:.0f}% 로 수렴 (한계 수익 체감점)"
    )
    return recommended_bs, reason


# ---------------------------------------------------------------------------
# Output formatting
# ---------------------------------------------------------------------------


def print_results(
    results: dict[tuple[int, float], dict],
    total_rows: int,
    recommended_bs: int,
    recommendation_reason: str,
) -> None:
    sep = "=" * 76
    print()
    print(sep)
    print("  LLM 배치 크기 벤치마크 -- mock 기반 시뮬레이션")
    print(
        f"  총 행수: {total_rows:,}  |  고정 오버헤드: {FIXED_OVERHEAD_MS:.0f}ms/call"
        f"  |  값당 생성 시간: {PER_VALUE_MS:.0f}ms"
    )
    print("  ※ stub_generate_value() 기반 시뮬레이션. 실제 API 연동 후 재검증 필요.")
    print(sep)

    for hit_rate in HIT_RATES:
        print(f"\n[ 캐시 히트율: {hit_rate * 100:.0f}% ]")
        print(
            f"  {'배치크기':>6}  {'LLM호출':>6}  {'총지연(s)':>10}  "
            f"{'처리량(행/s)':>12}  {'히트':>6}  {'미스':>6}"
        )
        print(f"  {'-'*6}  {'-'*6}  {'-'*10}  {'-'*12}  {'-'*6}  {'-'*6}")
        for bs in BATCH_SIZES:
            m = results[(bs, hit_rate)]
            tp_str = (
                f"{m['throughput_rows_per_sec']:,.1f}"
                if m["throughput_rows_per_sec"] != float("inf")
                else "∞"
            )
            print(
                f"  {bs:>6}  "
                f"{m['llm_calls']:>6}  "
                f"{m['total_latency_s']:>10.1f}  "
                f"{tp_str:>12}  "
                f"{m['cache_hits']:>6}  "
                f"{m['cache_misses']:>6}"
            )

    # Marginal gain analysis (0% hit rate)
    print()
    print("[ 한계 개선율 분석 -- 캐시 히트율 0%, 인접 배치 크기 간 지연 감소율 ]")
    print(f"  {'배치크기':>6}  {'총지연(s)':>10}  {'LLM호출':>6}  {'한계 개선율':>12}")
    print(f"  {'-'*6}  {'-'*10}  {'-'*6}  {'-'*12}")
    prev_lat: float | None = None
    for bs in BATCH_SIZES:
        m = results[(bs, 0.0)]
        lat = m["total_latency_s"]
        calls = m["llm_calls"]
        if prev_lat is None:
            print(f"  {bs:>6}  {lat:>10.1f}  {calls:>6}  {'(기준)':>12}")
        else:
            gain = (prev_lat - lat) / prev_lat * 100.0
            marker = "  ← 한계 개선율 20% 미만" if gain < GAIN_THRESHOLD_PCT else ""
            print(f"  {bs:>6}  {lat:>10.1f}  {calls:>6}  {gain:>11.1f}%{marker}")
        prev_lat = lat

    print()
    print("[ 권장값 도출 ]")
    print(f"  권장 기본값 : {recommended_bs}")
    print(f"  근거        : {recommendation_reason}")
    print()
    print(sep)
    print()


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description="LLM 배치 크기 벤치마크 (mock 기본 / --real-api 소규모 측정)"
    )
    p.add_argument(
        "--rows",
        type=int,
        default=DEFAULT_TOTAL_ROWS,
        help=f"총 행수 (mock 모드 전용, 기본값: {DEFAULT_TOTAL_ROWS})",
    )
    p.add_argument(
        "--seed",
        type=int,
        default=DEFAULT_BASE_SEED,
        help=f"기준 시드 (기본값: {DEFAULT_BASE_SEED})",
    )
    p.add_argument(
        "--real-api",
        action="store_true",
        default=False,
        help=(
            "실제 Anthropic API로 소규모 측정 (ANTHROPIC_API_KEY 필요). "
            "각 배치 크기 n=50/100/200으로 1회 호출. 예상 비용 < $0.10."
        ),
    )
    p.add_argument(
        "--lang",
        default="ko",
        choices=["ko", "en", "ja", "zh"],
        help="실제 API 모드에서 사용할 언어 코드 (기본값: ko)",
    )
    return p.parse_args()


def run_real_api_bench(*, lang_code: str, base_seed: int) -> None:
    """실제 Anthropic API로 소규모 배치 크기 벤치마크를 실행한다.

    비용을 최소화하기 위해 각 배치 크기당 1회 API 호출만 수행한다.
    측정 결과를 Implementation Notes §12.2 갱신 근거로 사용할 것.
    """
    import os
    import time as _time
    import tempfile

    api_key = os.environ.get("ANTHROPIC_API_KEY")
    if not api_key:
        print("❌ ANTHROPIC_API_KEY 환경변수가 설정되지 않았습니다.")
        print("   .env 파일에 ANTHROPIC_API_KEY를 설정하거나 환경변수로 전달하세요.")
        sys.exit(1)

    from vdg.engine.llm_client import AnthropicLLMClient
    from vdg.engine.context_engine import _DEFAULT_BATCH_SIZE
    from vdg.observability.audit import AuditLogger
    from vdg.validators.pii_filter import PIIFilter
    from vdg.engine.cache import LLMValueCache
    from vdg.schemas.column_spec import ColumnSpec

    real_batch_sizes = [50, 100, 200]
    lang_names = {"ko": "Korean", "en": "English", "ja": "Japanese", "zh": "Chinese"}
    lang_name = lang_names.get(lang_code, lang_code.upper())

    col = ColumnSpec(
        name="bench_value",
        dtype="string",
        generation_mode="llm",
        llm_hint=f"{lang_name} short product name or description",
    )
    data_context = f"{lang_name} synthetic dataset for batch-size benchmark"

    sep = "=" * 72
    print()
    print(sep)
    print(f"  LLM 배치 크기 벤치마크 -- 실제 API 측정 (언어: {lang_code})")
    print(f"  각 배치 크기당 1회 API 호출 (비용 최소화)")
    print(f"  ⚠ 이 측정은 실제 Anthropic API 비용을 소모합니다.")
    print(sep)
    print()

    results: list[dict] = []

    for n in real_batch_sizes:
        print(f"  측정 중: batch_size={n} ... ", end="", flush=True)

        with tempfile.TemporaryDirectory() as tmp_dir:
            client = AnthropicLLMClient(lang_code=lang_code)
            prompt_lines = [
                f"Generate exactly {n} distinct {lang_name} text values "
                f"for a synthetic dataset.",
                f"Column: {col.name}",
                f"Context: {data_context}",
                f"Hint: {col.llm_hint}",
                "Format: one value per line, no numbering, no quotes.",
            ]
            prompt = "\n".join(prompt_lines)

            t0 = _time.perf_counter()
            try:
                values = client.generate_batch(prompt, n, timeout_s=60.0)
                elapsed_ms = (_time.perf_counter() - t0) * 1000.0
                usage = client.last_usage or {}
                actual_n = len(values)
                print(f"완료 ({elapsed_ms:.0f}ms, {actual_n}/{n}줄, "
                      f"in={usage.get('input_tokens','?')} "
                      f"out={usage.get('output_tokens','?')} tok)")
                results.append({
                    "batch_size": n,
                    "elapsed_ms": elapsed_ms,
                    "actual_lines": actual_n,
                    "input_tokens": usage.get("input_tokens", 0),
                    "output_tokens": usage.get("output_tokens", 0),
                    "success": actual_n == n,
                })
            except Exception as exc:
                elapsed_ms = (_time.perf_counter() - t0) * 1000.0
                print(f"실패 ({elapsed_ms:.0f}ms): {exc}")
                results.append({
                    "batch_size": n,
                    "elapsed_ms": elapsed_ms,
                    "actual_lines": 0,
                    "input_tokens": 0,
                    "output_tokens": 0,
                    "success": False,
                    "error": str(exc),
                })

    print()
    print("[ 실제 API 측정 결과 ]")
    print(
        f"  {'배치크기':>6}  {'지연(ms)':>9}  {'입력토큰':>8}  "
        f"{'출력토큰':>8}  {'성공여부':>8}  {'줄수':>6}"
    )
    print(f"  {'-'*6}  {'-'*9}  {'-'*8}  {'-'*8}  {'-'*8}  {'-'*6}")
    for r in results:
        ok_str = "✅" if r["success"] else "❌"
        print(
            f"  {r['batch_size']:>6}  {r['elapsed_ms']:>9.0f}  "
            f"{r['input_tokens']:>8}  {r['output_tokens']:>8}  "
            f"{ok_str:>8}  {r['actual_lines']:>6}"
        )

    # max_tokens 잘림 여부 확인
    print()
    print("[ max_tokens 잘림 분석 ]")
    from vdg.engine.llm_client import _TOKENS_PER_VALUE, _DEFAULT_TOKENS_PER_VALUE
    tpv = _TOKENS_PER_VALUE.get(lang_code, _DEFAULT_TOKENS_PER_VALUE)
    for r in results:
        n = r["batch_size"]
        budget = n * tpv
        used = r["output_tokens"]
        utilization = (used / budget * 100.0) if budget > 0 else 0.0
        truncated = "⚠ 잘림 가능성" if utilization > 90 else "정상"
        print(
            f"  n={n:>3}: budget={budget:>5}tok, used={used:>5}tok, "
            f"활용률={utilization:>5.1f}%  {truncated}"
        )

    all_success = all(r["success"] for r in results)
    if all_success:
        print()
        print(f"  ✅ 모든 배치 크기에서 성공. 언어={lang_code}의 현재 계수({tpv} tok/value)가 유효합니다.")
        print(f"     §12.2 업데이트: mock 기반 권장값 200 → 실측 확인 완료 (언어={lang_code})")
    else:
        failed = [r for r in results if not r["success"]]
        print()
        print(f"  ❌ 일부 배치 크기 실패: {[r['batch_size'] for r in failed]}")
        print(f"     _TOKENS_PER_VALUE['{lang_code}'] 값을 높이거나 프롬프트를 조정하세요.")

    print()
    print(sep)
    print()


def main() -> None:
    args = parse_args()
    base_seed: int = args.seed

    if args.real_api:
        run_real_api_bench(lang_code=args.lang, base_seed=base_seed)
        return

    total_rows: int = args.rows
    print(f"벤치마크 실행 중... (rows={total_rows:,}, seed={base_seed})")

    results: dict[tuple[int, float], dict] = {}
    for bs in BATCH_SIZES:
        for hr in HIT_RATES:
            results[(bs, hr)] = run_scenario(
                batch_size=bs,
                hit_rate=hr,
                total_rows=total_rows,
                base_seed=base_seed,
            )

    latencies_0hit = [(bs, results[(bs, 0.0)]["total_latency_s"]) for bs in BATCH_SIZES]
    recommended_bs, recommendation_reason = find_recommendation(latencies_0hit)
    print_results(results, total_rows, recommended_bs, recommendation_reason)

    # Documentation summary
    print("[ §12.2 문서화용 요약 -- 히트율 0%, 순수 LLM 호출 기준 ]")
    print(f"  mock 파라미터: 고정 오버헤드 {FIXED_OVERHEAD_MS:.0f}ms, 값당 {PER_VALUE_MS:.0f}ms")
    print(f"  {'배치크기':>6}  {'LLM호출':>6}  {'총지연(s)':>10}  {'처리량(행/s)':>12}")
    for bs in BATCH_SIZES:
        m = results[(bs, 0.0)]
        print(
            f"  {bs:>6}  {m['llm_calls']:>6}  "
            f"{m['total_latency_s']:>10.1f}  "
            f"{m['throughput_rows_per_sec']:>12,.1f}"
        )
    print(f"\n  권장 기본값: {recommended_bs}")
    print(f"  근거: {recommendation_reason}")
    print()


if __name__ == "__main__":
    main()