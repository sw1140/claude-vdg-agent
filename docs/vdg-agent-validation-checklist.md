# PRD Validation Checklist: Virtual Data Generator Agent (VDG Agent)

본 체크리스트는 `vdg-agent-prd.md`와 보조 문서가 **완전성·명확성·실행 가능성·검토 준비도** 기준을 충족하는지 검증한다.

스테이크홀더(데이터 분석가 / AI 전략 / 플랫폼 / 보안)는 본 체크리스트를 통해 PRD의 품질을 합의 가능한 형태로 평가한다.

---

## 1. Problem Definition

- [x] 핵심 비즈니스 문제가 명확히 기술되어 있다. (PRD §3)
- [x] 현재 페인 포인트가 식별되어 있다. (PRD §2.2, §6)
- [x] 문제의 비즈니스 영향이 설명되어 있다. (PRD §3 "이 문제는 다음과 같은 영향을 만든다")
- [x] 개선의 방향(기대 결과)이 명확하다. (PRD §2.3)
- [x] 문제 진술이 한 문장으로 요약 가능하다. (PRD §3 인용 블록)

---

## 2. User Definition

- [x] 타깃 사용자가 명확히 정의되어 있다. (Data Analyst / AI Agent / System Developer — PRD §5.1)
- [x] 주요 스테이크홀더가 식별되어 있다. (데이터 플랫폼 / 보안 / AI 전략 / QA — PRD §5.2)
- [x] 사용자 니즈가 기술되어 있다. (PRD §5.1 Main Needs 컬럼)
- [x] 사용자 페인 포인트가 문서화되어 있다. (PRD §6, P-001 ~ P-005)
- [x] 사용자 시나리오가 포함되어 있다. (`vdg-agent-user-scenarios.md` SC-001 ~ SC-007)

---

## 3. Goals and Scope

- [x] 제품 목표가 명확하다. (PRD §4.1 G-001 ~ G-005)
- [x] 목표가 비즈니스 문제와 연결된다. (G-001~G-004가 §3 문제와 1:1 대응)
- [x] Non-goal이 정의되어 있다. (PRD §4.2 NG-001 ~ NG-005)
- [x] 인스코프 ↔ 아웃스코프가 분리되어 있다.
- [x] 첫 버전(MVP) 범위가 현실적이다. (FR-001 ~ FR-010이 MVP, FR-011~ 이후로 분리)

---

## 4. Functional Requirements

- [x] 모든 기능 요구사항에 고유 ID가 부여되어 있다. (FR-001 ~ FR-015)
- [x] 각 요구사항이 명확히 기술되어 있다.
- [x] 각 요구사항에 우선순위가 있다. (High / Medium / Low)
- [x] 각 요구사항에 수용 기준(Acceptance Criteria)이 있다.
- [x] 요구사항이 구현 작업으로 변환 가능하다. (Requirements Checklist로 1:1 매핑됨)
- [x] 중복 요구사항이 없다.
- [x] 요구사항이 모호하지 않다.

---

## 5. Non-Functional Requirements

- [x] 사용성(Usability) 요구사항이 포함되어 있다. (NFR-001)
- [x] 성능(Performance) 요구사항이 포함되어 있다. (NFR-002)
- [x] 보안(Security) 요구사항이 포함되어 있다. (NFR-005)
- [x] 신뢰성(Reliability) 요구사항이 포함되어 있다. (NFR-004)
- [x] 유지보수성(Maintainability) 요구사항이 포함되어 있다. (NFR-006)
- [x] 호환성(Compatibility) / 관측성(Observability) 요구사항이 포함되어 있다. (NFR-007, NFR-008)
- [x] 확장성(Scalability) 요구사항이 포함되어 있다. (NFR-003)

---

## 6. Data Requirements

- [x] 필요한 데이터 입력이 모두 목록화되어 있다. (DR-001 ~ DR-010)
- [x] 데이터 출력(포맷·메타데이터)이 명세되어 있다. (FR-005, FR-006)
- [x] 데이터 품질 고려사항이 포함되어 있다. (PRD §10.1)
- [x] 데이터 보안/프라이버시 고려사항이 포함되어 있다. (PRD §10.2, NFR-005, SEC-002)
- [x] 운영 데이터를 사용하지 않음이 명시되어 있다. (NG-003, A-005)
- [x] 시드(재현성) 정책이 포함되어 있다. (FR-008, DR-007)
- [N/A] 데이터 소유권 — VDG는 가상 데이터만 생성하므로 운영 데이터 소유권 이슈 없음.

---

## 7. UX / UI Requirements

- [x] 주요 사용자 상호작용 흐름이 기술되어 있다. (PRD §12 Workflow, §12.1)
- [x] 입력 양식·미리보기·오류 메시지의 UX 원칙이 정의되어 있다. (PRD §11.1, UX-001 ~ UX-005)
- [x] 오류 처리·예외 상태가 시나리오에 포함되어 있다. (User Scenarios의 Exception Cases)
- [x] 비기술 사용자도 사용 가능한 흐름이 고려되어 있다. (NFR-001, UX-001)
- [x] 출력 포맷이 명확하고 검토 가능하다. (Markdown / CSV)

