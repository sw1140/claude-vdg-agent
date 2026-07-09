# Implementation Notes: Virtual Data Generator Agent (VDG Agent)

본 문서는 `vdg-agent-prd.md`의 요구사항을 구현 단계로 옮기기 위한 **기술적·아키텍처적·운영적 참고 노트**이다. 본 문서는 최종 설계 사양이 아니며, MVP 구현 의사결정의 출발점으로 사용한다.

---

## 1. Overview

| 항목 | 내용 |
|---|---|
| Product | Virtual Data Generator Agent (VDG Agent) |
| MVP Scope | FR-001 ~ FR-010, NFR-001 ~ NFR-007 |
| Primary Outputs | CSV (RFC 4180), Markdown table (GFM) |
| Key Architectural Principle | **Streaming-first**: 메모리에 전체 데이터셋을 적재하지 않는다. |
| Determinism | Seeded RNG 기반 결정론적 생성 (FR-008) |

---

## 2. Recommended Architecture

### 2.1 High-Level Component Diagram

```text
┌────────────────────────────────────────────────────────────┐
│                       User / AI Agent                       │
└──────────────────────────────┬─────────────────────────────┘
                               │ Input (form / JSON / YAML)
                               ▼
┌────────────────────────────────────────────────────────────┐
│                       Input Validator                       │  ← FR-001, FR-007
│  - 6개 필수 항목 검증                                       │
│  - 오류 메시지 정규화                                       │
└──────────────────────────────┬─────────────────────────────┘
                               │ Validated spec
                               ▼
┌────────────────────────────────────────────────────────────┐
│                       Schema Parser                         │  ← FR-002
│  - 컬럼 타입/제약/분포 파싱                                 │
└──────────────────────────────┬─────────────────────────────┘
                               │ Internal Schema
                               ▼
┌────────────────────────────────────────────────────────────┐
│   ┌──────────────────┐         ┌─────────────────────┐     │
│   │   Rule Engine    │  +      │   Context Engine    │     │  ← FR-003
│   │  (분포·범위 RNG) │         │  (LLM 호출 + 캐시)  │     │
│   └──────────────────┘         └─────────────────────┘     │
└──────────────────────────────┬─────────────────────────────┘
                               │ Row generator (yield)
                               ▼
┌────────────────────────────────────────────────────────────┐
│                  Streaming Generator                        │  ← FR-004, NFR-003
│  - Chunked row production                                   │
│  - Resume-able state checkpoint                             │
└──────────────────────────────┬─────────────────────────────┘
                               │ Rows (chunked)
                               ▼
┌────────────────────────────────────────────────────────────┐
│                    Output Formatter                         │  ← FR-005
│  - CSV writer (streaming)                                   │
│  - Markdown table writer                                    │
└──────────────────────────────┬─────────────────────────────┘
                               │ File(s) + metadata
                               ▼
┌────────────────────────────────────────────────────────────┐
│            Metadata Recorder + Logger + Audit              │  ← FR-006, NFR-008, SEC-004
└────────────────────────────────────────────────────────────┘
```

### 2.2 Component Responsibilities

| Component | Responsibility | 관련 요구사항 |
|---|---|---|
| Input Validator | 양식 검증, 누락/오류 메시지 정규화 | FR-001, FR-007, UX-003 |
| Schema Parser | 컬럼 정의 → 내부 스키마(Dataclass/Pydantic) | FR-002 |
| Rule Engine | 분포·범위 기반 결정론적 값 생성 | FR-003 (룰 부분), FR-008 |
| Context Engine | 자연어 컨텍스트 → LLM 프롬프트 → 값 생성 (캐시 포함) | FR-003, FR-012 |
| Streaming Generator | 청크 단위 행 산출 + 체크포인트 | FR-004, FR-011, NFR-003, NFR-004 |
| Output Formatter | CSV / Markdown 직렬화 | FR-005, NFR-007 |
| Metadata Recorder | 시드·입력·소요시간·행 수 기록 | FR-006, UX-005 |
| Logger | 구조화 JSON 로그 | NFR-008, FR-013 |
| Seed Manager | 시드 관리(자동 생성·전달·기록) | FR-008 |
| Preview Service | 20행 미리보기 우선 흐름 | FR-009, UX-002 |
| Auth / Audit | 인증 + 감사 로그 | SEC-001, SEC-004 |

