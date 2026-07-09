# Requirements Checklist: Virtual Data Generator Agent (VDG Agent)

본 문서는 **VDG Agent**의 요구사항을 구현·검증 단위로 변환한 체크리스트이다.  
`vdg-agent-prd.md`의 모든 요구사항 ID를 1:1로 추적할 수 있다.

> **최종 감사일**: 2026-07-09 (세션 순서 9)  
> **감사 범위**: `app.py` (Work1 VDG-E 번역·Work2 locale 드롭다운·Work3 API 키 배너·Work4 counts 경고), `tests/unit/test_error_messages.py` (16종), `tests/unit/test_ui_locale_integration.py` (12종), `tests/unit/test_ui_work3_work4.py` (9종+1 skipped)  
> **테스트 현황**: 515 passed, 12 skipped (세션 9 최종; skipped = ANTHROPIC_API_KEY 없어서 skip된 실제 API 통합 테스트 11종 + InputSpec 빈 컬럼 거부 1종; WinError 5 flaky test 2종 별도 트래킹 중)

---

## 세션 실행 순서 표

> **⚠ 다음 세션은 반드시 이 표에 번호를 추가하고 시작할 것.**  
> 완료 보고 시 "세션 순서 N"을 명시하고, 이 표의 해당 행을 채울 것.

| 실제 순서 | 작업 내용 | 완료일 | 비고 |
|:---------:|---|---|---|
| 1 | 문서 정합성 감사 (요구사항·구현 간 불일치 식별) | 2026-07-07 | 초기 감사; 다수 불일치 발견 |
| 2 | Open Questions 확정 (Q-004, Q-005 Resolution) | 2026-07-07 | FR-010 references, DR-005 max_length 결정 |
| 3 | YAML 스펙 확장 — `generation_mode` / `llm_hint` | 2026-07-08 | VDG-E208, VDG-E209, llm_hint PII 스캔; 42 tests |
| 4 | LLM 캐싱 계층 — `engine/cache.py` | 2026-07-08 | R-001 완화; PII 파이프라인 고정; 39 tests |
| 5 | 배치 크기 벤치마크 — `scripts/llm_batch_bench.py` | 2026-07-09 | mock 기반; §12.2 권장값 도출 |
| 6 | Context Engine + 다국어 (FR-003, FR-012) — `engine/context_engine.py` | 2026-07-09 | mock LLM; LLMClientProtocol Q-001 SWAP POINT; 42 tests |
| 7 | 실제 API 연동 준비 — `AnthropicLLMClient` + unicode 게이트 활성화 | 2026-07-09 | Q-001 RESOLVED; 통합 테스트 11종(키 없으면 skip); `--real-api` 벤치 추가; 439 passed+11 skipped |
| 8 | 방향 재정의 — API 부재 안전 처리(Work A) + Faker 로케일 기반 FR-012(Work B) | 2026-07-09 | LLM을 선택적 확장으로 재정의; ContextEngine API 키 부재 조기 종료; ColumnSpec locale 필드; 다국어 Faker; 36 tests 추가 (473 passed+11 skipped) |
| 9 | NFR-001 Web UI 사용성 진단 + 필수·권장 5건 개선 | 2026-07-09 | 진단(Phase A): 필수 3건·권장 2건 확인. 개선(Phase B): Work1 VDG-E 한국어 번역(16 tests), Work2 locale 드롭다운(12 tests), Work3 API 키 배너+`_llm_fallback_columns`(9 tests), Work4 counts 즉시 경고. **506 passed, 11 skipped** |

---

상태 표기:

- [x] 완료 — 코드에서 실측 확인됨
- [~] 부분 구현 — 일부만 구현되었거나 설계 의도가 아직 스텁 상태
- [ ] 미시작 / 스텁 — 관련 모듈이 없거나 `NotImplementedError` 상태
- [-] 보류 / 해당 Phase 미시작

---

## 1. Functional Requirements

### 1.1 FR-001 사용자 입력 인터페이스

| 항목 | 상태 | 근거 파일 |
|---|---|---|
| 6개 필수 항목(purpose, usage, column_count, column_definitions, data_context, row_count) 수용 | [x] | `schemas/input_spec.py` — Pydantic `Field(..., min_length=1)` |
| 선택 항목(seed, output_format, chunk_size) 처리 | [x] | `schemas/input_spec.py` Optional fields |
| YAML / JSON 입력 지원 | [x] | `cli.py` `_load_spec()` — `.yaml/.yml/.json` 분기 |
| Web UI 폼 기반 입력 | [x] | `app.py` Streamlit UI (비기술 사용자 대상) |
| 단위 테스트: 6개 필드 완전 입력 시 통과 | [x] | `tests/unit/` (303 tests passed) |
| 단위 테스트: 필드 누락 시 오류 반환 | [x] | `validators/input_validator.py` → `VDG-E002` |

> **비고**: CLI + Streamlit Web UI 두 채널 모두 제공. FR-001 완전 충족.

---

### 1.2 FR-002 컬럼 스키마 파서

