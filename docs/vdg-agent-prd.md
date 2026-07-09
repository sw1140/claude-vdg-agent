# Product Requirements Document: Virtual Data Generator Agent (VDG Agent)

## 1. Overview

### 1.1 Product Name

Virtual Data Generator Agent (VDG Agent)

### 1.2 Document Purpose

본 문서는 **VDG Agent**의 제품 요구사항을 정의한다.

VDG Agent는 SQL 기반 분석 모델, 데이터 파이프라인, 그리고 다양한 AI 에이전트의 테스트를 위한 **가상(mock) 데이터를 사용자 정의 컨텍스트에 맞춰 생성**하는 AI 에이전트이다. 본 문서는 비즈니스 배경, 사용자 문제, 목표, 범위, 기능 요구사항, 비기능 요구사항, 데이터 요구사항, 워크플로, 성공 지표, 리스크, 가정, 미해결 질문을 포함한다.

### 1.3 Summary

VDG Agent는 사용자가 제공하는 **목적(purpose), 용도(usage), 컬럼 수/정의, 데이터 컨텍스트, 총 행 수** 입력을 받아, 그 명세에 정확히 부합하는 가상 데이터셋을 **Markdown 표 또는 CSV** 등 공유 가능한 문서 포맷으로 출력한다. 이론상 무제한 규모의 데이터를 생성할 수 있도록 **스트리밍/청크 기반 아키텍처**를 채택하며, 다른 AI 에이전트나 분석 도구가 즉시 소비 가능한 형태로 표준화된 출력을 제공한다.

---

## 2. Background

### 2.1 Business Context

데이터 분석가, AI 에이전트 개발자, 시스템 개발자는 SQL 모델, 분석 로직, 데이터 파이프라인, AI Agent 동작을 검증하기 위해 **현실적이면서도 통제된 테스트 데이터셋**을 필요로 한다. 그러나 실제 운영 데이터를 테스트에 직접 사용하기 어려운 보안·프라이버시 제약이 있고, 수작업으로 만든 더미 데이터는 규모와 다양성이 부족한 경우가 많다.

### 2.2 Current Problems

- 대규모 테스트 데이터를 수작업으로 만드는 데 많은 시간이 소요된다.
- 컬럼 구조, 분포, 컨텍스트를 매번 새로 정의하기 어려워 재사용성이 낮다.
- 기존 mock 데이터 생성기는 컨텍스트(예: 한국 금융 도메인, 일본 뉴스 메타데이터)를 반영하지 못한다.
- 메모리 제한 때문에 대용량(예: 수백만 행) 데이터셋을 한 번에 생성하기 어렵다.
- 출력 포맷이 분석 도구·AI 에이전트가 그대로 소비하기 어려운 경우가 많다.

### 2.3 Opportunity

VDG Agent를 도입하면 다음과 같은 가치를 얻을 수 있다.

- 데이터 분석가가 SQL/모델 테스트용 데이터를 즉시 확보할 수 있다.
- AI 에이전트 개발자가 다양한 시나리오의 입력 데이터를 자동으로 생성하여 회귀 테스트를 수행할 수 있다.
- 시스템 개발자가 부하/스케일 테스트용 대용량 데이터를 안전하게 만들 수 있다.
- 컨텍스트 기반 데이터 생성으로, 실 데이터와 유사한 패턴을 가진 데이터셋을 재현 가능하게 확보할 수 있다.

---

## 3. Problem Statement

핵심 문제는 다음과 같다.

> **대규모이면서 컨텍스트에 맞게 커스터마이즈된 테스트 데이터를 즉석에서 생성할 수 있는 표준화된 수단이 없다.**

이 문제는 다음과 같은 영향을 만든다.

- 분석가·개발자가 mock 데이터 작성에 시간을 낭비한다.
- 테스트 커버리지가 데이터 다양성 부족으로 인해 낮아진다.
- AI 에이전트 평가가 일관된 입력 셋 없이 진행되어 재현성이 떨어진다.
- 대용량 데이터를 다루는 테스트가 사실상 불가능하다.

