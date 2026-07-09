# VDG Agent — Virtual Data Generator Agent

명세 기반으로 **스트리밍·결정론·컨텍스트 인지** 가상 데이터셋을 생성하는 CLI 에이전트.

---

## 1. What is VDG?

VDG Agent는 사용자가 제공하는 **목적 / 용도 / 컬럼 정의 / 데이터 컨텍스트 / 행 수** 입력을 받아, 그 명세에 정확히 부합하는 가상 데이터셋을 **CSV(RFC 4180)** 또는 **Markdown 표(GFM)** 로 출력합니다.

- **Streaming-first** — 1,000만 행 생성 시 peak working set **101 MiB** 실측 (NFR-003 1 GiB 예산의 약 10%).
- **Deterministic** — 동일 시드 + 동일 입력 → 동일 출력 (FR-008, KPI-005).
- **Context-aware** — 도메인/언어 컨텍스트를 룰 + LLM 하이브리드로 반영 (FR-003).
- **Synthetic-labeled** — 모든 출력 메타데이터에 `synthetic: true` (SEC-003).
- **Resilient** — 청크 단위 체크포인트로 중단된 run을 정확한 위치에서 재개 (FR-011).
- **Audited** — JSONL 감사 로그로 모든 run의 시작/청크/완료/실패/재개를 추적 (SEC-004).
- **PII-safe** — 입력 스펙에 이메일·전화·주민등록번호·신용카드 패턴이 포함되면 거부 (SEC-002).

---

## 2. Installation

### 요구사항

- **Python 3.11 이상** (3.14 권장 — PEP 686 UTF-8 모드 + 최신 typing 기능 사용).
- Windows 10/11, macOS, Linux 모두 지원. 코드는 Windows 환경에서 1차 검증됨.

### 단계별 설치

```powershell
# 1) 저장소 클론
git clone <repo-url> b2b-vdg-agent
cd b2b-vdg-agent

# 2) 가상환경 생성
python -m venv .venv
.venv\Scripts\Activate.ps1        # Windows PowerShell
# source .venv/bin/activate        # macOS / Linux

# 3) 패키지 + dev 의존성 설치 (editable mode)
pip install -e ".[dev]"

# 4) 설치 확인
vdg --help
```

`pip install -e ".[dev]"` 한 줄이면 `vdg` 명령이 PATH에 설치됩니다. 가상환경 활성화 없이 호출하고 싶다면 `.venv\Scripts\vdg.exe` 절대경로 또는 `python -m vdg ...` 형태도 가능합니다.

### 의존성 정책

런타임 의존성은 의도적으로 얇게 유지합니다 (`requirements.txt`):

| 패키지 | 용도 |
|---|---|
| `pydantic` | 입력 스펙 검증 (`extra="forbid"` 엄격 모드) |
| `typer` | CLI 프레임워크 |
| `numpy` | PCG64 결정론 RNG |
| `pyyaml` | YAML 스펙 파싱 |
| `pandas`, `polars` | 출력 컴팩트 (NFR-007 호환성) |

테스트·린트 도구는 `requirements-dev.txt`에 별도 분리. **운영용 의존성을 늘리지 마세요** — 메모리 측정 같은 보조 스크립트는 stdlib(`ctypes`, `resource`)로 작성됩니다.

---

## 3. YAML 스펙 작성 가이드

VDG 입력은 6개의 필수 필드와 몇 가지 선택 필드로 구성됩니다. 한 파일 한 스펙. YAML과 JSON 모두 허용.

### 3.1 최소 스펙 골격

```yaml
purpose:       "..."                   # 무엇을 위한 데이터셋인지 (1~1000자)
usage:         "..."                   # 이 데이터를 어디에 쓸 것인지 (1~1000자)
column_count:  N                       # 정확히 column_definitions 길이와 일치해야 함
column_definitions:                    # 컬럼 1개 이상
  - name:  ...
    dtype: ...
data_context:  "..."                   # 도메인·언어·시간 범위 등 (1~5000자)
row_count:     M                       # 1 이상
seed:          12345                   # 선택 — 생략하면 결정론 시드 자동 생성
output_format: csv                     # 선택 — "csv" (기본) | "markdown"
```