| 항목 | 상태 | 근거 파일 |
|---|---|---|
| 컬럼명·타입·제약·분포·예시 파싱 | [x] | `schemas/column_spec.py` |
| PRD 명세 7개 타입(integer, float, string, datetime, date, boolean, categorical) | [x] | `schemas/column_spec.py` `ColumnDataType` enum |
| **추가 구현** 타입(faker, month_key, conditional_numeric) | [x] | `schemas/column_spec.py` + `streaming/generator.py`. 단위 테스트 6종 통과 (`tests/unit/test_generator.py::TestGeneratorExtendedTypes`, 2026-07-08) |
| 미지원 타입 입력 시 명확한 오류 반환 | [x] | `validators/input_validator.py` → `VDG-E003` |
| 단위 테스트 | [x] | `tests/unit/` |

> **비고**: PRD는 7개 타입을 명세했으나 실제 구현은 10개(+3)로 확장. PRD FR-002 Description 2026-07-08 갱신 완료. 단위 테스트 6종(`TestGeneratorExtendedTypes`) 모두 통과.

---

### 1.3 FR-003 컨텍스트 인지 데이터 생성

| 항목 | 상태 | 근거 파일 |
|---|---|---|
| **룰 기반** 값 생성 (분포·범위 RNG) | [x] | `streaming/generator.py` `_generate_value()` |
| **Faker 기반 다국어** 현실적 값 (이름·주소·전화 등) | [x] | `streaming/generator.py` `_get_faker_instance(locale)` — multi-locale 지원 (ko_KR/en_US/ja_JP 등 10종). 세션 8(2026-07-09) locale 파라미터화 완료. |
| **실제 기업명** 데이터 (공공 CSV 4종 기반) | [x] | `export/real_company_provider.py` `RealKoreanCompanyProvider` |
| **LLM 기반** 자연어 컨텍스트 반영 값 생성 | [~] | `engine/context_engine.py` — API 접근 가능 시 활성화되는 선택적 확장. 기본 프로덕션 경로: Rule + Faker(locale). ANTHROPIC_API_KEY 없으면 자동으로 rule 기반 대체. |
| 컨텍스트 키워드 결과 반영 확인 | [~] | Faker/룰 기반에서는 부분 반영. mock LLM은 stub 값 반환; 실제 API 연동 후 자연어 컨텍스트 반영 가능. |
| 도메인 전문가 리뷰 ≥ 80% | [ ] | 미측정 |
| **`generation_mode` 필드** (`"rule"` \| `"llm"` \| `"hybrid"`) | [x] | `schemas/column_spec.py` — 기본값 `"rule"` (하위 호환). Phase 3 LLM 경로 예약 필드. 2026-07-08 추가. |
| **`llm_hint` 필드** (1~500자 자연어 힌트) | [x] | `schemas/column_spec.py` — `generation_mode != "rule"` 일 때만 유효. PII 검사 대상(SEC-002). 2026-07-08 추가. |
| **VDG-E208**: `generation_mode llm/hybrid` + 비텍스트 dtype 거부 | [x] | `validators/semantic_validator.py` `_check_generation_mode()` — integer/float/boolean/date/datetime에 llm/hybrid 지정 시 거부. 2026-07-08 추가. |
| **VDG-E209**: `generation_mode llm/hybrid` + `references` 동시 지정 거부 | [x] | `validators/semantic_validator.py` `_check_generation_mode()` — FK 제약은 룰 기반 전용; LLM 경로 FK는 Phase 3에서 구현. 2026-07-08 추가. |
| **`llm_hint` PII 스캔** | [x] | `validators/pii_filter.py` `_scan_column()` — `llm_hint` 필드를 `purpose`/`usage`/`data_context`와 동급 PII 검사 대상으로 처리. 2026-07-08 추가. |
| **PIIFilter 출력측 재사용 가능 구조 확인** | [x] | `PIIFilter.scan_output()` 이미 구현됨 (LLM 응답 값 검사에 바로 재사용 가능). 추가 리팩터링 불필요. |
| 단위 테스트 — `generation_mode`/`llm_hint` | [x] | `tests/unit/test_generation_mode.py` 42종 통과 (2026-07-08, 세션 5). |
| **LLM 응답 캐시 모듈** (`R-001` 비용 완화) | [x] | `engine/cache.py` — `LLMValueCache`, `make_cache_key()`, `stub_generate_value()`, `CacheStats`. diskcache 백엔드(SQLite). 2026-07-08 세션 6 추가. |
| **캐시 키 설계** (FR-008 결정론) | [x] | `SHA-256(column_name, dtype, llm_hint, data_context, seed)` — seed 포함으로 동일 seed → 동일 캐시 키 → 동일 값 보장. |
| **캐시 PII 파이프라인 순서 고정** | [x] | `get_or_generate()`: cache lookup → miss → generate_fn() → `scan_output()` → cache.set(). PII 통과 전 캐시 저장 절대 불가 — 단위 테스트로 순서 고정. |
| **캐시 저장 위치** | [x] | `.vdg_cache/` (CWD 기준) 또는 `VDG_CACHE_DIR` 환경변수. `.gitignore` 추가됨. |
| **counts-mode + llm/hybrid 캐시 키 검토** | [x] | LLM 생성은 numpy RNG를 우회하므로 counts-mode RNG 비동기(Q-004) 영향 없음. `row_count`는 캐시 키에 미포함(의도적). Phase 3에서 배치 크기 `n`이 프롬프트에 포함되면 키에 추가 필요. |
| **캐시 감사 이벤트** (`cache.hit`, `cache.miss`) | [x] | `observability/audit.py` `record_cache_hit()` / `record_cache_miss()`. key_prefix(12자) 포함 JSONL. |
| **CacheStats 계측** | [x] | 인스턴스 단위 hit/miss/pii_blocked 카운터 + hit_rate 계산. |
| 단위 테스트 — LLM 캐시 모듈 | [x] | `tests/unit/test_llm_cache.py` 39종 통과 (2026-07-08, 세션 4). 파이프라인 순서, PII MASK/REJECT 불변식, 감사 이벤트, FR-008 호환성 포함. |
| **Context Engine 라우팅** | [x] | `engine/context_engine.py` — `generation_mode: rule` → Rule Engine 위임; `llm/hybrid` → cache lookup → MockLLMClient 배치 호출 → PII 게이트 → cache store. 2026-07-09 세션 6 추가. |
| **MockLLMClient** (Q-001) | [x] | `engine/llm_client.py` — 결정론적 stub. API 키 없이 모든 테스트 통과. |
| **AnthropicLLMClient** (Q-001 RESOLVED) | [x] | `engine/llm_client.py` — 실제 Anthropic API 클라이언트. 타임아웃(call-level), 재시도(RateLimitError/APIConnectionError 1회), 줄 수 검증(≠n → LLMError E501 → 폴백 트리거), `last_usage` 속성(토큰 계측). 언어별 max_tokens 계수(ko/ja=80, en=40). 세션 7(2026-07-09) 추가. **세션 8**: `_api_key_required = True` 클래스 속성 추가 — ContextEngine이 API 키 부재 여부를 init 시점에 한 번만 판단하는 식별자. |
| **API 키 부재 안전 처리** (Work A) | [x] | `engine/context_engine.py` `__init__` — 실제 API 클라이언트 + ANTHROPIC_API_KEY 없음 → warning 1회 + `_llm_disabled = True`. `pre_generate_column`에서 모든 LLM 호출 시도 생략, rule 기반 값 직접 반환. 세션 8(2026-07-09) 추가. |
| **API 키 부재 단위 테스트** | [x] | `tests/unit/test_api_key_absent.py` 14종 — disabled 플래그, 경고 1회, API 호출 시도 없음, rule 기반 결정론 검증. 세션 8(2026-07-09) 추가. |
| **LLM 폴백** (R-001 완화) | [x] | LLM 호출 실패 시 `_rule_fallback()` 자동 전환 + `llm.fallback` 감사 이벤트 발행. |
| **`llm.call` 감사 이벤트** | [x] | `observability/audit.py` `record_llm_call()` — 컬럼명, 배치 크기, input/output tokens, model, cache_hits_preceding 포함. 실제 API 클라이언트에만 발행(`last_usage` 존재 여부로 구분). 세션 7(2026-07-09) 추가. |
| **Streaming Generator 연동** | [x] | `generate_rows(spec, seed, *, context_engine=None)` — LLM 컬럼을 배치 크기 200 기준 사전생성 후 행 루프 전달. 행 단위 LLM 호출 없음 (R-001 준수). |
| **배치 크기 캐시 키 미포함 결정** | [x] | 배치 크기 `n`은 프롬프트 내 카운트 지시문으로만 사용됨 — 개별 값은 배치 크기와 의미적 독립. 키 = `(column_name, dtype, llm_hint, data_context, row_seed)`. |
| 단위 테스트 — Context Engine | [x] | `tests/unit/test_context_engine.py` 42종 통과 (2026-07-09, 세션 6). 라우팅, 배치 분할, 캐시 통합, 폴백, FR-008, FR-012, VDG-E209 일관성, 스트리밍 통합 포함. |
| 통합 테스트 — 실제 API | [~] | `tests/integration/test_llm_api.py` 11종 — ANTHROPIC_API_KEY 있으면 실행, 없으면 skip. FR-008(캐시로 결정론), VDG-E209(스펙 단계 차단), SEC-002(PII 게이트), FR-012(다국어 unicode 게이트). 세션 7(2026-07-09) 추가. **키 세팅 후 실행 필요.** |