---

## 4. Goals and Non-Goals

### 4.1 Goals

| ID | Goal | Description | Success Indicator |
|---|---|---|---|
| G-001 | 명세 기반 데이터 생성 | 사용자가 입력한 컬럼·행·컨텍스트 명세에 정확히 부합하는 가상 데이터를 생성한다. | 입력 스키마 대비 출력 데이터 일치율 100% |
| G-002 | 무제한 규모 지원 | 이론상 무제한 행/열 규모를 지원한다. | 1,000만 행 이상 단일 작업이 메모리 초과 없이 완료 |
| G-003 | 컨텍스트 반영 생성 | 도메인·언어·상황 컨텍스트를 반영한 현실적 데이터를 생성한다. | 도메인 전문가 리뷰에서 "현실적"이라고 평가되는 비율 80% 이상 |
| G-004 | 표준 출력 포맷 | 다른 AI 에이전트·분석 도구가 즉시 파싱 가능한 표준 포맷으로 출력한다. | Markdown / CSV 출력이 파싱 오류 없이 처리 |
| G-005 | 재현 가능성 | 동일 입력 + 시드 조합에 대해 동일한 출력을 보장한다. | 동일 시드 재실행 시 출력 해시 일치 |

### 4.2 Non-Goals

| ID | Non-Goal | Reason |
|---|---|---|
| NG-001 | 데이터베이스 직접 삽입(Insert) 기능 | VDG는 데이터 생성기에 집중하며 DB Write는 별도 도구의 책임이다. |
| NG-002 | 완전 자동화 ETL 파이프라인 | 데이터 추출/변환/로드는 전용 ETL 시스템의 범위이다. |
| NG-003 | 실제 운영 데이터의 추출·익명화 | 운영 데이터 다운로드는 보안·컴플라이언스 영역이며 VDG의 범위가 아니다. |
| NG-004 | BI 대시보드 또는 분석 결과 시각화 | VDG는 데이터 출력까지만 책임지며 분석/시각화는 후속 도구가 담당한다. |
| NG-005 | 데이터 품질 모니터링/거버넌스 | 운영 데이터의 품질 거버넌스는 별도 영역이다. |

---

## 5. Target Users and Stakeholders

### 5.1 Target Users

| User Type | Description | Main Needs | Pain Points |
|---|---|---|---|
| Data Analyst | SQL/분석 모델을 작성·검증하는 분석가 | 다양한 분포·도메인의 테스트 데이터 | 수작업 mock 데이터의 비효율, 도메인 부적합 |
| AI Agent (자동화 소비자) | VDG의 출력을 입력으로 받는 다른 AI 에이전트 | 파싱 가능한 표준 포맷 | 비정형 출력으로 인한 파이프라인 단절 |
| System Developer | 시스템·파이프라인 부하 테스트 담당 개발자 | 대규모 가상 데이터, 재현성 | 메모리 한계, 시드 부재로 재현 불가 |

### 5.2 Stakeholders

| Stakeholder | Role | Interest / Concern |
|---|---|---|
| 데이터 플랫폼 팀 | VDG 운영·유지보수 | 안정성, 확장성, 운영 비용 |
| 보안·컴플라이언스 팀 | 데이터 사용 정책 검토 | 실 데이터 비포함, 가상 데이터 명시 |
| AI 전략 팀 | AI 에이전트 평가 표준화 | 일관된 테스트 입력, 평가 재현성 |
| QA 팀 | 회귀 테스트 자동화 | 대량·반복 데이터 생성, CI 통합 가능성 |

---

## 6. User Pain Points

