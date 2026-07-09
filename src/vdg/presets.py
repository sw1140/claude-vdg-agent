"""Hard-coded business scenario presets for VDG Agent.

Each preset is a workspace dict that is fully compatible with
``_apply_bulk_import()`` in ``app.py``.  Column state dicts follow the
``_restore_col()`` / ``_serialize_col()`` contract, so pressing
[템플릿 적용] populates every UI form field automatically.

Format contract
---------------
meta     : {purpose, usage, data_context, row_count, output_format, seed}
columns  : list of column-state dicts recognised by _restore_col()
  categorical       → cat_mode + cat_text
  conditional_numeric → depends_on + conditions_text
                        (pipe-separated "카테고리:min~max" format parsed by
                         parse_conditions_text() in bulk_import.py)
"""

from __future__ import annotations

from typing import Any

# ---------------------------------------------------------------------------
# Preset registry
# ---------------------------------------------------------------------------

PRESETS: dict[str, dict[str, Any]] = {

    # ── A통신사 B2B 표준 고객 (기업규모별 종속성 반영) ──────────────────────
    "A통신사 B2B 표준 고객 (기업규모별 종속성 반영)": {
        "meta": {
            "purpose": (
                "A통신사 B2B 고객 분석용 합성 데이터셋 — "
                "기업 규모에 따른 통신 이용 패턴 시뮬레이션"
            ),
            "usage": (
                "기업 규모별 매출·통신비·ARPU 집계 SQL 쿼리 검증, "
                "BI 대시보드 프로토타이핑, ML 피처 엔지니어링 파이프라인 단위 테스트"
            ),
            "data_context": (
                "국내 B2B 법인 고객(대기업·중견기업·중기업·소기업·소상공인)의 "
                "임직원 수, 연간 매출액, 연간 통신 비용, 고객 총 ARPU, 활성 서비스 건수. "
                "매출·비용 단위: 천원 / ARPU 단위: 원. "
                "기업 규모별 현실적인 상한·하한 범위를 조건부(conditional_numeric)로 반영."
            ),
            "row_count": 10000,
            "output_format": "csv",
            "seed": "",
        },
        "columns": [
            # ── 1. 기업 규모 레이블 (categorical) ─────────────────────────
            {
                "name": "company_size_label",
                "dtype": "categorical",
                "description": (
                    "기업 규모 구분 레이블. "
                    "국내 중소기업기본법 기준으로 대기업·중견기업·중기업·소기업·소상공인으로 분류."
                ),
                "nullable": False,
                "nullable_ratio": 0.0,
                # 확률 비율 — 국내 B2B 통신 고객 분포 근사치
                "cat_mode": "확률 비율 (0~1)",
                "cat_text": (
                    "대기업:0.05\n"
                    "중견기업:0.10\n"
                    "중기업:0.20\n"
                    "소기업:0.35\n"
                    "소상공인:0.30"
                ),
            },

            # ── 2. 임직원 수 (conditional_numeric) ─────────────────────────
            {
                "name": "employee_cnt",
                "dtype": "conditional_numeric",
                "description": "임직원 수 (단위: 명). 기업 규모 레이블에 종속된 조건부 범위.",
                "nullable": False,
                "nullable_ratio": 0.0,
                "depends_on": "company_size_label",
                "conditions_text": (
                    "대기업:1000~50000 | "
                    "중견기업:300~999 | "
                    "중기업:50~299 | "
                    "소기업:10~49 | "
                    "소상공인:1~9"
                ),
            },

            # ── 3. 연간 매출액 (conditional_numeric, 단위: 천원) ─────────────
            {
                "name": "annual_revenue_amt",
                "dtype": "conditional_numeric",
                "description": (
                    "연간 매출액 (단위: 천원). "
                    "기업 규모별 현실적인 매출 구간을 조건부로 반영. "
                    "예) 대기업 1000억~100조원 범위 (천원 기준)."
                ),
                "nullable": False,
                "nullable_ratio": 0.0,
                "depends_on": "company_size_label",
                "conditions_text": (
                    "대기업:100000000~10000000000 | "
                    "중견기업:10000000~99999999 | "
                    "중기업:5000000~9999999 | "
                    "소기업:1000000~4999999 | "
                    "소상공인:0~999999"
                ),
            },

            # ── 4. 연간 통신 비용 (conditional_numeric, 단위: 천원) ──────────
            {
                "name": "annual_telecom_cost_amt",
                "dtype": "conditional_numeric",
                "description": (
                    "연간 통신 비용 (단위: 천원). "
                    "임직원 수·서비스 수에 비례하는 통신비 규모를 기업 규모별로 반영."
                ),
                "nullable": False,
                "nullable_ratio": 0.0,
                "depends_on": "company_size_label",
                "conditions_text": (
                    "대기업:50000~5000000 | "
                    "중견기업:10000~49999 | "
                    "중기업:5000~9999 | "
                    "소기업:1000~4999 | "
                    "소상공인:100~999"
                ),
            },

            # ── 5. 고객 총 ARPU (conditional_numeric, 단위: 원) ──────────────
            {
                "name": "total_arpu_amt",
                "dtype": "conditional_numeric",
                "description": (
                    "고객 총 ARPU — Average Revenue Per User (단위: 원). "
                    "전체 통신 서비스 합산 월평균 매출. "
                    "기업 규모가 클수록 계약 서비스가 많아 ARPU가 높음."
                ),
                "nullable": False,
                "nullable_ratio": 0.0,
                "depends_on": "company_size_label",
                "conditions_text": (
                    "대기업:5000000~50000000 | "
                    "중견기업:1000000~4999999 | "
                    "중기업:500000~999999 | "
                    "소기업:100000~499999 | "
                    "소상공인:10000~99999"
                ),
            },

            # ── 6. 활성 서비스 건수 (conditional_numeric) ────────────────────
            {
                "name": "active_service_cnt",
                "dtype": "conditional_numeric",
                "description": (
                    "현재 계약 중인 활성 통신 서비스 건수 (단위: 건). "
                    "인터넷·전화·모바일·전용선 등 모든 상품 포함."
                ),
                "nullable": False,
                "nullable_ratio": 0.0,
                "depends_on": "company_size_label",
                "conditions_text": (
                    "대기업:20~200 | "
                    "중견기업:10~50 | "
                    "중기업:5~15 | "
                    "소기업:2~5 | "
                    "소상공인:1~3"
                ),
            },
        ],
    },

}

# Ordered list for UI display
PRESET_NAMES: list[str] = list(PRESETS.keys())

__all__ = ["PRESETS", "PRESET_NAMES"]