> **비고**: FR-003 LLM 기능은 **API 접근 가능 환경에서 선택적으로 활성화되는 확장 기능**이며, **기본 프로덕션 경로는 Rule + Faker(로케일 기반)**임.  
> ANTHROPIC_API_KEY 미설정 시 ContextEngine은 init 시 warning 1회 후 모든 llm/hybrid 컬럼을 rule 기반으로 자동 대체한다.  
> 세션 5(2026-07-08): Phase 3 착수 전 스펙/검증 계층 확장 완료. `generation_mode`, `llm_hint` 필드 및 관련 검증 규칙(VDG-E208, VDG-E209) 추가.  
> 세션 4(2026-07-08): R-001 비용 완화를 위한 LLM 응답 캐시 모듈(`engine/cache.py`) 추가. PII 파이프라인 순서 단위 테스트로 고정.  
> 세션 6(2026-07-09): Context Engine 라우팅 + MockLLMClient + 언어 필터 구현.  
> 세션 7(2026-07-09): `AnthropicLLMClient` 구현 완료 (Q-001 RESOLVED). 통합 테스트 11종 추가(키 없으면 skip). unicode 게이트 소프트 모드 활성화. `llm.call` 감사 이벤트 추가.  
> 세션 8(2026-07-09): API 키 부재 안전 처리 추가. LLM을 선택적 확장으로 공식 재정의. 14종 단위 테스트 추가.  
> 세션 9(2026-07-09): NFR-001 Web UI 사용성 필수 3건·권장 2건 개선. Work 1 — VDG-E### 32종 한국어 매핑(`_VDG_ERROR_MESSAGES`) + `_render_validation_error()` + 16종 단위 테스트. Work 2 — `_render_faker_form()` locale 드롭다운(10종) + 도움말 동적화 + serialize/restore + 12종 통합 테스트. Work 3 — `main()` API 키 부재 `st.info()` 배너 + 생성 후 llm/hybrid 컬럼 대체 경고. Work 4 — `_render_categorical_form()` "정확한 건수" 즉시 `st.warning()`. **506 passed, 11 skipped**.