| ID | Pain Point | Current Impact | Desired Improvement |
|---|---|---|---|
| P-001 | 대용량 mock 데이터를 손으로 만들기 어렵다. | 수 시간 ~ 며칠 소요 | 명세 입력 → 즉시 생성 |
| P-002 | 도메인 컨텍스트를 반영한 mock 데이터가 없다. | 비현실적 테스트, 결함 누락 | 컨텍스트 기반 자연어 묘사로 생성 |
| P-003 | 출력 포맷이 다양해 파이프라인 통합이 어렵다. | 수동 변환 작업 발생 | Markdown / CSV 표준 출력 |
| P-004 | 메모리 제한으로 대규모 생성이 실패한다. | 분할 수행, 작업 복잡도 증가 | 스트리밍 기반 무제한 생성 |
| P-005 | 시드 부재로 테스트 재현이 어렵다. | 결함 재현 불가, 디버깅 비용 증가 | 시드 기반 결정론적 생성 |

---

## 7. User Scenarios

> 자세한 시나리오는 `vdg-agent-user-scenarios.md` 참고. 본 절에서는 핵심 흐름 3개만 요약한다.

### Scenario 1: 분석가의 SQL 모델 테스트 데이터 확보

**User:** 데이터 분석가
**Situation:** 신규 매출 분석 SQL을 작성했으나 실 데이터를 사용할 수 없다.
**User Goal:** 매출, 고객, 상품 정보를 가진 10만 행짜리 테스트 데이터를 빠르게 확보한다.
**Expected Flow:**
1. 분석가가 VDG에 컬럼 6개·행 10만·"한국 리테일 매출" 컨텍스트를 입력한다.
2. VDG가 미리보기 20행을 생성·표시한다.
3. 분석가가 확인 후 본 생성을 승인한다.
4. VDG가 CSV 파일을 출력한다.

**Expected Result:** 분석가가 즉시 SQL 모델 검증에 사용할 수 있는 CSV 파일을 받는다.

### Scenario 2: AI 에이전트가 평가용 데이터를 자동 호출

**User:** 평가 자동화 AI 에이전트
**Situation:** 다른 AI 에이전트의 회귀 평가를 위해 입력 데이터를 매번 생성해야 한다.
**User Goal:** 결정론적이고 일관된 평가 입력 셋을 시드 기반으로 확보한다.
**Expected Flow:**
1. 평가 에이전트가 동일 시드와 명세를 VDG에 전달한다.
2. VDG가 Markdown 표 형식으로 데이터를 반환한다.
3. 평가 에이전트가 결과를 파싱하여 평가 파이프라인에 투입한다.

**Expected Result:** 동일 시드에 대해 항상 동일한 데이터셋이 생성된다.

### Scenario 3: 개발자의 대용량 부하 테스트 데이터 생성

**User:** 시스템 개발자
**Situation:** 신규 파이프라인의 부하 테스트를 위해 1,000만 행 데이터가 필요하다.
**User Goal:** 메모리 제한 없이 대용량 데이터를 안전하게 생성한다.
**Expected Flow:**
1. 개발자가 컬럼 정의와 1,000만 행 명세를 입력한다.
2. VDG가 chunk_size 단위로 청크를 스트리밍 생성하고 단일 CSV 파일에 순차 append한다. 청크마다 체크포인트를 기록한다.
3. 개발자가 단일 CSV 파일을 수신한다. 중단 시 `vdg resume`으로 정확한 위치에서 이어 생성 가능하다.

**Expected Result:** 메모리 초과 없이 1,000만 행 데이터셋을 확보한다.

---

## 8. Functional Requirements