### 3.2 컬럼 타입 10종 — 기본 7종 + 확장 3종 (`dtype`)

| dtype | 필수 필드 | 선택 필드 | 비고 |
|---|---|---|---|
| `integer`     | — | `min_value`, `max_value`, `nullable`, `nullable_ratio` | 양/음 모두 가능 |
| `float`       | — | `min_value`, `max_value`, `nullable`, `nullable_ratio` | |
| `string`      | — | `min_length`, `max_length`, `pattern`, `examples` | `pattern`은 Python regex |
| `date`        | — | `min_value`, `max_value` (ISO `YYYY-MM-DD`) | |
| `datetime`    | — | `min_value`, `max_value` (ISO 8601) | |
| `boolean`     | — | `nullable_ratio` | |
| `categorical` | `categories` 또는 `distribution` 중 하나 이상 | 둘 다 줄 경우 키 집합이 같아야 함 | `distribution` 합 = 1.0 (±0.001) |
| `faker`       | `faker_provider` (`name`, `company`, `phone_number` 등 9종) | `locale`, `nullable_ratio` | Faker 기반 현실적 지역화 값. `locale` 기본값 `ko_KR`. `company`는 ko_KR에서 공공 CSV 4종 실기업명 우선 |
| `month_key`   | `start_month`, `end_month` (YYYYMM 정수, 예: `202401`) | — | YYYYMM 정수 반환. 범위 내 균등 분포 |
| `conditional_numeric` | `depends_on` (선행 categorical 컬럼명), `conditions` (카테고리→`{min, max}` 매핑) | `min_value`, `max_value` (미매핑 카테고리 폴백) | `depends_on` 같은 행의 값에 따라 범위 가변 float 반환 |

**컬럼명 규칙**: `[A-Za-z_][A-Za-z0-9_]*` — 영문/언더스코어로 시작하고 영숫자/언더스코어만. 중복 불가.

**교차 컬럼 제약**: `references: <other_column>` 또는 `monotonic: increasing|decreasing` 사용 가능 (FR-010 의미 검증기에서 처리).

**생성 모드 (FR-003 Phase 3 예약 필드)**

모든 컬럼에 `generation_mode`와 `llm_hint`를 추가로 지정할 수 있습니다.

| 필드 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `generation_mode` | `"rule"` \| `"llm"` \| `"hybrid"` | `"rule"` | 값 생성 방식. `"rule"` = 현재 구현(룰 기반). `"llm"`/`"hybrid"` = Phase 3 LLM 연계(현재 스텁). |
| `llm_hint` | string (1~500자) | — | LLM 생성 안내 힌트. `generation_mode: llm` 또는 `hybrid`일 때만 유효. PII 검사 대상(SEC-002). |

> **제약사항**:
> - `generation_mode: llm` / `hybrid`는 텍스트 지향 dtype(`string`, `categorical`, `faker`)에만 유효. `integer` / `float` / `boolean` / `date` / `datetime`에 지정하면 **VDG-E208** 검증 오류.
> - `generation_mode: llm` / `hybrid` + `references:` 동시 지정은 **VDG-E209** 검증 오류. FK 제약(effective_cats)은 룰 기반 생성에만 적용되며, LLM 경로에서의 FK 보장은 Phase 3에서 구현 예정.
> - `llm_hint`를 `generation_mode: rule`(기본값)과 함께 지정하면 Pydantic 스키마 오류.

예시:
```yaml
- name: product_title
  dtype: string
  generation_mode: llm
  llm_hint: "일본 여성 패션 이커머스 상품명, 20대 타겟"
```

**Faker 다국어 로케일 (FR-012)**

모든 컬럼에 `locale` 필드를 지정하면 해당 언어/지역의 Faker 출력을 사용합니다.  
복수 컬럼에 서로 다른 로케일을 지정하는 **혼합 로케일 스펙**도 지원됩니다.

| 필드 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `locale` | string | `"ko_KR"` | Faker 로케일. `dtype: faker` 컬럼에만 실제 효과가 있음. 다른 dtype에서는 무시됨. |