---

### 1.4 FR-004 스트리밍 기반 대용량 생성

| 항목 | 상태 | 근거 파일 |
|---|---|---|
| generator 패턴으로 행을 순차 산출 | [x] | `streaming/generator.py` `generate_rows()` (Python iterator) |
| 메모리 O(chunk_size) 유지, 전체 데이터셋 미적재 | [x] | `streaming/chunker.py` `chunk_rows()` |
| 1,000만 행 생성 시 RAM ≤ 1GB | [x] | README 실측: **peak 101 MiB** (KPI-006 충족, 예산의 ~10%) |
| 처리 속도: 10만 행 ≤ 60초 | [x] | README 실측: ~4초 (25,195 rows/s) |

> **비고**: NFR-002, NFR-003, KPI-006 모두 이 구현으로 충족.

---

### 1.5 FR-005 다중 출력 포맷 지원

| 항목 | 상태 | 근거 파일 |
|---|---|---|
| CSV 출력 (RFC 4180) — UTF-8, LF, 헤더 필수 | [x] | `formatters/csv_formatter.py` |
| Markdown 표 출력 (GFM) — HTML 주석 메타데이터 포함 | [x] | `formatters/markdown_formatter.py` |
| Pandas / Polars 무손실 파싱 호환 | [x] | `tests/` (NFR-007 회귀 테스트, 303 passed) |
| Synthetic 라벨 부착 (`synthetic: true`) | [x] | `metadata/recorder.py`, Markdown HTML 주석 |

---

### 1.6 FR-006 메타데이터 헤더 출력

| 항목 | 상태 | 근거 파일 |
|---|---|---|
| 생성 일시·입력 파라미터·시드·행 수 포함 | [x] | `metadata/recorder.py` → `<stem>.meta.json` |
| CSV: 별도 JSON 사이드카 (`<stem>.meta.json`) | [x] | `metadata/recorder.py` `write_sidecar()` |
| Markdown: 문서 상단 HTML 주석 | [x] | `formatters/markdown_formatter.py` |
| 청크별 SHA256 기록 | [x] | `metadata/recorder.py` `record_chunk()` |

---

### 1.7 FR-007 입력 검증 및 오류 메시지

| 항목 | 상태 | 근거 파일 |
|---|---|---|
| **Tier-1** Pydantic 스키마 검증 | [x] | `validators/input_validator.py` |
| **Tier-2** 의미 검증 (분포 합산, 카디널리티 등) | [x] | `validators/semantic_validator.py` |
| **Tier-3** PII 검출 (SEC-002) | [x] | `validators/pii_filter.py` → `VDG-E901` |
| VDG-E### 코드 레지스트리 | [x] | `errors.py` (E0xx~E9xx 30+ 코드) |
| 다중 오류 시 전체 목록 출력 (UX-003) | [x] | `errors.py` `ValidationError.format_all()` |
| `vdg validate` 서브커맨드 | [x] | `cli.py` `cmd_validate()` |

---

### 1.8 FR-008 시드 기반 재현 생성

| 항목 | 상태 | 근거 파일 |
|---|---|---|
| 동일 시드 + 입력 → 동일 출력 (해시 일치) | [x] | `engine/seed_manager.py` + PCG64 RNG; README §5.2 SHA256 바이트 동일 실증 |
| 시드 미지정 시 자동 생성 + 메타데이터 기록 | [x] | `engine/seed_manager.py` `resolve()` |
| 결정론적 RNG (numpy PCG64) | [x] | `streaming/generator.py` `SeedManager().rng(seed)` |
| Resume 시 RNG 상태 재구성 | [x] | `cli.py` `islice` 소진 방식으로 정확한 지점 복원 |

---

### 1.9 FR-009 미리보기(샘플) 모드

| 항목 | 상태 | 근거 파일 |
|---|---|---|
| 기본 20행 미리보기 제공 | [x] | `cli.py` `cmd_preview()` — `generate_rows(preview_spec, seed)` 인라인 |
| 본 생성 전 사용자 확인 단계 | [x] | `cli.py` `cmd_generate()` preview gate (--no-preview / --yes 우회 가능) |
| `vdg preview` 서브커맨드 | [x] | `cli.py` `cmd_preview()` |
| **⚠️ 아키텍처 부채** | — | `preview/service.py` = `NotImplementedError("Phase 2 MVP")` 스텁. 실제 구현은 cli.py 인라인. 모듈 미사용. |

---

### 1.10 FR-010 데이터 일관성 보장