| ID | Requirement | Description | Priority | Phase | Acceptance Criteria |
|---|---|---|---|---|---|
| FR-001 | 사용자 입력 인터페이스 | 목적, 용도, 컬럼 수, 컬럼 정의, 데이터 컨텍스트, 총 행 수를 입력으로 받는다. | High | MVP | 6개 필수 입력 항목이 모두 검증·수용된다. |
| FR-002 | 컬럼 스키마 파서 | 컬럼 이름, 데이터 타입, 제약 조건, 분포 정보, 예시 값을 해석한다. 지원 타입: 기본 7종(integer, float, string, datetime, date, boolean, categorical) + 확장 3종(faker, month_key, conditional_numeric). | High | MVP | 사용자 입력 스키마가 정상 파싱되고 미지원 타입은 명확한 오류 반환 |
| FR-003 | 컨텍스트 인지 데이터 생성 | 자연어 컨텍스트(도메인·언어·상황)를 반영한 값을 생성한다. | High | MVP | 컨텍스트 키워드가 결과 데이터에 반영되었음을 샘플 리뷰로 확인 |
| FR-004 | 스트리밍 기반 대용량 생성 | 메모리 한계에 영향 없이 무제한 행 생성을 지원한다. | High | MVP | 1,000만 행 생성 시 RAM 사용량 1GB 이하 유지 |
| FR-005 | 다중 출력 포맷 지원 | Markdown 표와 CSV 포맷을 지원한다. | High | MVP | 두 포맷 모두 표준 파서로 오류 없이 읽힘 |
| FR-006 | 메타데이터 헤더 출력 | 생성 일시, 입력 파라미터, 시드, 행 수를 헤더로 첨부한다. | High | MVP | 모든 출력 파일 상단/별도 파일에 메타데이터 포함 |
| FR-007 | 입력 검증 및 오류 메시지 | 누락·모순된 입력에 대해 명확한 오류를 반환한다. | High | MVP | 누락 필드 시 어떤 필드가 부족한지 안내됨 |
| FR-008 | 시드 기반 재현 생성 | 동일 입력+시드 조합에 동일 데이터를 생성한다. | High | MVP | 동일 시드 두 번 실행 시 출력 해시 일치 |
| FR-009 | 미리보기(샘플) 모드 | 본 생성 전 소량(예: 20행)의 미리보기를 제공한다. | High | MVP | 미리보기 모드가 본 생성 없이 빠르게 반환 |
| FR-010 | 데이터 일관성 보장 | 참조 무결성, 분포, 카디널리티 등의 제약을 유지한다. `references` 필드를 가진 child 컬럼은 parent의 선언된 유효 도메인(distribution에서 확률 > 0인 카테고리, 또는 전체 categories) 내의 값만 생성한다. 한계: 선언 기준 도메인 제한이며 런타임 실제 생성 빈도 기준이 아님. | Medium | MVP | 스키마 레벨 참조 검증 통과 + child 생성 값이 parent 선언 유효 도메인 내에 존재 |
| FR-011 | 스트리밍 생성 및 체크포인트 재개 | 대용량 데이터 생성 시 chunk_size 단위로 청크를 스트리밍 생성하고 단일 파일에 순차 append한다. 청크별 체크포인트로 중단 후 정확한 위치에서 재개를 지원한다. | Medium | Phase 2 | chunk_size 단위 스트리밍 생성 + 단일 파일 append + 체크포인트 기반 재개 동작 확인 |
| FR-012 | 다국어 컨텍스트 지원 | 한국어/영어/일본어 등 다국어 컨텍스트에 따라 값 생성 | Medium | Phase 2 | 지정 언어 외 문자가 데이터에 섞이지 않음 |
| FR-013 | 생성 로그 출력 | 생성 과정의 진행률·이벤트 로그 출력 | Medium | Phase 2 | 진행률·완료/오류 이벤트가 로그에 기록됨 |
| FR-014 | 명세 저장·재호출 | 자주 쓰는 입력 명세를 프리셋으로 저장·재호출 | Low | Future | 프리셋 저장/호출 동작 |
| FR-015 | 외부 분포/룰셋 import | 사용자 정의 분포·룰셋 파일을 import하여 적용 | Low | Future | 외부 룰셋 파일 적용 후 분포 검증 통과 |

### Priority Definition