---

## 3. Recommended Tech Stack (Reference)

다음은 권장안이며, 최종 선택은 운영 환경 정책에 따른다.

| Layer | 권장 도구 | 이유 |
|---|---|---|
| Language | Python 3.11+ | 데이터 라이브러리 생태계, 분석 도구 호환성 |
| Schema | Pydantic v2 | 타입·검증·오류 메시지 표준화 |
| RNG | `numpy.random.Generator` (PCG64) | 결정론적, 시드 관리 명확 |
| Streaming | Python generator + `csv.writer` | 메모리 효율, 표준 라이브러리 |
| CSV Output | `csv` stdlib, `pyarrow` (선택) | RFC 4180 호환 |
| Markdown Output | 자체 writer (GFM 호환) | 외부 의존성 최소화 |
| LLM Backend | Anthropic Claude API (gateway 경유 또는 직접) | 컨텍스트 해석 |
| Cache | `diskcache` 또는 Redis | 컨텍스트별 값 재사용으로 비용 절감 |
| Logging | `structlog` (JSON) | NFR-008 |
| CLI / Entry | Typer / argparse | 입력 양식 인터페이스 |
| Testing | pytest + hypothesis | 회귀 + 속성 기반 테스트 |
| CI | GitHub Actions / 사내 CI | 회귀 + 호환성 테스트 |

> **참고:** 본 권장안은 가정(A-002, A-003)에 기반한다. 최종 결정은 Q-001(LLM 백엔드 통합), Q-003(인증 방식) 확정 후 변경될 수 있다.

---

## 4. Streaming Generation Pattern (FR-004, NFR-003)

VDG는 **메모리 한계와 무관하게** 무제한 행을 생성해야 한다. 핵심은 "데이터를 메모리에 적재하지 않고 즉시 디스크로 흘려보낸다"이다.

### 4.1 Pseudocode

**구현 방식 (FR-011 확정 — 2026-07-08)**: 단일 파일 + 청크 단위 append. 초기 설계의 `_part_NNN.csv` 다중 파일 분할은 채택하지 않음. 단일 파일이 Pandas/Polars 직접 읽기에 유리하고 O(chunk_size) RAM 효율과 체크포인트 재개는 동일하게 달성됨.

```python
def generate_rows(spec, seed):
    rng = numpy.random.default_rng(seed)
    for row_index in range(spec.row_count):
        row = {}
        for column in spec.columns:
            row[column.name] = generate_value(column, rng, context=spec.context)
        yield row

def write_csv_streaming(spec, seed, output_path, chunk_size=1_000_000):
    rows = generate_rows(spec, seed)
    part = 0
    while True:
        chunk = list(itertools.islice(rows, chunk_size))
        if not chunk:
            break
        # 단일 파일에 append (FR-011 채택 방식 — 다중 파일 분할 아님)
        mode = "w" if part == 0 else "a"
        with open(output_path, mode, newline="") as f:
            writer = csv.DictWriter(f, fieldnames=[c.name for c in spec.columns])
            if part == 0:
                writer.writeheader()
            writer.writerows(chunk)
        record_checkpoint(part, len(chunk))   # for resume (NFR-004)
        part += 1
```

### 4.2 Key Properties

- **Memory:** 한 청크 분량(=chunk_size)만 메모리에 적재 → 1GB 이하 RAM 유지 가능 (KPI-006).
- **Resume-able:** 마지막 청크 인덱스를 메타데이터에 기록 → 강제 종료 후 재시작 가능 (NFR-004).
- **Deterministic:** 시드 + 행 인덱스가 결합된 RNG 상태 → 동일 입력 + 동일 시드는 동일 출력 (FR-008, KPI-005).

### 4.3 Caveat — Markdown Streaming

Markdown 표는 청크 분할 시 표 헤더가 분리되지 않도록 주의한다. 권장: Markdown 출력 시 단일 파일 + 행 단위 append, 청크 분할이 필요한 규모는 CSV로 우회한다.

---

## 5. Determinism & Seed Strategy (FR-008)