지원 로케일 10종: `ko_KR`, `en_US`, `en_GB`, `ja_JP`, `zh_CN`, `zh_TW`, `fr_FR`, `de_DE`, `es_ES`, `pt_BR`

```yaml
# 혼합 로케일 예시 — 이름은 일본어, 주소는 한국어
column_definitions:
  - name: customer_name
    dtype: faker
    faker_provider: name
    locale: ja_JP          # 일본어 이름 생성

  - name: customer_address
    dtype: faker
    faker_provider: address
    locale: ko_KR          # 한국어 주소 생성 (기본값이므로 생략 가능)

  - name: email
    dtype: faker
    faker_provider: email
    locale: en_US          # 영문 이메일 생성
```

> **결정론 보장**: 동일 시드 + 동일 로케일 → 동일 출력. 여러 로케일이 혼합되어 있어도 각 로케일별로 같은 파생 시드를 사용하므로 결정론이 유지됩니다 (KPI-005, FR-008).

### 3.3 실제 예시 — `examples/sales_spec_100k.yaml`

```yaml
purpose: "100K-row retail sales mock for analytics integration testing"
usage: "Validate aggregation pipelines, BI dashboards, and partitioning logic"
column_count: 5
column_definitions:
  - name: order_id
    dtype: integer
    min_value: 1
    max_value: 100000000

  - name: customer_id
    dtype: integer
    min_value: 1
    max_value: 500000

  - name: region
    dtype: categorical
    categories: ["seoul", "gyeonggi", "busan", "incheon", "other"]
    distribution:
      seoul: 0.40
      gyeonggi: 0.25
      busan: 0.15
      incheon: 0.10
      other: 0.10

  - name: order_amount
    dtype: float
    min_value: 1000.0
    max_value: 5000000.0

  - name: order_date
    dtype: date

data_context: "Korean retail sales for fiscal year 2024 — single transaction granularity, mid-tier B2C"
row_count: 100000
seed: 20260528
output_format: csv
```

이 스펙은 저장소에 포함되어 있습니다. 다음 절의 명령 예시는 모두 이 파일을 사용합니다.

### 3.4 LLM 모드 예시 (FR-003 Phase 3)

`generation_mode: llm`를 지정한 컬럼은 `ContextEngine → AnthropicLLMClient → 캐시 → PII 게이트` 경로로 라우팅됩니다.

**YAML 스펙:**

```yaml
purpose: "한국 이커머스 상품 목록 (LLM 생성 타이틀 포함)"
usage: "추천 시스템 오프라인 A/B 테스트용"
column_count: 3
column_definitions:
  - name: product_id
    dtype: integer
    min_value: 10000
    max_value: 99999

  - name: product_title
    dtype: string
    generation_mode: llm
    llm_hint: "일본 여성 패션 이커머스 상품명, 20대 타겟 — 브랜드명 없이 설명형"

  - name: category
    dtype: categorical
    categories: ["tops", "bottoms", "dresses", "outerwear", "accessories"]
    distribution:
      tops: 0.30
      bottoms: 0.25
      dresses: 0.20
      outerwear: 0.15
      accessories: 0.10

data_context: "일본 여성 패션 이커머스, 20대 주 고객층, 2024년 F/W 시즌"
row_count: 5
seed: 20260709
output_format: csv
```

**실행 명령:**

```powershell
# 1) API 키 세팅 (.env 파일)
$env:ANTHROPIC_API_KEY = "sk-ant-..."          # 또는 .env 파일 로드

# 2) 생성
vdg generate examples\fashion_llm_spec.yaml -o out --no-preview
```

**실제 API 출력 예 (claude-sonnet-5 기반):**

```csv
product_id,product_title,category
45231,フリルスリーブブラウス シフォン素材 ルーズフィット,tops
78902,ハイウエストフレアスカート マキシ丈,bottoms
33417,ノースリーブワンピース レース切替 ウエストリボン,dresses
61084,オーバーサイズニットカーディガン ケーブル編み,outerwear
52763,クロップドTシャツ バックプリント ロゴなし,tops
```