| Priority | Meaning |
|---|---|
| High | 첫 버전에 반드시 포함되어야 함 |
| Medium | 중요하나 단계적으로 포함 가능 |
| Low | 향후 개선 항목 |

---

## 9. Non-Functional Requirements

| ID | Category | Requirement | Priority | Acceptance Criteria |
|---|---|---|---|---|
| NFR-001 | Usability | 비기술 사용자도 명세 입력이 가능하도록 양식을 제공한다. | High | 양식 기반 입력 시 추가 안내 없이 70% 이상 성공 |
| NFR-002 | Performance | 10만 행 기준 60초 이내 생성 | High | 표준 환경에서 평균 60초 이하 |
| NFR-003 | Scalability | 메모리 사용량은 행 수에 선형이 아닌 상수에 가깝게 유지 | High | 100만/1,000만 행에서 RAM 사용량 1GB 이하 |
| NFR-004 | Reliability | 생성 중 오류 발생 시 부분 결과 보존 및 재시작 지원 | Medium | 중단 후 재시작 시 누락 없이 이어쓰기 가능 |
| NFR-005 | Security | 운영 데이터 또는 PII를 학습/저장하지 않는다. | High | 정책 검토 결과 PII 미저장 확인 |
| NFR-006 | Maintainability | 입력 스키마/출력 포맷을 모듈로 분리하여 확장 가능하게 한다. | Medium | 신규 포맷 추가 시 핵심 코어 변경 없이 플러그인 추가 가능 |
| NFR-007 | Compatibility | Markdown / CSV 출력이 표준 파서(Pandas, Polars 등)에서 무손실 파싱 | High | 파싱 단위 테스트 통과 |
| NFR-008 | Observability | 진행률·실행시간·오류율 로그를 표준 형식으로 노출 | Medium | 구조화 로그(JSON) 출력 |

---

## 10. Data Requirements

| ID | Data | Description | Source | Required / Optional | Notes |
|---|---|---|---|---|---|
| DR-001 | Purpose | 데이터 사용 목적(예: SQL 테스트, AI 평가) | 사용자 입력 | Required | 자연어 허용 |
| DR-002 | Usage | 데이터 활용 시나리오 | 사용자 입력 | Required | 자연어 허용 |
| DR-003 | Column Count | 컬럼 수 | 사용자 입력 | Required | 정수, 1 이상 |
| DR-004 | Column Definitions | 컬럼명/타입/제약/예시 | 사용자 입력 | Required | 구조화 형식(JSON·YAML·표) |
| DR-005 | Data Context | 도메인·언어·상황 컨텍스트 | 사용자 입력 | Required | 자연어 허용 |
| DR-006 | Row Count | 총 행 수 | 사용자 입력 | Required | 정수, 1 이상 |
| DR-007 | Seed | 재현용 난수 시드 | 사용자 입력 | Optional | 미지정 시 자동 생성 + 로그에 기록 |
| DR-008 | Distribution / Rules | 분포·룰셋 명세 | 사용자 입력 | Optional | Phase 2 |
| DR-009 | Output Format | 출력 포맷(Markdown/CSV) | 사용자 입력 | Required | 기본값 CSV |
| DR-010 | Chunk Size | 파일 분할 단위 | 사용자 입력 | Optional | Phase 2 |

### 10.1 Data Quality Considerations

- 컬럼 타입과 값 범위의 일관성 유지
- 결측치(Null) 비율을 사용자 명세대로 정확히 반영
- 카테고리 컬럼의 카디널리티 명세 준수
- 시계열 컬럼의 시간 순서·간격 일관성 보장

### 10.2 Data Security and Privacy Considerations

- 입력 컨텍스트에 실 인명·이메일·전화번호 등 실제 PII가 들어와도 그대로 출력하지 않는다.
- 출력 데이터는 항상 "가상 데이터(Synthetic)" 라벨링한다.
- 출력 메타데이터에 입력 컨텍스트 원문을 저장할지 여부를 사용자 옵션으로 둔다.