- 시드 미지정 시 OS 엔트로피 기반 자동 생성 + 메타데이터 기록 (FR-006).
- 자동 시드 정책: `int.from_bytes(os.urandom(8), "big")` (64-bit unsigned).
- 미리보기와 본 생성의 시드 동기화 정책: **Q-004 Resolved — 옵션 A 채택 (2026-07-08)**.
  - 동일 시드 → 미리보기 행이 본 생성의 첫 N행과 바이트 단위 일치.
  - 회귀 테스트: `tests/unit/test_generator.py::TestPreviewSeedSync` (2종, 모두 통과).
  - 조건: `counts` 모드 컬럼 없음. `counts`는 `row_count`에 의존해 배열 사전 셔플 → preview와 generate의 RNG 시퀀스가 달라짐. `counts` 컬럼 포함 스펙은 미리보기 제공 불가로 UI에 안내 필요.

---

## 6. Context Engine Design (FR-003)

### 6.1 Generation Modes

| Mode | When to use | Notes |
|---|---|---|
| Rule-based | 컬럼 타입이 명확하고 분포만 명세된 경우 | 비용 0, 빠름 |
| LLM-assisted | 자연어 컨텍스트가 강한 경우(예: "일본 매체 기사 제목") | 비용·지연 발생, 캐시 필수 |
| Hybrid (권장) | 구조는 룰, 텍스트 컬럼만 LLM | R-001 완화 |

### 6.2 Cost Mitigation (R-001)

- 같은 컨텍스트 + 같은 컬럼 정의의 LLM 응답을 캐시한다.
- LLM 호출은 청크 단위로 batch 처리 (예: 1회 호출로 100~500 값 생성).
- 룰 기반 폴백을 항상 준비 — LLM 한도 초과/타임아웃 시 자동 전환.

### 6.3 PII Filter (SEC-002, NFR-005)

- LLM에 입력하기 전에 컨텍스트 텍스트에서 PII 패턴(이메일, 전화, 주민번호 패턴)을 검출하고 마스킹 또는 거부한다.
- LLM 응답에서도 같은 PII 필터를 거친다.

---

## 7. Output Specification

### 7.1 CSV (RFC 4180)

- 인코딩: UTF-8 (BOM 없음).
- 줄바꿈: `\n` (LF). Windows 호환을 위한 `\r\n` 옵션을 메타데이터로 노출.
- 따옴표 처리: 쉼표·줄바꿈·따옴표 포함 시 `"..."` 인용 + `""` 이스케이프.
- 헤더 행 필수.
- 메타데이터는 별도 파일(`{name}.meta.json`)로 분리 — CSV 파서 호환성을 위해 CSV 본문에는 주석을 넣지 않는다.

### 7.2 Markdown Table (GFM)

```markdown
<!-- VDG Synthetic Data | seed=1234567890 | rows=20 | generated_at=2026-05-27T09:00:00Z -->

| order_id | customer_id | product_id | order_amount | order_date | region |
|---|---|---|---|---|---|
| ... | ... | ... | ... | ... | ... |
```

- 메타데이터는 HTML 주석으로 문서 상단에 부착 → GFM 파서가 무시, 사람이 읽기 가능.
- "Synthetic Data" 라벨이 메타데이터에 명시되어야 한다 (SEC-003).

### 7.3 Metadata File Schema (예시)

```json
{
  "vdg_version": "0.1.0",
  "generated_at": "2026-05-27T09:00:00Z",
  "seed": 1234567890,
  "row_count": 100000,
  "column_count": 6,
  "output_format": "csv",
  "synthetic": true,
  "chunks": [
    { "part": 0, "rows": 100000, "path": "sales_part_000.csv", "sha256": "..." }
  ],
  "input_spec": { "...": "..." },
  "duration_seconds": 42.7
}
```

---

## 8. Validation & Error Handling (FR-007, UX-003)

### 8.1 Validation Layers

1. **Schema-level** (Pydantic): 타입·필수·범위.
2. **Semantic-level**: 분포 합 = 100%, row_count ≥ 1, 외래키 정합성.
3. **Compatibility-level**: 미지원 타입, 충돌하는 제약.

### 8.2 Error Message Standard

```text
[VDG-E001] Column 'region' has invalid distribution: total=110% (must be 100%).
[VDG-E002] Field 'row_count' is missing. Required.
[VDG-E003] Unsupported column type 'jsonb'. Supported: integer|float|string|datetime|date|boolean|categorical.
```

- 에러 코드 prefix `VDG-E###` → 사용자 검색·자동화 친화적.
- 한 줄 한 가지 원인. 다중 오류 시 줄바꿈으로 나열.