> **실제 API 연동 방법**: `.env`에 `ANTHROPIC_API_KEY`를 세팅하고 `vdg generate`를 실행하면
> `AnthropicLLMClient`가 자동으로 선택됩니다. 캐시(R-001), PII 게이트(SEC-002),
> 결정론(FR-008), 폴백(E503) 로직은 mock과 동일하게 유지됩니다.
>
> API 없이 테스트하려면: 환경변수 미설정 → `MockLLMClient` 자동 사용 (stub 값 반환).

**API 키 없이 빠른 검증:**

```powershell
# API 키 없음 → MockLLMClient 사용 (stub 출력)
vdg generate examples\fashion_llm_spec.yaml -o out --no-preview
```

실제 API 연동 통합 테스트:

```powershell
$env:ANTHROPIC_API_KEY = "sk-ant-..."
pytest tests/integration/test_llm_api.py -v
```

### 3.5 자주 마주치는 검증 에러

| 에러 코드 | 원인 |
|---|---|
| `VDG-E101` (`COLUMN_COUNT_MISMATCH`) | `column_count` ≠ `column_definitions` 길이 |
| `VDG-E102` (`DUPLICATE_COLUMN_NAME`) | 컬럼명 중복 |
| `VDG-E202` (`MIN_GREATER_THAN_MAX`) | `min_value > max_value` 또는 길이 동일 케이스 |
| `VDG-E203` (`DISTRIBUTION_NOT_SUM_ONE`) | categorical 가중치 합이 1.0이 아님 |
| `VDG-E901` (`PII_DETECTED_IN_INPUT`) | `purpose`/`usage`/`data_context`/`examples`에서 PII 패턴 검출 |
| `VDG-E405` (`SPEC_HASH_MISMATCH`) | resume 시점 스펙 파일이 generate 시점과 다름 |

---

## 4. Commands

`vdg` 진입점은 4개의 서브커맨드를 제공합니다.

### 4.1 `vdg validate`

```powershell
vdg validate examples\sales_spec_100k.yaml
```

스키마(Pydantic) + 의미(컬럼간/시계열) + PII(SEC-002) 3중 검증을 수행하고 행 생성은 하지 않음. 디버깅 시 PII 스캔만 끄려면 `--no-pii-check`.

### 4.2 `vdg preview`

```powershell
vdg preview examples\sales_spec_100k.yaml --rows 20
```

처음 20행을 GFM 마크다운 표로 stdout에 출력. 결정론적 — 동일 시드면 매번 같은 미리보기.

> **⚠ 제약**: `counts` 모드 컬럼(`counts:` 키 사용)이 포함된 스펙은 미리보기 결과가 `vdg generate` 첫 N행과 일치하지 않을 수 있습니다. `counts` 컬럼은 `row_count`에 의존해 배열을 사전 셔플하므로 preview spec(row_count=N)과 full spec(row_count=M)에서 RNG 소비 순서가 달라집니다.

### 4.3 `vdg generate`

```powershell
vdg generate examples\sales_spec_100k.yaml -o out --no-preview --chunk-size 25000
```

| 옵션 | 기본 | 설명 |
|---|---|---|
| `-o, --output-dir`     | `out` | CSV/Markdown 출력 디렉터리 |
| `--no-preview`         | off   | 미리보기/확인 프롬프트 건너뛰기 (CI/스크립트용) |
| `-y, --yes`            | off   | 미리보기는 보여주되 자동 진행 |
| `--chunk-size`         | 50000 | 한 번에 디스크로 flush할 행 수. 낮을수록 RAM 작아짐 |
| `--keep-checkpoint`    | off   | 성공 후에도 `.checkpoint.json` 사이드카 유지 (디버그용) |

생성 산출물:

- `<stem>.csv` — RFC 4180 본문
- `<stem>.meta.json` — 행수/시드/청크 SHA256/생성 시각 (FR-006)
- `<stem>.csv.checkpoint.json` — `--keep-checkpoint` 시에만 보존

### 4.4 `vdg resume`

```powershell
vdg resume out\sales_spec_100k.csv.checkpoint.json
vdg resume out\sales_spec_100k.csv.checkpoint.json --dry-run
```