| 항목 | 상태 | 근거 파일 |
|---|---|---|
| 분포 합산 = 1.0 (±0.001) 검증 | [x] | `validators/semantic_validator.py` `VDG-E203` |
| categorical counts 합계 = row_count 검증 | [x] | `validators/semantic_validator.py` `VDG-E207` |
| 카테고리 카디널리티 명세 준수 | [x] | 생성기가 명세된 categories/distribution만 사용 |
| 외래키 참조 무결성 (`references:` 필드) | [x] | `streaming/generator.py` `effective_cats` 선언 도메인 기반 제한 구현 (2026-07-08). `tests/integration/test_references_integrity.py` 5종 통과. **한계**: 선언 확률 기준 도메인 제한 — 런타임 실제 생성 빈도 기준 아님. PRD FR-010 설명에 명시됨. |
| 시계열 컬럼 순서·간격 일관성 | [~] | date/datetime 범위 내 균등 생성. 단조 증가는 `monotonic` 필드로 별도 명세 |

---

### 1.11 FR-011 출력 파일 분할

| 항목 | 상태 | 근거 파일 |
|---|---|---|
| 청크 기반 스트리밍 (메모리 제어) | [x] | `streaming/chunker.py`, `cli.py` `chunk_size` 파라미터 |
| 청크별 체크포인트 (resume 지원) | [x] | `streaming/checkpoint.py`, `vdg resume` |
| 단일 파일 + chunk_size 단위 스트리밍 append | [x] | `streaming/chunker.py` + `cli.py`. PRD FR-011 Description 2026-07-08 갱신 완료 ("다중 파일 분할" → "단일 파일 append + 체크포인트 재개"). |

> **비고**: 초기 PRD 명세(`_part_NNN.csv` 다중 파일 분할)는 단일 파일 append 방식으로 2026-07-08 정식 재정의됨. P-004/NFR-003/NFR-004 충족 확인. Pandas/Polars 직접 읽기 가능한 단일 파일이 사용자에게 더 유리.

---

### 1.12 FR-012 다국어 컨텍스트 지원

| 항목 | 상태 | 근거 파일 |
|---|---|---|
| **FR-012-a** 한국어 컨텍스트 (Faker ko_KR) | [x] | `streaming/generator.py` `_get_faker_instance("ko_KR")` |
| **FR-012-a** Faker 로케일 기반 다국어 (ko_KR/en_US/ja_JP 등) | [x] | `streaming/generator.py` `_get_faker_instance(locale)` — `ColumnSpec.locale` 필드로 컬럼별 로케일 지정. 10개 로케일 지원. 혼합 로케일 스펙(예: name=ja_JP + address=ko_KR) 동작 확인. 세션 8(2026-07-09) 재구현 완료. |
| **FR-012-a** locale 필드 (ColumnSpec) | [x] | `schemas/column_spec.py` `locale: str = "ko_KR"` — 기본값 ko_KR; SUPPORTED_LOCALES 10종 검증. 세션 8(2026-07-09) 추가. |
| **FR-012-a** Faker locale → check_unicode_script 통과 확인 | [x] | `tests/unit/test_faker_locale.py` — ko_KR/ja_JP/zh_CN/en_US 4개 locale에 대해 `check_unicode_script` 통과 22종 테스트. 세션 8(2026-07-09) 추가. |
| **FR-012-b** LLM 기반 자유 텍스트 다국어 (선택적 확장) | [-] | `AnthropicLLMClient.set_lang_code()` 구현 완료. ANTHROPIC_API_KEY 있는 환경에서 활성화 가능. 기본 프로덕션 경로 아님. |
| 지정 언어 외 문자 필터링 (LLM 경로 소프트 게이트) | [x] | `engine/language_filter.py` `check_unicode_script()` — `ContextEngine.pre_generate_column()`에서 소프트 게이트. 미스매치 시 `llm.language_mismatch` 감사 이벤트 발행. 값 교체는 Phase 4로 예약. |

---

### 1.13 FR-013 생성 로그 출력

| 항목 | 상태 | 근거 파일 |
|---|---|---|
| JSONL 구조화 로그 — `run.started` | [x] | `observability/audit.py` `record_run_started()` |
| JSONL 구조화 로그 — `chunk.written` | [x] | `observability/audit.py` `record_chunk_written()` |
| JSONL 구조화 로그 — `run.completed` | [x] | `observability/audit.py` `record_run_completed()` |
| JSONL 구조화 로그 — `run.failed` | [x] | `observability/audit.py` `record_run_failed()` |
| JSONL 구조화 로그 — `run.resumed`, `spec.changed`, `pii.blocked` | [x] | `observability/audit.py` |
| JSONL 구조화 로그 — `cache.hit`, `cache.miss` | [x] | `observability/audit.py` `record_cache_hit()` / `record_cache_miss()` — R-001 캐시 계측. 세션 4(2026-07-08) 추가. |
| JSONL 구조화 로그 — `llm.fallback` | [x] | `observability/audit.py` `record_llm_fallback()` — LLM 호출 실패 시 폴백 이벤트. column, error_type 포함. 세션 6(2026-07-09) 추가. |
| 목적지: stdout / stderr / 파일 (`VDG_AUDIT_LOG` 환경변수) | [x] | `observability/audit.py` |
| 구조화 로거 모듈 | [x] | `observability/logger.py` |