---

## 9. Observability (NFR-008, FR-013)

### 9.1 Structured Log Schema (예시)

```json
{
  "ts": "2026-05-27T09:00:42Z",
  "level": "INFO",
  "event": "chunk_completed",
  "run_id": "rid-abc123",
  "part": 3,
  "rows": 1000000,
  "elapsed_seconds": 8.2,
  "memory_mb": 480
}
```

### 9.2 Key Events to Emit

- `run_started`, `validation_passed`, `preview_generated`,
- `chunk_started`, `chunk_completed`, `chunk_failed`,
- `run_completed`, `run_failed`, `resume_started`.

### 9.3 Metrics (Optional)

- `vdg_rows_generated_total{format,run_id}`
- `vdg_chunk_duration_seconds{format}` (histogram)
- `vdg_memory_peak_mb_per_run`

---

## 10. Security & Compliance Notes

| Concern | Action |
|---|---|
| 실 PII 유입 (R-005) | 입력·출력 양단의 PII 필터 (NFR-005, SEC-002) |
| 산출물 라벨링 (SEC-003) | 모든 출력 메타데이터에 `synthetic: true` |
| 감사 로그 (SEC-004) | 호출자·시점·시드·행 수 기록 |
| 인증 (SEC-001) | Q-003 확정 후 SSO/JWT 결정 |
| LLM 키 (SEC-005) | Secrets Manager / 환경 변수, 코드 저장 금지 |

---

## 11. Testing Strategy

### 11.1 Test Levels

| Level | 대상 | 도구 |
|---|---|---|
| Unit | Schema parser, Rule engine, RNG, Formatter | pytest |
| Property-based | 시드 재현성, 분포 일치 | hypothesis |
| Integration | End-to-end (입력 → CSV/Markdown) | pytest + fixtures |
| Compatibility | CSV ↔ Pandas/Polars, Markdown ↔ GFM 파서 | CI 작업 |
| Load | 100만 / 1,000만 행 RAM 측정 | 별도 nightly job |

### 11.2 Regression Tests (Must-have)

- KPI-005: 시드 고정 → 출력 SHA256 일치.
- KPI-001: 입력 스키마 ↔ 출력 컬럼/타입 100% 일치.
- NFR-007: CSV → Pandas DataFrame 라운드트립 무손실.
- NFR-004: 강제 종료 후 재시작 시 누락·중복 0.

---

## 12. Performance & Scalability Notes

### 12.1 Target Numbers (PRD §15, §9)

| Metric | Target |
|---|---|
| 10만 행 평균 생성 시간 | ≤ 60초 |
| 1,000만 행 작업 성공률 | ≥ 99% |
| 1,000만 행 최대 RAM | ≤ 1GB |

### 12.2 Tuning Levers

- 청크 크기: 작을수록 RAM ↓, 큰 RAM 환경에서는 키워 I/O 횟수 ↓.
- **LLM 호출 batch size: 권장 기본값 200** (근거: `scripts/llm_batch_bench.py` mock 기반 시뮬레이션, 2026-07-09)

  | 배치크기 | LLM호출(히트율 0%) | 총지연(s) | 처리량(행/s) | 한계 개선율 |
  |---:|---:|---:|---:|---:|
  | 50 | 200 | 210.0 | 47.6 | (기준) |
  | 100 | 100 | 130.0 | 76.9 | 38.1% |
  | **200** | **50** | **90.0** | **111.1** | **30.8%** |
  | 300 | 34 | 77.2 | 129.5 | 14.2% ← 체감점 |
  | 500 | 20 | 66.0 | 151.5 | 14.5% |

  Mock 모델 파라미터: 고정 오버헤드 800ms/call, 값당 5ms  
  배치크기 200은 최소 배치(50) 대비 57% 지연 감소 / 300 이후 한계 개선율 < 20% 수렴  
  캐시 히트율 50% 시 batch=200 기준 총지연 45s (0% 히트 90s 대비 50% 추가 감소)

  > **⚠ 실제 API 연동 후 재검증 필요**: 실제 Claude API의 고정 오버헤드와 토큰별 지연은
  > mock과 다를 수 있다 (컨텍스트 윈도우 제한, 출력 가변성, 네트워크 지터).
  > Phase 3 API 연동 시 100~300 범위에서 재측정할 것. 재측정 결과 기준 배치크기를 조정하고
  > 이 표를 업데이트할 것.