---

## 11. UX / UI Requirements

| ID | Requirement | Description | Priority |
|---|---|---|---|
| UX-001 | 표준 입력 양식 제공 | 6개 필수 입력 항목을 위한 양식(Markdown/JSON 템플릿)을 제공한다. | High |
| UX-002 | 미리보기 우선 흐름 | 본 생성 전 사용자 확인을 위한 미리보기를 기본 제공한다. | High |
| UX-003 | 오류 메시지 명확성 | 어떤 필드가 누락·오류인지 한 줄로 안내한다. | High |
| UX-004 | 진행률 표시 | 대용량 생성 시 진행률·예상 완료 시간을 표시한다. | Medium |
| UX-005 | 메타데이터 요약 출력 | 생성 완료 후 메타데이터(시드, 행 수, 소요 시간) 요약 반환 | Medium |

### 11.1 User Experience Principles

- 사용자가 입력해야 할 항목이 항상 명확하다.
- 본 생성 전에 결과의 형태를 미리 확인할 수 있다.
- 결과 파일을 받자마자 다른 도구·AI 에이전트에 그대로 투입할 수 있다.
- 오류는 한 번에 한 가지 원인을 지목한다.

---

## 12. Workflow

```text
Step 1. 사용자가 명세 입력(목적·용도·컬럼·컨텍스트·행 수·시드 옵션)
        ↓
Step 2. VDG가 입력 검증 및 스키마 확정
        ↓
Step 3. 미리보기 샘플 생성(20행) → 사용자 확인
        ↓
Step 4. 본 생성 (스트리밍/청크 단위)
        ↓
Step 5. 출력 파일 작성 (Markdown / CSV, 필요 시 분할)
        ↓
Step 6. 메타데이터 요약 반환 (시드, 행 수, 소요 시간)
```

### 12.1 Detailed Workflow

| Step | Actor | Action | System Response | Output |
|---|---|---|---|---|
| 1 | 사용자 | 입력 양식 제출 | 입력 수신 | - |
| 2 | VDG | 입력 검증 | 누락/오류 안내 또는 통과 | 검증 결과 |
| 3 | VDG | 미리보기 생성 | 20행 미리보기 반환 | 미리보기 데이터 |
| 4 | 사용자 | 미리보기 확인 후 본 생성 승인 | 본 생성 시작 | - |
| 5 | VDG | chunk_size 단위로 스트리밍 생성 + 단일 파일에 append | 진행률 로그 출력 | 단일 CSV 파일 (청크 단위 append) |
| 6 | VDG | 최종 산출물 패키징 | 메타데이터 헤더 첨부 | Markdown / CSV 파일 |
| 7 | 사용자 | 산출물 수령 및 검증 | - | 분석/평가/테스트 입력 |

---

## 13. System / Architecture Considerations

### 13.1 System Components

| Component | Role | Notes |
|---|---|---|
| Input Validator | 입력 검증/스키마 확정 | FR-007 |
| Schema Parser | 컬럼 정의 해석 | FR-002 |
| Context Engine | 컨텍스트 인지 값 생성 (LLM 또는 룰 기반) | FR-003 |
| Streaming Generator | 청크 단위 데이터 생성 | FR-004, NFR-003 |
| Output Formatter | Markdown/CSV 직렬화 | FR-005 |
| Metadata Recorder | 메타데이터 작성/저장 | FR-006 |
| Seed Manager | 시드 관리/재현 | FR-008 |
| Preview Service | 미리보기 생성 | FR-009 |
| Logger | 진행률/이벤트 로깅 | FR-013, NFR-008 |

### 13.2 Integration Points