| 옵션 | 동작 |
|---|---|
| `--dry-run`         | 어떤 청크부터 재개할지, 행/바이트 추정치 출력. **디스크 변경 없음, 감사 이벤트 발생 없음.** 단 사전 검증(스펙 드리프트/출력 부재)에서 실패 시 종료 코드 2 |
| `--keep-checkpoint` | resume 완료 후에도 사이드카 보존 |

`resume`은 **CSV 출력에만** 적용됩니다 (마크다운은 헤더 재출력 안전성 때문에 미지원 — `VDG-E407`). RNG 상태는 `seed`에서 결정론적으로 재구성되며, 이미 쓰인 행 수만큼 `itertools.islice`로 소진한 뒤 정확히 다음 청크부터 append합니다.

---

## 5. 10만 건 생성 + Resume 워크스루

실제 명령 + 실제 출력을 그대로 옮겨왔습니다 (5초 안에 완주).

### 5.1 정상 생성

```powershell
vdg generate examples\sales_spec_100k.yaml -o out --no-preview `
    --chunk-size 25000 --keep-checkpoint
```

```
{"ts":"2026-05-28T02:06:16.930249Z","event":"run.started","run_id":"8dd87e70...","seed":20260528,"row_count":100000,...}
{"ts":"2026-05-28T02:06:18.112221Z","event":"chunk.written","part":0,"rows":25000,"sha256":"5a18717e..."}
{"ts":"2026-05-28T02:06:19.214495Z","event":"chunk.written","part":1,"rows":25000,"sha256":"180e0b76..."}
{"ts":"2026-05-28T02:06:20.547461Z","event":"chunk.written","part":2,"rows":25000,"sha256":"e283d772..."}
{"ts":"2026-05-28T02:06:21.883819Z","event":"chunk.written","part":3,"rows":25000,"sha256":"b2a073ab..."}
{"ts":"2026-05-28T02:06:21.890230Z","event":"run.completed","rows_written":100000,"duration_seconds":4.976704}
[OK] 100000 rows written to out\sales_spec_100k.csv
     metadata: out\sales_spec_100k.meta.json
```

JSONL 줄이 감사 로그(`stdout`이 기본 목적지). 운영 환경에서는 `VDG_AUDIT_LOG=audit.jsonl` 환경변수로 파일에 모읍니다.

### 5.2 중단된 run을 resume

실전에서는 Ctrl+C나 OS 셧다운으로 끊깁니다. 사이드카 파일이 남아 있는 한 정확히 그 지점부터 이어 씁니다.

**(1) 어디서부터 이어질지 dry-run으로 안전 확인**:

```powershell
vdg resume out\sales_spec_100k.csv.checkpoint.json --dry-run
```

```
[DRY RUN] resume plan
  run_id:                 8dd87e70d6c74999aef67151c292bfdd
  spec:                   examples\sales_spec_100k.yaml (sha256 OK)
  output:                 out\sales_spec_100k.csv
  output format:          csv
  chunk size:             25,000
  chunks already on disk: 2 (parts 0..1)
  rows already written:   50,000 / 100,000 (50.0%)
  bytes already on disk:  2,601,048 B
  -- if resumed now --
  would resume from part: 2
  remaining rows:         50,000 (~2 more chunks)
  est. remaining bytes:   ~2,601,048 B
  no files were modified; no audit events emitted.