- 멀티프로세싱: 컬럼 간 독립이 보장되는 경우 컬럼 단위 병렬 (검토 필요).

### 12.3 Anti-pattern (피해야 할 패턴)

- Pandas DataFrame을 메모리에 전체 빌드 후 저장 → NFR-003 위배.
- LLM을 행 단위로 호출 → 비용·지연 폭증 → R-001 위배.

---

## 13. Roadmap (PRD §18 정합)

| Phase | Description | 핵심 산출물 |
|---|---|---|
| Phase 1 (T+0) | 요구사항 정의 | PRD 5종 |
| Phase 2 (T+4w) | MVP 프로토타입 | FR-001~009 + 룰 기반 생성 + CSV/Markdown |
| Phase 3 (T+8w) | 컨텍스트 인지 강화 | LLM 연계, 다국어, 미리보기 안정화 |
| Phase 4 (T+12w) | 대용량/스트리밍 강화 | 청크 분할, 재시작, 모니터링 |
| Phase 5 (T+14w) | 내부 파일럿 | 분석/AI/개발 팀 시범 운영 |

---

## 14. Dependencies & Open Items (PRD §17, §19 정합)

| Item | Source | Action |
|---|---|---|
| LLM 백엔드 결정 | Q-001 | **Open** — 플랫폼 팀 합의 대기. 잠정: Anthropic API 직접 호출. `engine/context_engine.py` 어댑터 패턴으로 구현 → 추후 사내 게이트웨이로 교체 가능 |
| 산출물 보관 정책 | Q-002 | **Open** — 보안·컴플라이언스 결정 대기. 잠정: VDG 도구는 파일 삭제 책임 없음. 운영 인프라 보존 정책에 위임 |
| 인증 방식 | Q-003 | **Open** — 보안팀 결정 대기. 잠정: 내부망 제한 노출 + 리버스프록시 인증. `app.py`에 인증 미들웨어 훅 위치 표시됨 (Phase 5 전 확정 필요) |
| 미리보기 ↔ 본 생성 시드 정책 | Q-004 | **Resolved** — 옵션 A 채택. 동일 시드 → preview 행 == generate 첫 N행. 회귀 테스트 통과 (2026-07-08) |
| 컨텍스트 입력 최대 길이 | Q-005 | **Resolved** — 5000자 확정. `schemas/input_spec.py` `max_length=5000` (2026-07-08) |
| LLM 사용 가능 가정 | A-002 | PoC로 비용·정확도 검증 |
| 사내 스토리지 사용 가정 | A-003 | 운영팀 확인 |

---

## 15. Risks to Watch in Implementation

| ID | Risk | 구현 단계에서 점검할 것 |
|---|---|---|
| R-001 | LLM 비용 과다 | 청크당 LLM 호출 수 모니터링, 캐시 적중률 측정 |
| R-002 | 디스크 한계 | 생성 시작 전 예상 용량 계산 + 경고 |
| R-003 | 컨텍스트 해석 모호 | 미리보기 단계 강제, 사용자 명시적 승인 |
| R-004 | 시드 재현 실패 | RNG 라이브러리 버전 고정 + CI 회귀 |
| R-005 | 실 PII 유입 | 입력/출력 양단 필터 + 라벨링 |
| R-006 | 출력 포맷 호환성 | CI에 Pandas/Polars/GFM 파서 회귀 등록 |

---

## 16. Out of Scope (PRD §4.2 재확인)

다음은 본 구현 노트의 범위가 아니다.

- DB Insert / Write 도구
- ETL 파이프라인 통합
- 운영 데이터 추출·익명화
- BI 대시보드 / 시각화
- 데이터 거버넌스 / 품질 모니터링

신규 요구가 들어올 경우, 별도 제품(또는 Phase 6 이상)으로 분리하여 평가한다.

---

## 17. References

- `vdg-agent-prd.md` — 본 구현 노트의 기준 PRD
- `vdg-agent-user-scenarios.md` — 사용자 시나리오
- `vdg-agent-requirements-checklist.md` — 요구사항 추적 체크리스트
- `vdg-agent-validation-checklist.md` — PRD 품질 검증 체크리스트
- `agents/prd-builder-agent.md` — 본 산출물 작성 기준 에이전트 정의서