> **⚠️ README §7 Status 표 누락**: FR-013은 Phase 2(Medium)으로 PRD에 명세되어 있으나,  
> README §7 Phase 2 설명("FR-001~FR-009")과 Phase 4 설명 어디에도 FR-013이 언급되지 않음.  
> **실제로는 구현 완료** — README §7 갱신 필요 (본 감사에서 수정 완료).

---

### 1.14 FR-014 명세 저장·재호출 (프리셋)

| 항목 | 상태 | 근거 파일 |
|---|---|---|
| Web UI 하드코딩 프리셋 | [~] | `presets.py` — 비즈니스 시나리오 1종 하드코딩 |
| CLI 사용자 정의 명세 저장·호출 | [ ] | 미구현 |

> **비고**: PRD 명세(사용자가 이름으로 저장·재호출)와 현재 구현(하드코딩 프리셋)은 방향이 다름. Future 항목이므로 허용.

---

### 1.15 FR-015 외부 분포/룰셋 import

| 항목 | 상태 | 근거 파일 |
|---|---|---|
| 외부 룰셋 파일 import | [ ] | 미구현 |

---

## 2. Non-Functional Requirements

| ID | 항목 | 상태 | 근거 / 실측값 |
|---|---|---|---|
| NFR-001 | Usability — 비기술 사용자 폼 입력 | [~] | CLI(YAML) + Streamlit Web UI 제공. 70% 성공률 수치는 미측정. **2026-07-09 진단 후 세션 9(2026-07-09) 필수 3건·권장 2건 개선 완료 — 아래 별도 표 참조** |
| NFR-002 | Performance — 10만 행 ≤ 60초 | [x] | 실측 ~4초 (25,195 rows/s). `scripts/load_test_10m.py` |
| NFR-003 | Scalability — 1,000만 행 RAM ≤ 1GB | [x] | 실측 **peak 101 MiB** (NFR-003 1GiB 예산의 ~10%) |
| NFR-004 | Reliability — 중단 후 이어쓰기 | [x] | `streaming/checkpoint.py` + `vdg resume` — SHA256 동일 실증(README §5.2) |
| NFR-005 | Security — PII 미출력 | [x] | `validators/pii_filter.py` → `VDG-E901` 거부. `synthetic: true` 라벨 |
| NFR-006 | Maintainability — 모듈 분리 | [x] | schemas / validators / engine / streaming / formatters / metadata / observability 분리 |
| NFR-007 | Compatibility — Pandas/Polars/GFM 무손실 | [x] | CSV/Markdown formatters + 테스트 303 passed |
| NFR-008 | Observability — 구조화 JSON 로그 | [x] | `observability/audit.py` JSONL + `observability/logger.py` |

### NFR-001 Web UI 진단 상세 (2026-07-09, Phase 5 착수 전)

> 상태는 개선 반영 후 갱신. 아래는 현재 `app.py` 기준 진단 결과.

#### 필수 6개 입력 항목

| 항목 | UI 구현 방식 | 플레이스홀더/예시 | 충족 여부 |
|---|---|---|---|
| `purpose` | `st.text_area` | ✅ "예: 소매 판매 SQL 모델 단위 테스트" | ✅ |
| `usage` | `st.text_area` | ✅ "예: 집계 쿼리를 합성 데이터로 검증" | ✅ |
| `column_count` | 자동 산출 (`len(columns)`) — 수동 입력 없음 | — | ✅ (오류 없음) |
| `column_definitions` | 완전한 GUI 폼 (dtype 드롭다운·타입별 서브폼·동적 행 추가·페이지네이션·스마트 기본값) | ✅ 각 서브폼에 placeholder/예시 | ✅ |
| `data_context` | `st.text_area` | ✅ "예: 2024년 한국 소매 판매 데이터 …" | ✅ |
| `row_count` | `st.number_input` | — | ✅ |

#### 신규 필드 (Session 8 Work A/B)

| 항목 | UI 노출 여부 | 현황 | 우선순위 |
|---|---|---|---|
| `generation_mode` | ❌ 미노출 | `_collect_column()`이 항상 기본값 `"rule"` 사용. 드롭다운 없음 (Phase 5+ 계획) | 권장 |
| `llm_hint` | ❌ 미노출 | 컬럼 폼에 텍스트 입력 없음 (Phase 5+ 계획) | 권장 |
| `locale` (faker 컬럼) | ✅ 노출 | `_render_faker_form()` locale 선택 드롭다운 추가 (10종). 도움말 텍스트 선택값 반영 동적화. serialize/restore 시 `faker_locale` 키로 유지. `tests/unit/test_ui_locale_integration.py` 12종 통과. **세션 9(2026-07-09) 완료** | ~~필수~~ ✅ |

#### 핵심 리스크 항목