---

## 8. Workflow and System Considerations

- [x] 메인 워크플로가 단계별로 문서화되어 있다. (PRD §12, §12.1)
- [x] 필요한 시스템 컴포넌트가 식별되어 있다. (PRD §13.1)
- [x] 통합 지점(Integration points)이 목록화되어 있다. (PRD §13.2)
- [x] 기술적 제약사항이 명시되어 있다. (PRD §13.3, 스트리밍, 재시작, 캐싱)
- [x] 수동 단계와 자동 단계가 구분되어 있다. (워크플로 표에서 Actor=사용자/VDG 구분)

---

## 9. Success Metrics

- [x] 성공 지표가 측정 가능하다. (KPI-001 ~ KPI-006)
- [x] KPI가 비즈니스 목표와 연결된다. (KPI ↔ Goal 매핑은 §15 표 + §4.1 참조)
- [x] 목표값이 정의되어 있다. (모든 KPI에 Target 컬럼 존재)
- [x] 측정 방법이 기술되어 있다. (모든 KPI에 Measurement Method 컬럼 존재)
- [x] 파일럿 성공 기준이 포함되어 있다. (Phase 5 — Milestones)

---

## 10. Risks and Assumptions

- [x] 주요 리스크가 식별되어 있다. (R-001 ~ R-006)
- [x] 리스크의 영향(Impact)·확률(Probability)이 기술되어 있다.
- [x] 완화 계획(Mitigation)이 포함되어 있다.
- [x] 가정이 확정 사실과 분리되어 있다. (PRD §17, A-001 ~ A-006)
- [x] 미해결 질문이 명시적으로 목록화되어 있다. (PRD §19, Q-001 ~ Q-005)

---

## 11. Implementation Readiness

- [x] 요구사항이 구현 작업으로 분해 가능하다. (Requirements Checklist 참조)
- [x] 우선순위가 명확하다. (High / Medium / Low + MVP / Phase 2 / Future)
- [x] 의존성이 식별되어 있다. (LLM 백엔드, 스토리지, 인증 — §13.2, §17)
- [x] 마일스톤이 정의되어 있다. (PRD §18, Phase 1 ~ Phase 5)
- [x] 검증 기준이 명확하다. (각 FR/NFR의 Acceptance Criteria + KPI)
- [x] 문서가 스테이크홀더 검토 가능 상태이다.

---

## 12. Cross-Document Consistency

| Cross-Check | 검증 항목 | 상태 |
|---|---|---|
| PRD ↔ User Scenarios | 각 시나리오가 FR/NFR과 연결되어 있다 (`user-scenarios.md` §6 매핑 표) | [x] |
| PRD ↔ Requirements Checklist | 모든 FR/NFR/DR/UX/SEC/KPI ID가 체크리스트에 존재 | [x] |
| PRD ↔ Implementation Notes | 시스템 컴포넌트(§13.1)가 구현 노트의 컴포넌트와 일치 | [x] |
| 가정(A-xxx) ↔ 미해결 질문(Q-xxx) | A-002와 Q-001이 연결됨 | [x] |
| 리스크(R-xxx) ↔ 완화 항목 | 모든 리스크에 mitigation 매핑됨 | [x] |
| Non-Goals ↔ Goals | 중복 없음 | [x] |

---

## 13. Final Review

| Review Item | Status | Reviewer | Notes |
|---|---|---|---|
| Problem definition reviewed | Not Started / In Progress / Done | 데이터 플랫폼 팀 | |
| User scenarios reviewed | Not Started / In Progress / Done | 분석 / AI / 개발 대표 | |
| Functional requirements reviewed | Not Started / In Progress / Done | 코어 개발 팀 | |
| Non-functional requirements reviewed | Not Started / In Progress / Done | 플랫폼 / 보안 | |
| Risks reviewed | Not Started / In Progress / Done | PM / 보안 | |
| Open questions reviewed | Not Started / In Progress / Done | PM | Q-001 ~ Q-005 |
| Ready for implementation planning | Yes / No | 코어 팀 | |

---

## 14. Validation Summary

본 PRD는 다음 기준에서 검증을 통과한다.

- [x] 문제·사용자·목표·범위가 명확히 분리되어 있다.
- [x] 요구사항이 ID 기반으로 추적 가능하다.
- [x] 측정 가능한 성공 지표가 정의되어 있다.
- [x] 리스크와 가정이 명시적으로 분리되어 있다.
- [x] 미해결 질문이 별도로 관리된다.
- [x] MVP 범위가 첫 버전에 구축 가능한 규모이다.
- [x] 보조 문서(시나리오 / 요구사항 체크리스트 / 구현 노트)가 일관되게 작성되어 있다.

다음 항목은 스테이크홀더 검토 단계에서 우선 확정이 필요하다.

- [ ] Q-001: LLM 백엔드 통합 방식
- [ ] Q-002: 산출물 보관/삭제 정책
- [ ] Q-003: 인증 방식 (SSO 단독 여부)
- [ ] Q-004: 미리보기 ↔ 본 생성 시드 동기화 정책
- [ ] Q-005: 컨텍스트 입력 길이 상한