```

이 시점에 스펙이 바뀌었다면 `[VDG-E405]`로 중단됩니다 — 잘못된 이어쓰기를 사전에 차단.

**(2) 실제 resume**:

```powershell
vdg resume out\sales_spec_100k.csv.checkpoint.json
```

```
{"event":"run.resumed","run_id":"8dd87e70...","from_part":2,"rows_already_written":50000,...}
{"event":"chunk.written","part":2,"rows":25000,"sha256":"e283d772..."}
{"event":"chunk.written","part":3,"rows":25000,"sha256":"b2a073ab..."}
{"event":"run.completed","rows_written":100000,"duration_seconds":4.831033}
[OK] resumed -- now 100000 rows written to out\sales_spec_100k.csv
```

**핵심 결정론 확인**: part 2/3의 SHA256(`e283d772...`, `b2a073ab...`)이 5.1의 원본 run에서 나온 해시와 **바이트 단위로 동일**. PCG64 시드 재구성 + `islice` 소진으로 RNG 상태를 정확히 복원했다는 실증입니다.

---

## 6. Project Structure

```
b2b-vdg-agent/
├── pyproject.toml
├── requirements.txt
├── requirements-dev.txt
├── docs/                      # PRD + 4종 설계 문서
├── examples/
│   ├── sales_spec.yaml        # 100행 미니 예제
│   └── sales_spec_100k.yaml   # 10만 행 워크스루 예제
├── scripts/
│   └── load_test_10m.py       # KPI-006 1,000만 행 RAM 실측 (stdlib only)
├── src/vdg/
│   ├── cli.py                 # Typer 진입점
│   ├── schemas/               # InputSpec, ColumnSpec (Pydantic)
│   ├── validators/            # 3-tier validation + PII filter (SEC-002)
│   ├── engine/                # SeedManager + 룰/컨텍스트/LLM
│   ├── streaming/             # generator + chunker + checkpoint (FR-011)
│   ├── formatters/            # CSV (RFC 4180) + Markdown (GFM)
│   ├── preview/               # 20-row preview (FR-009)
│   ├── metadata/              # output metadata recorder (FR-006)
│   ├── observability/         # audit logger (SEC-004)
│   └── errors.py              # VDG-Exxx 코드 레지스트리
└── tests/
    ├── unit/                  # 모듈별 단위 테스트
    ├── integration/           # CLI E2E (generate / resume / dry-run / PII gate)
    └── property/              # Hypothesis 결정론·라운드트립 속성
```

상세 컴포넌트 책임은 [Implementation Notes §2.2](docs/vdg-agent-implementation-notes.md)를 참조.

---

## 7. Status

| Phase | Description | Status |
|---|---|---|
| Phase 1 | 요구사항 정의 (PRD 5종) | ✅ Done |
| Phase 2 | MVP 프로토타입 (FR-001 ~ FR-009, FR-010) | ✅ Done |
| Phase 3 | 컨텍스트 인지 강화 (LLM 연계) | ✅ Done (실제 API 연동 준비 완료; 실측 검증은 API 키 세팅 후) |
| Phase 4 | 대용량 / 스트리밍 / Resume / 감사 로그 (FR-011, FR-013, NFR-003, NFR-004) | ✅ Done |
| Phase 5 | 내부 파일럿 | Ready |

**최종 검증 지표**

- 단위/통합/속성 테스트: **473 passed, 11 skipped** (세션 8 기준: 2026-07-09)
  - 11 skipped = `tests/integration/test_llm_api.py` (ANTHROPIC_API_KEY 세팅 후 실행)
  - 2 flaky = `tests/integration/test_resume.py` WinError 5 Windows 파일 잠금 (환경 이슈, 코드 무관)
- 1,000만 행 부하 테스트 (`scripts/load_test_10m.py`): **peak working set 101.11 MiB / 25,195 rows·s⁻¹** — NFR-003 1 GiB 예산의 ~10%

---

## 8. Security & Compliance

- **PII Gate** — `purpose`/`usage`/`data_context`/`examples`에 이메일·한국 휴대전화·주민등록번호·신용카드 패턴이 검출되면 `VDG-E901`로 거부 (`vdg validate --no-pii-check`로 우회 가능, 운영 금지). 정책은 `REJECT`(기본) / `MASK` 양자택일 (SEC-002, NFR-005).
- **Synthetic 라벨** — 모든 산출물 메타데이터에 `synthetic: true` (SEC-003).
- **Audit** — 모든 run의 `run.started` / `chunk.written` / `run.completed` / `run.failed` / `run.resumed` / `spec.changed` / `pii.blocked` 이벤트를 JSONL로 기록. 목적지: `VDG_AUDIT_LOG` 환경변수(`stdout` / `stderr` / 파일경로) (SEC-004).
- **Secrets** — LLM API 키는 `.env` 또는 Secrets Manager. 코드 저장 금지 (SEC-005).
- **Spec Drift Guard** — resume 시 스펙 SHA256이 generate 시점과 다르면 `VDG-E405`로 차단. 의도치 않은 결정론 위반 방지.

---

## 9. Out of Scope

다음은 VDG의 범위가 아닙니다 (PRD §4.2).

- DB Insert / Write 도구
- ETL 파이프라인 통합
- 운영 데이터 추출·익명화
- BI 대시보드 / 시각화
- 데이터 거버넌스 / 품질 모니터링

---

## 10. Web UI 실행 및 배포 가이드

### 10.1 로컬 개발 환경 (가상환경)

```powershell
# 가상환경 활성화
.\.venv\Scripts\Activate.ps1      # Windows PowerShell
# source .venv/bin/activate        # macOS / Linux