| 항목 | 현황 | 우선순위 |
|---|---|---|
| **API 키 없을 때 rule 자동 대체 안내** | ✅ **세션 9(2026-07-09) 해결** — `main()` page header 아래 `st.info()` 상시 배너 추가. 생성 완료 후 `generation_mode: llm/hybrid` 컬럼 목록을 `st.warning()`으로 표시. Bulk Import/워크스페이스 경로도 포함. | ~~필수~~ ✅ |
| **VDG-E### 에러 코드 원시 노출** | ✅ **세션 9(2026-07-09) 해결** — `_VDG_ERROR_MESSAGES` 32종 한국어 매핑 테이블 추가. `_render_validation_error()` 함수로 사용자 친화 문구 표시 + `st.expander("기술 세부정보")` 내 원문 보존. `tests/unit/test_error_messages.py` 16종 통과(커버리지 강제). | ~~필수~~ ✅ |
| **counts 모드 경고 타이밍** | ✅ **세션 9(2026-07-09) 해결** — `_render_categorical_form()`의 "정확한 건수" 분기에서 즉시 `st.warning()` 표시. 기존 생성 후 Step 3 경고도 유지. | ~~권장~~ ✅ |
| **faker 로케일 도움말 텍스트 오류** | ✅ **세션 9(2026-07-09) 해결** — `_render_faker_form()` locale 드롭다운 선택값을 도움말 텍스트에 동적으로 반영. `Faker('{selected_locale}')` 형식으로 업데이트. | ~~권장~~ ✅ |

---

## 3. Data Requirements

| ID | 항목 | 상태 | 근거 |
|---|---|---|---|
| DR-001 | purpose — 비어있지 않은 문자열 | [x] | `input_spec.py` `min_length=1, max_length=1000` |
| DR-002 | usage — 비어있지 않은 문자열 | [x] | `input_spec.py` `min_length=1, max_length=1000` |
| DR-003 | column_count — 정수 ≥ 1 | [x] | `input_spec.py` `ge=1` + `_validate_columns()` |
| DR-004 | column_definitions — 구조화 형식 | [x] | `schemas/column_spec.py` Pydantic |
| DR-005 | data_context — 비어있지 않은 문자열 | [x] | `input_spec.py` `min_length=1, max_length=5000` |
| DR-006 | row_count — 정수 ≥ 1, 상한 10B | [x] | `input_spec.py` `ge=1, le=10_000_000_000` |
| DR-007 | seed — Optional, 미지정 시 자동 생성 | [x] | `engine/seed_manager.py` |
| DR-008 | distribution / rules — Phase 2 | [-] | 보류 |
| DR-009 | output_format — enum 검증 | [x] | `input_spec.py` `Literal["csv", "markdown"]` |
| DR-010 | chunk_size — Optional, Phase 2 | [x] | `input_spec.py` Optional field; CLI `--chunk-size` |

> **⚠️ 불일치 — DR-005 / Q-005**: `data_context` 최대 길이를 5000자로 코드에 구현했으나,  
> PRD §19 Q-005("컨텍스트 입력 최대 길이 제한")는 여전히 **Open** 상태임.  
> 코드가 Q-005를 묻지 않고 먼저 결정한 충돌. 다음 세션에서 Q-005 공식 Close 필요.

---

## 4. Security & Access Control

| ID | 항목 | 상태 | 근거 |
|---|---|---|---|
| SEC-001 | 인증 통과 사용자만 호출 가능 | [ ] | Q-003 Open — 보안팀 미결정. 현재 인증 미구현. `app.py` 상단에 Q-003 플레이스홀더 주석 및 적용 위치 명시됨 |
| SEC-002 | 입력 PII 마스킹/거부 | [x] | `validators/pii_filter.py` REJECT 정책 기본. `VDG-E901` |
| SEC-003 | 출력 "Synthetic Data" 라벨 | [x] | `metadata/recorder.py` `synthetic: true` + Markdown 주석 |
| SEC-004 | 감사 로그 보관 | [x] | `observability/audit.py` JSONL. `VDG_AUDIT_LOG` 환경변수 |
| SEC-005 | LLM API 키 환경변수/Secrets Manager | [x] | `.env` 기반. 코드 저장 없음 (SEC-005 정책 준수) |

> **⚠️ 불일치 — Implementation Notes §6.3**: "LLM 응답에서도 같은 PII 필터를 거친다"는 문장은  
> `ContextEngine`이 Phase 3 스텁이므로 **현재 미구현인 설계 의도**임. LLM 응답 PII 스캔 코드 없음.

---

## 5. Success Metrics (KPI)

| ID | Metric | Target | 실측 상태 |
|---|---|---|---|
| KPI-001 | 입력 스키마 ↔ 출력 데이터 일치율 | 100% | [x] Pydantic strict + semantic 검증으로 보장 |
| KPI-002 | 1,000만 행 작업 성공률 ≥ 99% | ≥ 99% | [~] `scripts/load_test_10m.py` 단건 실측. CI 지속 측정 미설정 |
| KPI-003 | 10만 행 평균 생성 시간 ≤ 60초 | ≤ 60초 | [x] 실측 ~4초 |
| KPI-004 | 컨텍스트 만족도 ≥ 4/5 | ≥ 4/5 | [ ] LLM 미구현으로 사용자 평가 불가 |
| KPI-005 | 시드 + 입력 출력 해시 일치율 100% | 100% | [x] resume SHA256 일치 실증 (README §5.2) |
| KPI-006 | 1,000만 행 최대 RAM ≤ 1GB | ≤ 1GB | [x] 실측 101 MiB |

---

## 6. Open Questions