| System | Integration Purpose | Input | Output | Notes |
|---|---|---|---|---|
| 분석 도구 (Pandas/Polars/Spark) | 출력 데이터 소비 | CSV | DataFrame | NFR-007 |
| 다른 AI 에이전트 | 평가/회귀 테스트 입력 | Markdown 표 | 파싱된 구조체 | FR-005 |
| 파일 시스템 / 오브젝트 스토리지 | 산출물 저장 | 파일 | 경로/URI | FR-011 |
| LLM 백엔드 | 컨텍스트 기반 값 생성 | 프롬프트 | 생성 값 | 가정 A-002 참조 |

### 13.3 Technical Constraints

- 메모리에 전체 데이터셋을 적재하지 않고 **스트리밍(generator 패턴)**으로 처리해야 한다.
- 대용량 생성 시 **재시작 가능(resume-able)** 설계가 권장된다.
- LLM 호출 비용·지연을 최소화하기 위해 **컨텍스트 캐싱 및 룰 기반 생성 병행**이 필요하다.

---

## 14. Security and Access Control Considerations

| ID | Area | Requirement | Notes |
|---|---|---|---|
| SEC-001 | Access Control | VDG 호출은 사내 인증을 통과한 사용자/서비스만 가능 | 사내 SSO 연동 가정 |
| SEC-002 | Data Protection | 입력 컨텍스트에 실 PII가 포함되면 마스킹 또는 거부 | NFR-005 |
| SEC-003 | Output Labeling | 모든 산출물에 "Synthetic Data" 라벨 부착 | 메타데이터 헤더 |
| SEC-004 | Audit / Logging | 생성 이력(요청자, 시점, 행 수, 시드)을 감사 로그에 보관 | 보안팀 요구 |
| SEC-005 | Secret Handling | LLM API 키 등 시크릿은 환경 변수/Secrets Manager로 관리 | 운영 표준 |

---

## 15. Success Metrics

| ID | Metric | Description | Target | Measurement Method |
|---|---|---|---|---|
| KPI-001 | 생성 정확성 | 입력 스키마와 출력 데이터의 일치율 | 100% | 자동 스키마 검증 |
| KPI-002 | 대용량 성공률 | 1,000만 행 생성 작업 성공률 | ≥ 99% | 작업 로그 집계 |
| KPI-003 | 평균 생성 속도 | 10만 행 기준 평균 소요 시간 | ≤ 60초 | 실행 로그 |
| KPI-004 | 컨텍스트 만족도 | 컨텍스트 반영 품질에 대한 사용자 평가 | 평균 4/5 이상 | 사용자 설문 |
| KPI-005 | 재현성 | 동일 시드 + 입력 조합의 출력 해시 일치율 | 100% | 자동 회귀 테스트 |
| KPI-006 | 메모리 효율 | 1,000만 행 생성 시 최대 RAM 사용량 | ≤ 1GB | 리소스 모니터링 |

---

## 16. Risks and Mitigation

| ID | Risk | Impact | Probability | Mitigation |
|---|---|---|---|---|
| R-001 | LLM 기반 생성 비용 과다 | High | Medium | 룰 기반 생성과 LLM 혼용, 캐싱 도입 |
| R-002 | 대용량 생성 시 디스크 한계 | High | Medium | 청크 분할 + 외부 스토리지 옵션 |
| R-003 | 컨텍스트 해석 모호성 | Medium | High | 미리보기 단계에서 사용자 확인 필수화 |
| R-004 | 동일 시드 재현 실패 | High | Low | 결정론적 RNG 사용, 시드 관리자 분리 |
| R-005 | 실 PII 유입 | High | Low | 입력 필터링 + 출력 라벨링 |
| R-006 | 출력 포맷 호환성 문제 | Medium | Medium | 표준 파서(Pandas/Polars) 회귀 테스트 |

---

## 17. Assumptions