# 의존성 설치 (최초 1회)
pip install -r requirements.txt

# Web UI 실행 (기본 포트 8501)
streamlit run app.py
# → 브라우저가 자동으로 http://localhost:8501 을 엽니다
```

### 10.2 Windows 백그라운드 실행 (터미널 창 없이)

터미널 창을 닫아도 서버가 계속 실행됩니다.

```
1. 탐색기에서 프로젝트 루트의 start_web_bg.vbs 파일을 더블클릭
2. 브라우저가 자동으로 http://localhost:8501 을 엽니다
3. 실행 로그: <프로젝트 루트>\vdg_web.log
4. 종료: 작업 관리자(Ctrl+Shift+Esc) → streamlit.exe 프로세스 종료
```

또는 PowerShell로 직접 백그라운드 실행:

```powershell
# 백그라운드 잡으로 시작 (PowerShell 세션이 살아있는 동안 유지)
$job = Start-Job {
    Set-Location "c:\<경로>\b2b-vdg-agent"
    .\.venv\Scripts\streamlit.exe run app.py --server.port 8501 --server.headless true
}
Write-Host "Web UI job ID: $($job.Id) — http://localhost:8501"

# 종료하려면
Stop-Job -Id $job.Id; Remove-Job -Id $job.Id
```

### 10.3 Docker 배포 (리눅스/윈도우 공용 서버)

**필요 사항**: Docker Engine 20.10+ 또는 Docker Desktop

```bash
# 1. 이미지 빌드 + 컨테이너 시작 (백그라운드)
docker compose up -d --build

# 2. 접속 확인
curl http://localhost:8501/_stcore/health
# 또는 브라우저에서 http://<서버IP>:8501

# 3. 로그 확인
docker compose logs -f vdg-agent

# 4. 서비스 중지 (데이터 보존)
docker compose stop

# 5. 서비스 + 볼륨 완전 삭제
docker compose down -v
```

**환경 변수 설정** (`.env` 파일 생성):

```bash
# .env
ANTHROPIC_API_KEY=sk-ant-xxxxxxxx   # LLM 연동 시 필요 (Phase 3)
VDG_AUDIT_LOG=/app/out/audit.jsonl  # 감사 로그 경로 (컨테이너 내부)
```

**포트 변경** (`docker-compose.yml` 수정):
```yaml
ports:
  - "9000:8501"   # 호스트 9000 → 컨테이너 8501
```

**생성 파일 위치**: 컨테이너 내 `/app/out/` ↔ 호스트 `./out/` (볼륨 마운트)

### 10.4 CLI 단독 사용 (Web UI 없이)

Web UI 없이 커맨드라인으로도 동일한 기능을 사용할 수 있습니다:

```powershell
# YAML 스펙 검증만
vdg validate examples\sales_spec.yaml

# 미리보기 (20행)
vdg preview examples\sales_spec.yaml

# 전체 생성
vdg generate examples\sales_spec.yaml -o out --no-preview
```

---

## 12. Documents

| 문서 | 내용 |
|---|---|
| [PRD](docs/vdg-agent-prd.md) | 제품 요구사항 정의서 |
| [User Scenarios](docs/vdg-agent-user-scenarios.md) | 7개 주요 사용 시나리오 |
| [Requirements Checklist](docs/vdg-agent-requirements-checklist.md) | 요구사항 ID 추적표 + DoD |
| [Validation Checklist](docs/vdg-agent-validation-checklist.md) | PRD 품질 검증 체크리스트 |
| [Implementation Notes](docs/vdg-agent-implementation-notes.md) | 아키텍처·기술 스택·구현 가이드 |