| ID | 질문 | 현재 코드 상태 | Resolution |
|---|---|---|---|
| Q-001 | LLM 백엔드 — 게이트웨이 vs 직접 호출 | Phase 3 미구현. 잠정 방침: Anthropic API 직접 호출. `engine/context_engine.py` `_call_llm()` 어댑터 메서드에 Q-001 플레이스홀더 주석 | Open |
| Q-002 | 산출물 보관 기간/삭제 정책 | 잠정 방침: VDG 도구 파일 삭제 책임 없음. `metadata/recorder.py`에 Q-002 플레이스홀더 주석 | Open |
| Q-003 | 사용자 인증 방식 | 잠정 방침: 내부망 제한 노출. `app.py`에 Q-003 플레이스홀더 주석 및 적용 위치 명시 | Open |
| Q-004 | 미리보기↔본 생성 시드 동기화 | `cli.py` Option A 구현 + `TestPreviewSeedSync` 회귀 테스트 2종 통과. `counts` 모드 컬럼 포함 시 예외 경고 안내 구현: `cli.py` `cmd_preview()` stderr 경고 / `app.py` Step 3 `st.warning()` / README §4.2 제약 명시 (2026-07-08) | **Resolved** |
| Q-005 | data_context 최대 길이 | `schemas/input_spec.py` `max_length=5000` 기준으로 공식화 (2026-07-08). PRD §19 Resolved 처리 완료. | **Resolved** |

---

## 7. Phase 별 DoD 실측 요약

| Phase | PRD 목표 | 실측 상태 | 주요 미충족 |
|---|---|---|---|
| Phase 1 | 요구사항 정의 | ✅ Done | — |
| Phase 2 | FR-001~FR-009 MVP + FR-013 로그 | ✅ Done (FR-003 부분) | FR-003 LLM 미구현, FR-009 PreviewService 스텁 잔존 |
| Phase 3 | LLM 연계, 다국어 | ✅ Done | **현재 운영 가능한 프로덕션 경로: Rule + Faker(locale 기반)**. AnthropicLLMClient 구현 완료(Q-001); LLM은 API 접근 시 활성화되는 선택적 확장. FR-012-a(Faker locale 다국어) 완료. API 키 부재 시 안전 처리 완료. |
| Phase 4 | 대용량/스트리밍/Resume/감사로그 | ✅ Done (FR-011 부분) | FR-011 다중 파일 분할 미구현 (단일 파일 append) |
| Phase 5 | 내부 파일럿 | ⏳ Ready | — |

---

## 8. 아키텍처 부채 목록

다음은 기능은 동작하지만 설계상 정비가 필요한 항목들이다. 버그가 아니므로 즉시 수정 불필요.

| 항목 | 내용 | 조치 제안 |
|---|---|---|
| `preview/service.py` 미사용 스텁 | FR-009 미리보기는 `cli.py` 인라인으로 구현됨. `PreviewService`는 `NotImplementedError` 상태로 방치 | Phase 3에서 PreviewService 실구현 또는 모듈 제거 |
| Q-005 미결 vs 코드 구현 (해소됨) | 5000자 제한이 코드에 먼저 구현됨. PRD §19 Q-005 Resolved 처리 완료 (2026-07-08) | — 완료 — |
| WinError 5 flaky test (환경 이슈) | Windows 파일 잠금 경합(WinError 5). 기존 확인된 플랫폼 이슈; 세션 순서 2 최초 발견, 세션 순서 3·4·5 재확인. 어떤 변경사항과도 무관. **트래킹 중, 수정 범위 밖** | 향후 Windows 파일 잠금 픽스처 개선 시 해소 예상 |
| 배치 크기 벤치마크 (세션 순서 5) | `scripts/llm_batch_bench.py` — mock 기반. 권장값 200, 실제 API 재검증 예정. `Implementation Notes §12.2` 업데이트 완료 (2026-07-09) | Phase 3 API 연동 시 100~300 범위 재측정 |

---

## 9. API 접근 가능 시 수행 항목

> 현재 실행 환경은 Anthropic API에 접근할 수 없습니다.  
> 아래 항목은 `ANTHROPIC_API_KEY`가 세팅된 환경에서 수행해야 합니다.  
> 현재 Phase 3 완료 조건에는 포함되지 않습니다.

| 항목 | 담당 모듈 | 비고 |
|---|---|---|
| 실제 API 통합 테스트 실행 | `tests/integration/test_llm_api.py` 11종 | ANTHROPIC_API_KEY 세팅 후 `pytest tests/integration/test_llm_api.py -v` |
| 배치 크기 실측 벤치마크 (`--real-api`) | `scripts/llm_batch_bench.py --real-api` | `Implementation Notes §12.2` 권장값(200) 실측 검증 및 언어별 _TOKENS_PER_VALUE 조정 |
| FR-012-b LLM 기반 자유 텍스트 다국어 | `engine/llm_client.py` `AnthropicLLMClient.set_lang_code()` | `AnthropicLLMClient` 이미 구현됨; 실측 품질 검증 + unicode 게이트 하드 모드 전환 검토 (Phase 4 예약) |
| 실제 API LLM 출력 PII 게이트 검증 | `validators/pii_filter.py` `scan_output()` | LLM 응답 PII 패턴 실측 (현재 rule 기반 대체로 우회됨) |
| KPI-004 컨텍스트 만족도 측정 | 사용자 평가 | LLM 기반 생성 활성화 후 ≥ 4/5 평가 수행 |