| ID | Assumption | Reason | Validation Method |
|---|---|---|---|
| A-001 | 사용자는 컬럼 정의를 구조화 형식(JSON/YAML/표)으로 제공할 수 있다. | 안정적 파싱을 위해 필요 | 입력 양식 가이드 제공 후 사용성 테스트 |
| A-002 | 컨텍스트 기반 생성에 LLM(예: Claude)을 활용할 수 있다. | 자연어 컨텍스트 해석에 필요 | PoC로 정확도/비용 평가 |
| A-003 | 산출물은 사내 파일 시스템 또는 오브젝트 스토리지에 저장된다. | 일반적인 사내 환경 | 운영팀 확인 |
| A-004 | 사용자는 양식 기반 입력에 익숙하다. | UX-001 전제 | 사용성 평가 |
| A-005 | 운영 데이터 사용은 본 시스템 범위 밖이다. | NG-003에 부합 | 정책 문서화 |
| A-006 | 미리보기는 항상 본 생성 전에 수행된다. | 비용·오류 최소화 | 워크플로 강제 |

---

## 18. Milestones

| Phase | Description | Target Date | Deliverables |
|---|---|---|---|
| Phase 1 | 요구사항 정의 (본 PRD) | T+0 | 본 문서 5종 |
| Phase 2 | MVP 프로토타입 | T+4주 | FR-001~009 구현, 룰 기반 생성 우선 |
| Phase 3 | 컨텍스트 인지 강화 | T+8주 | LLM 연계, 다국어 컨텍스트, 미리보기 강화 |
| Phase 4 | 대용량/스트리밍 강화 | T+12주 | 청크 분할(FR-011), 재시작, 모니터링 |
| Phase 5 | 내부 파일럿 | T+14주 | 분석/AI/개발 팀 대상 시범 운영 |

---

## 19. Open Questions

| ID | Question | Owner | Status | Notes |
|---|---|---|---|---|
| Q-001 | LLM 백엔드를 사내 공용 게이트웨이로 통합할 것인가, 직접 호출할 것인가? | 플랫폼 팀 | Open | A-002와 연결 |
| Q-002 | 산출물 보관 기간/삭제 정책은? | 보안·플랫폼 | Open | 감사 로그(SEC-004)와 연결 |
| Q-003 | 사용자 인증 방식은 사내 SSO만 허용하는가? | 보안 | Open | SEC-001 |
| Q-004 | 미리보기·본 생성 간 시드 동기화 정책은? | 코어 팀 | **Resolved** | 옵션 A 채택. 동일 시드 → preview 행 == generate 첫 N행. `tests/unit/test_generator.py::TestPreviewSeedSync` 회귀 테스트 2종 통과 (2026-07-08). 단, `counts` 모드 컬럼 포함 시 row_count 의존 사전 셔플로 비동기 가능 — 해당 모드 미리보기 미지원 명시 필요. |
| Q-005 | 컨텍스트 입력의 최대 길이는 어떻게 제한하는가? | UX 팀 | **Resolved** | 5000자로 확정. `schemas/input_spec.py` `max_length=5000` 기준으로 공식화 (2026-07-08). |

---

## 20. Appendix

### 20.1 Glossary

| Term | Definition |
|---|---|
| Mock Data / Synthetic Data | 실 데이터를 대체하기 위한 가상 데이터 |
| Streaming Generation | 메모리 전체 적재 없이 청크 단위로 출력하는 생성 방식 |
| Seed | 난수 생성 시 재현성을 위해 사용하는 초기값 |
| Context Engine | 도메인/언어/상황 정보를 반영해 값을 만드는 컴포넌트 |
| Preview | 본 생성 전, 결과 형태 확인용 소량 샘플 |

### 20.2 References

- `agents/prd-builder-agent.md` (본 산출물의 작성 기준 에이전트 정의서)
- `templates/prd-template.md`
- `templates/user-scenario-template.md`
- `templates/validation-checklist-template.md`

### 20.3 Additional Notes

- 본 PRD는 v0.1(Initial draft)이다. 이후 스테이크홀더 리뷰 단계(v0.2)에서 R-001, Q-001~Q-005를 우선 확정한다.
