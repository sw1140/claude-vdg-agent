"""Streamlit Web UI for VDG (Virtual Data Generator) Agent — LGU+ Data Lab Edition.

Run with:
    streamlit run app.py

# Q-003 OPEN — 사용자 인증 방식 대기 (보안팀 합의 필요, Phase 5 전 확정 필요)
# 잠정 방침: 내부망 제한 노출. 인증 미들웨어 미구현.
# 적용 위치: 아래 st.set_page_config() 바로 다음 블록에 인증 게이트를 삽입할 것.
# 권장 방식: 리버스프록시(Nginx) basic auth 또는 Streamlit-Authenticator 라이브러리.
# SEC-001 충족 여부: 현재 미충족. 보안팀 결정 전 외부 노출 금지.
"""

from __future__ import annotations

import os
import sys
import uuid
from pathlib import Path
from typing import Any

import json as _json
import streamlit as st
import yaml

sys.path.insert(0, str(Path(__file__).parent / "src"))

from vdg.engine.seed_manager import SeedManager
from vdg.errors import VDGError
from vdg.errors import ValidationError as VDGValidationError
from vdg.formatters.csv_formatter import CSVFormatter
from vdg.formatters.markdown_formatter import MarkdownFormatter
from vdg.schemas.column_spec import ColumnDataType, SUPPORTED_FAKER_PROVIDERS, SUPPORTED_LOCALES
from vdg.streaming.chunker import chunk_rows
from vdg.streaming.generator import generate_rows
from vdg.validators.input_validator import InputValidator
from vdg.validators.pii_filter import PIIFilter
from vdg.validators.semantic_validator import SemanticValidator
from vdg.export.data_dict import to_docx, to_markdown, to_pdf, to_yaml
from vdg.export.bulk_import import generate_template, parse_upload, parse_conditions_text
from vdg.presets import PRESETS, PRESET_NAMES

# ---------------------------------------------------------------------------
# VDG-E### 에러 코드 → 사용자 친화적 한국어 안내 매핑 (Work 1, Session 9)
#
# 원칙:
#   - 비기술 사용자가 이해할 수 있는 행동 안내 중심 문구.
#   - 원본 VDG-E### 코드는 숨기지 않고 st.expander("기술 세부정보")에 보존.
#   - 매핑에 없는 코드는 원문 + "(코드: VDG-E###)" 병기 — 조용한 누락 금지.
#
# 커버리지 검증: tests/unit/test_error_messages.py
# ---------------------------------------------------------------------------
_VDG_ERROR_MESSAGES: dict[str, str] = {
    # E0xx — cross-cutting
    "VDG-E001": "값의 분포 설정이 올바르지 않습니다. 비율 합계가 1.0이 되는지, 가중치가 양수인지 확인해주세요.",
    "VDG-E002": "필수 항목이 빠져 있습니다. 별표(*)가 붙은 항목을 모두 입력해주세요.",
    "VDG-E003": "지원하지 않는 컬럼 타입입니다. 데이터 타입 목록에서 다시 선택해주세요.",
    # E1xx — 스키마 / 파싱
    "VDG-E101": "입력값의 형식이 맞지 않습니다. 숫자 항목에 문자가 들어가 있거나, 필수 형식을 지키지 않았습니다.",
    "VDG-E102": "값이 허용 범위를 벗어났습니다. 최솟값·최댓값 설정을 확인해주세요.",
    "VDG-E103": "텍스트 길이 설정이 올바르지 않습니다. 최소 길이가 최대 길이보다 크지 않은지 확인해주세요.",
    "VDG-E104": "정규식(pattern) 형식이 올바르지 않습니다. Python 정규식 문법을 사용해주세요.",
    "VDG-E105": "입력값이 허용되지 않는 값입니다. 선택 목록에서 올바른 값을 선택해주세요.",
    "VDG-E106": "컬럼 이름이 중복됩니다. 각 컬럼의 이름은 고유해야 합니다.",
    "VDG-E107": "컬럼 수와 컬럼 정의 목록의 수가 일치하지 않습니다.",
    "VDG-E108": "출력 형식이 올바르지 않습니다. 'csv' 또는 'markdown' 중 하나를 선택해주세요.",
    "VDG-E109": "허용되지 않는 필드가 포함되어 있습니다. 지원하지 않는 항목을 제거해주세요.",
    # E2xx — 시맨틱 검증
    "VDG-E201": "참조하는 컬럼을 찾을 수 없습니다. 참조 대상 컬럼 이름을 확인해주세요.",
    "VDG-E202": "컬럼 간 참조가 순환되어 있습니다. A→B→A처럼 서로 참조하는 구조를 해제해주세요.",
    "VDG-E203": "참조하는 컬럼의 타입이 맞지 않습니다. 단조 증가/감소 제약은 숫자·날짜 컬럼에만 적용됩니다.",
    "VDG-E204": "단조 증가/감소 옵션을 적용할 수 없는 컬럼 타입입니다.",
    "VDG-E205": "단조 증가/감소를 적용하려면 최솟값과 최댓값이 모두 설정되어야 합니다.",
    "VDG-E206": "예시 값이 설정한 제약(최솟값·최댓값·패턴 등)에 맞지 않습니다.",
    "VDG-E207": "카테고리별 건수의 합이 전체 생성 행 수와 다릅니다. 합계를 다시 확인해주세요.",
    "VDG-E208": "LLM·하이브리드 생성 모드는 텍스트 타입(string, categorical, faker) 컬럼에만 사용할 수 있습니다. "
                "숫자·날짜·불리언 타입에는 '규칙 기반(rule)' 모드를 사용해주세요.",
    "VDG-E209": "LLM·하이브리드 모드와 컬럼 간 참조(references)를 동시에 사용할 수 없습니다.",
    # E4xx — 출력 / IO
    "VDG-E401": "파일 저장 중 오류가 발생했습니다. 출력 디렉터리 경로와 권한을 확인해주세요.",
    "VDG-E402": "체크포인트 저장에 실패했습니다. 디스크 여유 공간을 확인해주세요.",
    "VDG-E403": "체크포인트 파일을 읽을 수 없습니다. 파일이 존재하는지 확인해주세요.",
    "VDG-E404": "체크포인트 파일이 손상되었습니다. 처음부터 다시 생성해주세요.",
    "VDG-E405": "이어쓰기 실패: 명세 파일이 처음 생성 시와 달라졌습니다. 원래 명세 파일로 복원 후 다시 시도해주세요.",
    "VDG-E406": "이전에 생성된 출력 파일이 없습니다. 처음부터 다시 생성해주세요.",
    "VDG-E407": "마크다운 형식은 이어쓰기(resume)를 지원하지 않습니다. CSV 형식을 사용해주세요.",
    # E5xx — LLM / 컨텍스트 엔진
    "VDG-E501": "LLM 호출에 실패했습니다. 네트워크 연결 및 API 키를 확인해주세요.",
    "VDG-E502": "LLM 응답이 너무 느립니다(타임아웃). 잠시 후 다시 시도해주세요.",
    "VDG-E503": "LLM 호출 실패로 규칙 기반 생성으로 자동 전환되었습니다.",
    "VDG-E504": "LLM이 예상과 다른 언어로 값을 생성했습니다. 규칙 기반으로 대체됩니다.",
    # E9xx — 보안 / PII
    "VDG-E901": "입력하신 내용에 개인정보로 보일 수 있는 표현(실제 이름, 전화번호, 주민등록번호, 이메일 등)이 "
                "포함되어 있습니다. 실제 정보 대신 예시 표현(예: '홍길동', '010-XXXX-XXXX')으로 바꿔주세요.",
    "VDG-E902": "생성된 데이터에 개인정보 패턴이 감지되었습니다. 출력이 차단됩니다.",
    "VDG-E903": "합성 데이터 라벨(synthetic: true)이 없습니다. 시스템 오류입니다.",
    "VDG-E904": "감사 로그 기록에 실패했습니다. 관리자에게 문의해주세요.",
    # E999 — fallback
    "VDG-E999": "알 수 없는 오류가 발생했습니다. 관리자에게 문의해주세요.",
}


def _loc_to_korean(loc_str: str) -> str:
    """Convert dotted loc path (e.g. 'column_definitions.2.name') to Korean."""
    parts = loc_str.split(".")
    result = []
    for part in parts:
        if part == "column_definitions":
            result.append("컬럼 정의")
        elif part == "purpose":
            result.append("데이터 목적")
        elif part == "usage":
            result.append("사용 용도")
        elif part == "data_context":
            result.append("데이터 컨텍스트")
        elif part == "row_count":
            result.append("생성 행 수")
        elif part == "column_count":
            result.append("컬럼 수")
        elif part == "output_format":
            result.append("출력 형식")
        elif part == "generation_mode":
            result.append("생성 모드")
        elif part == "faker_provider":
            result.append("데이터 종류(Provider)")
        elif part == "locale":
            result.append("로케일")
        elif part.isdigit():
            result.append(f"{int(part) + 1}번째 컬럼")
        else:
            result.append(part)
    return " › ".join(result)


def _render_validation_error(exc: "VDGValidationError") -> None:
    """Render VDGValidationError with user-friendly Korean messages.

    - Primary area: Korean guidance per FieldError.
    - Expander: raw [VDG-Exxx] technical detail for developers / support.
    """
    from vdg.errors import ValidationError as _VE  # local import avoids circular
    if exc.errors:
        friendly_lines: list[str] = []
        for fe in exc.errors:
            code_val = fe.code.value
            friendly = _VDG_ERROR_MESSAGES.get(code_val)
            loc_ko = _loc_to_korean(fe.loc_str)
            if friendly:
                friendly_lines.append(f"**{loc_ko}**: {friendly}")
            else:
                # Unmapped code — show raw message with code annotation
                friendly_lines.append(
                    f"**{loc_ko}**: {fe.message} (코드: {code_val})"
                )
        st.error("입력 내용을 다시 확인해주세요:\n\n" + "\n\n".join(friendly_lines))
    else:
        # No FieldError list — fall back to the top-level message
        code_val = exc.code.value
        friendly = _VDG_ERROR_MESSAGES.get(code_val)
        if friendly:
            st.error(friendly)
        else:
            st.error(f"{exc.raw_message} (코드: {code_val})")

    with st.expander("기술 세부정보 (개발자·지원팀용)", expanded=False):
        st.code(exc.format_all(), language=None)


def _llm_fallback_columns(input_spec: "Any") -> list[str]:
    """Return names of columns that need LLM but will fall back to rule-based.

    Pure function — no Streamlit dependency. Tested in test_ui_work3_work4.py.
    """
    return [
        col.name for col in input_spec.column_definitions
        if col.generation_mode in ("llm", "hybrid")
    ]


# Locale options for Faker columns (FR-012, Work B / Session 8).
# Display order: Korean first (default), then alphabetical.
_LOCALE_OPTIONS: list[tuple[str, str]] = [
    ("ko_KR — 한국어 (기본)", "ko_KR"),
    ("en_US — 미국 영어", "en_US"),
    ("en_GB — 영국 영어", "en_GB"),
    ("ja_JP — 일본어", "ja_JP"),
    ("zh_CN — 중국어 간체", "zh_CN"),
    ("zh_TW — 중국어 번체", "zh_TW"),
    ("de_DE — 독일어", "de_DE"),
    ("es_ES — 스페인어", "es_ES"),
    ("fr_FR — 프랑스어", "fr_FR"),
    ("pt_BR — 브라질 포르투갈어", "pt_BR"),
]
_LOCALE_LABELS: list[str] = [label for label, _ in _LOCALE_OPTIONS]
_LOCALE_LABEL_TO_CODE: dict[str, str] = {label: code for label, code in _LOCALE_OPTIONS}
_LOCALE_CODE_TO_LABEL: dict[str, str] = {code: label for label, code in _LOCALE_OPTIONS}

# Locale → example value shown in faker form help text
_LOCALE_EXAMPLES: dict[str, dict[str, str]] = {
    "ko_KR": {"company": "삼성전자(주), 주식회사 카카오", "name": "김민준, 이서연"},
    "en_US": {"company": "Smith & Associates LLC", "name": "John Smith, Emily Johnson"},
    "en_GB": {"company": "Harrington & Partners Ltd", "name": "James Harrington, Emma Clarke"},
    "ja_JP": {"company": "株式会社山田電機", "name": "山田太郎, 田中花子"},
    "zh_CN": {"company": "北京科技有限公司", "name": "张伟, 李芳"},
    "zh_TW": {"company": "台北科技股份有限公司", "name": "陳建宏, 林淑芬"},
    "de_DE": {"company": "Müller GmbH & Co. KG", "name": "Hans Müller, Anna Schmidt"},
    "es_ES": {"company": "García e Hijos S.L.", "name": "Carlos García, María López"},
    "fr_FR": {"company": "Société Dupont et Associés", "name": "Jean Dupont, Marie Martin"},
    "pt_BR": {"company": "Silva & Associados Ltda", "name": "João Silva, Ana Santos"},
}

_ALL_DTYPES: list[str] = [dt.value for dt in ColumnDataType]

# Numeric distribution options
_DIST_OPTIONS = ["균등 분포 (Uniform)", "정규 분포 (Normal)", "분위수 분포 (Quantile)"]
_DIST_TYPE: dict[str, str] = {
    "균등 분포 (Uniform)": "uniform",
    "정규 분포 (Normal)": "normal",
    "분위수 분포 (Quantile)": "quantile",
}

# Categorical mode options
_CAT_MODES = ["균등 분포", "확률 비율 (0~1)", "정확한 건수"]

# Smart dtype defaults — keyword → (dtype, faker_provider_label)
# Applied automatically when the column name contains a matching keyword
# and the user has not yet explicitly changed the dtype.
_SMART_DTYPE_MAP: dict[str, tuple[str, str]] = {
    "company": ("faker", "회사명 (company)"),
    "기업": ("faker", "회사명 (company)"),
    "회사": ("faker", "회사명 (company)"),
    "법인": ("faker", "회사명 (company)"),
    "corp": ("faker", "회사명 (company)"),
    "이름": ("faker", "사람 이름 (name)"),
    "성명": ("faker", "사람 이름 (name)"),
    "email": ("faker", "이메일 (email)"),
    "이메일": ("faker", "이메일 (email)"),
    "phone": ("faker", "전화번호 (phone_number)"),
    "전화": ("faker", "전화번호 (phone_number)"),
    "핸드폰": ("faker", "전화번호 (phone_number)"),
    "휴대폰": ("faker", "전화번호 (phone_number)"),
    "address": ("faker", "주소 (address)"),
    "주소": ("faker", "주소 (address)"),
    "city": ("faker", "도시명 (city)"),
    "도시": ("faker", "도시명 (city)"),
    "job": ("faker", "직업/직종 (job)"),
    "직업": ("faker", "직업/직종 (job)"),
    "직종": ("faker", "직업/직종 (job)"),
}

# Faker provider options — (display label, provider method name) pairs.
# Keep in sync with SUPPORTED_FAKER_PROVIDERS in column_spec.py.
_FAKER_PROVIDER_OPTIONS: list[tuple[str, str]] = [
    ("회사명 (company)", "company"),
    ("사람 이름 (name)", "name"),
    ("성(姓) (last_name)", "last_name"),
    ("이름(名) (first_name)", "first_name"),
    ("주소 (address)", "address"),
    ("전화번호 (phone_number)", "phone_number"),
    ("이메일 (email)", "email"),
    ("직업/직종 (job)", "job"),
    ("도시명 (city)", "city"),
]
_FAKER_PROVIDER_LABELS: list[str] = [label for label, _ in _FAKER_PROVIDER_OPTIONS]
_FAKER_LABEL_TO_PROVIDER: dict[str, str] = {label: prov for label, prov in _FAKER_PROVIDER_OPTIONS}

# ---------------------------------------------------------------------------
# Session state
# ---------------------------------------------------------------------------

_COLS_PER_PAGE = 10


def _init_state() -> None:
    if "columns" not in st.session_state:
        st.session_state.columns = [_new_column(1)]
    if "preview_rows" not in st.session_state:
        st.session_state.preview_rows = []
    if "has_counts_cols" not in st.session_state:
        st.session_state.has_counts_cols = False
    if "output_path" not in st.session_state:
        st.session_state.output_path = None
    if "current_page" not in st.session_state:
        st.session_state.current_page = 0


def _new_column(idx: int) -> dict[str, Any]:
    return {"uid": uuid.uuid4().hex[:8], "name": f"column_{idx}", "dtype": "integer"}


# ---------------------------------------------------------------------------
# Column form — numeric (supports mixture via multiselect)
# ---------------------------------------------------------------------------

def _render_numeric_form(uid: str) -> None:
    """Multiselect distribution selector + per-distribution parameter inputs."""

    selected = st.multiselect(
        "분포 방식 선택 (2개 이상 = 혼합 분포)",
        options=_DIST_OPTIONS,
        default=st.session_state.get(f"col_dist_sel_{uid}", ["균등 분포 (Uniform)"]),
        key=f"col_dist_sel_{uid}",
        help="2개 이상 선택 시 각 분포의 가중치를 설정하는 혼합(Mixture) 분포로 생성됩니다.",
    )

    if not selected:
        st.warning("분포 방식을 최소 1개 선택해주세요.")
        return

    is_mixture = len(selected) > 1

    # ── Weight inputs (mixture only) ──────────────────────────────────────────
    if is_mixture:
        st.caption("혼합 가중치 — 상대 비율로 입력 (합계 자동 정규화)")
        w_cols = st.columns(len(selected))
        default_w = round(1.0 / len(selected), 3)
        for i, d in enumerate(selected):
            dk = _DIST_TYPE[d]
            with w_cols[i]:
                st.number_input(
                    d.split("(")[0].strip(),
                    min_value=0.001, max_value=999.0,
                    value=float(st.session_state.get(f"col_w_{uid}_{dk}", default_w)),
                    format="%.3f",
                    key=f"col_w_{uid}_{dk}",
                )

    # ── Per-distribution parameter inputs ────────────────────────────────────
    for d in selected:
        dk = _DIST_TYPE[d]
        if is_mixture:
            st.markdown(f"**{d} 파라미터**")

        if dk == "uniform":
            c1, c2 = st.columns(2)
            with c1:
                st.number_input(
                    "최솟값 (min_value)",
                    value=None,
                    step=0.0001, format="%.4f",
                    key=f"col_uni_min_{uid}",
                    help="비워두면 INTEGER=0, FLOAT=0.0",
                )
            with c2:
                st.number_input(
                    "최댓값 (max_value)",
                    value=None,
                    step=0.0001, format="%.4f",
                    key=f"col_uni_max_{uid}",
                    help="비워두면 INTEGER=100, FLOAT=1.0",
                )

        elif dk == "normal":
            c1, c2 = st.columns(2)
            with c1:
                st.number_input(
                    "평균 (mean) *",
                    value=0.0, step=0.0001, format="%.4f",
                    key=f"col_norm_mean_{uid}",
                )
            with c2:
                st.number_input(
                    "표준편차 (std_dev) *",
                    min_value=0.0001, value=1.0, step=0.0001, format="%.4f",
                    key=f"col_norm_std_{uid}",
                )
            st.caption("클리핑 범위 (선택 — 이 범위를 벗어나는 값을 경계값으로 고정)")
            c3, c4 = st.columns(2)
            with c3:
                st.number_input(
                    "최솟값 클리핑",
                    value=None, step=0.0001, format="%.4f",
                    key=f"col_norm_min_{uid}",
                )
            with c4:
                st.number_input(
                    "최댓값 클리핑",
                    value=None, step=0.0001, format="%.4f",
                    key=f"col_norm_max_{uid}",
                )

        elif dk == "quantile":
            st.text_input(
                "분위수 배열 (쉼표 구분, 최소 2개) *",
                value=st.session_state.get(f"col_q_{uid}", ""),
                key=f"col_q_{uid}",
                placeholder="예: 1000, 5000, 15000, 50000, 500000",
                help="N개 값 → 0%~100% 등간격 CDF 참조점. 소수점 자유 입력.",
            )
            c1, c2 = st.columns(2)
            with c1:
                st.number_input(
                    "최솟값 클리핑 (선택)",
                    value=None, step=0.0001, format="%.4f",
                    key=f"col_q_min_{uid}",
                )
            with c2:
                st.number_input(
                    "최댓값 클리핑 (선택)",
                    value=None, step=0.0001, format="%.4f",
                    key=f"col_q_max_{uid}",
                )


# ---------------------------------------------------------------------------
# Column form — categorical (text_area — IME-safe, keyboard-only input)
# ---------------------------------------------------------------------------

def _render_categorical_form(uid: str, row_count_hint: int) -> None:
    """Categorical value editor using st.text_area to avoid Streamlit's IME bug.

    Users enter one entry per line. Format depends on mode:
      - 균등 분포:     한 줄에 카테고리 이름 하나
      - 확률 비율:     카테고리:비율  (예: 서울:0.40)
      - 정확한 건수:   카테고리:건수  (예: 서울:400)
    """
    cat_mode = st.radio(
        "분배 방식",
        _CAT_MODES,
        key=f"col_cat_mode_{uid}",
        horizontal=True,
    )

    if cat_mode == "균등 분포":
        ph = "서울\n경기\n부산\n기타"
        label = "카테고리 목록 (한 줄에 하나, 최대 100개)"
        hint = None
    elif cat_mode == "확률 비율 (0~1)":
        ph = "서울:0.40\n경기:0.30\n부산:0.10\n기타:0.20"
        label = "카테고리:비율 (한 줄에 하나, 합계=1.0)"
        hint = "ratio"
    else:
        ph = f"법인:{int(row_count_hint*0.6)}\n개인사업자:{int(row_count_hint*0.3)}\n개인:{int(row_count_hint*0.1)}"
        label = f"카테고리:건수 (한 줄에 하나, 합계={row_count_hint:,})"
        hint = "count"
        # Work 4 (Q-004): warn immediately at column setup stage
        st.warning(
            "⚠ '정확한 건수' 모드에서는 결과 미리보기(첫 20행)의 분포가 "
            "전체 생성 데이터와 다를 수 있습니다. "
            "카테고리별 건수의 합계가 전체 행 수와 정확히 일치해야 합니다."
        )

    st.text_area(
        label,
        key=f"col_cat_text_{uid}",
        placeholder=ph,
        height=130,
        help="방향키 + Enter로 한글 입력 가능. 최대 100개 카테고리.",
    )

    # Real-time validation
    raw: str = st.session_state.get(f"col_cat_text_{uid}", "")
    lines = [l.strip() for l in raw.splitlines() if l.strip()]
    if hint == "ratio" and lines:
        total = 0.0
        for ln in lines:
            if ":" in ln:
                try:
                    total += float(ln.rsplit(":", 1)[-1].strip())
                except ValueError:
                    pass
        ok = abs(total - 1.0) <= 0.001
        st.caption(f"{'✅' if ok else '⚠️'} 비율 합계: {total:.4f}{'  (정상)' if ok else '  (1.0이 되어야 합니다)'}")
    elif hint == "count" and lines:
        total = 0
        for ln in lines:
            if ":" in ln:
                try:
                    total += int(ln.rsplit(":", 1)[-1].strip())
                except ValueError:
                    pass
        ok = total == row_count_hint
        st.caption(f"{'✅' if ok else '⚠️'} 건수 합계: {total:,} / {row_count_hint:,}{'  (정상)' if ok else '  (일치해야 합니다)'}")

    if len(lines) > 100:
        st.warning("카테고리는 최대 100개입니다. 처음 100개만 사용됩니다.")


# ---------------------------------------------------------------------------
# Column form — conditional_numeric (range depends on another column's value)
# ---------------------------------------------------------------------------

def _render_conditional_numeric_form(uid: str) -> None:
    """UI for conditional_numeric: depends_on + conditions text."""
    st.caption(
        "참조 컬럼(categorical)의 값에 따라 생성 범위가 달라지는 수치형 컬럼입니다. "
        "참조 컬럼을 이 컬럼보다 먼저 정의해야 합니다."
    )
    st.text_input(
        "기준 컬럼명 (depends_on) *",
        key=f"col_depends_on_{uid}",
        placeholder="예: cust_type  (categorical 타입이어야 합니다)",
        help="이 컬럼의 값에 따라 아래 조건별 범위가 적용됩니다.",
    )
    st.text_area(
        "조건별 범위 (conditions) *",
        key=f"col_conditions_{uid}",
        height=95,
        placeholder="SOHO:1~9 | SME:10~299 | Enterprise:300~10000",
        help=(
            "'카테고리값:최솟값~최댓값' 형식, | 로 구분.\n"
            "정수·실수 모두 가능. 한쪽 끝만 지정해도 됩니다 (예: Elite:1000~)."
        ),
    )
    # Real-time validation preview
    raw: str = st.session_state.get(f"col_conditions_{uid}", "")
    if raw.strip():
        parsed = parse_conditions_text(raw)
        if parsed:
            preview = "  |  ".join(
                f"{k}: {v.get('min','?')} ~ {v.get('max','?')}"
                for k, v in parsed.items()
            )
            st.caption(f"✅ {len(parsed)}개 조건 — {preview}")
        else:
            st.caption("⚠️ 조건이 인식되지 않았습니다. 형식: SOHO:1~9 | SME:10~299")


# ---------------------------------------------------------------------------
# Column form — month_key (YYYYMM integer range)
# ---------------------------------------------------------------------------

def _render_month_key_form(uid: str) -> None:
    """Start/end month inputs for the month_key dtype (YYYYMM integer range)."""
    st.caption(
        "DW 표준 `YYYYMM` 정수형 월 키를 생성합니다. "
        "지정 범위 내의 **유효한** 연월만 무작위로 선택됩니다."
    )
    c1, c2 = st.columns(2)
    with c1:
        st.number_input(
            "시작 월 (start_month, YYYYMM)",
            min_value=100001,
            max_value=999912,
            value=int(st.session_state.get(f"col_mk_start_{uid}", 202601)),
            step=1,
            key=f"col_mk_start_{uid}",
            help="예: 202601 → 2026년 1월",
        )
    with c2:
        st.number_input(
            "종료 월 (end_month, YYYYMM)",
            min_value=100001,
            max_value=999912,
            value=int(st.session_state.get(f"col_mk_end_{uid}", 202612)),
            step=1,
            key=f"col_mk_end_{uid}",
            help="예: 202612 → 2026년 12월",
        )

    # Real-time validation feedback
    start_v = int(st.session_state.get(f"col_mk_start_{uid}", 202601))
    end_v   = int(st.session_state.get(f"col_mk_end_{uid}",   202612))

    def _valid_yyyymm(v: int) -> bool:
        y, m = divmod(v, 100)
        return 1000 <= y <= 9999 and 1 <= m <= 12

    msgs = []
    if not _valid_yyyymm(start_v):
        msgs.append(f"⚠️ 시작 월 `{start_v}`: 올바른 YYYYMM 형식이 아닙니다.")
    if not _valid_yyyymm(end_v):
        msgs.append(f"⚠️ 종료 월 `{end_v}`: 올바른 YYYYMM 형식이 아닙니다.")
    if _valid_yyyymm(start_v) and _valid_yyyymm(end_v):
        if start_v > end_v:
            msgs.append("⚠️ 시작 월이 종료 월보다 클 수 없습니다.")
        else:
            # Count valid months in range
            y, m = divmod(start_v, 100)
            ey, em = divmod(end_v, 100)
            cnt = (ey - y) * 12 + (em - m) + 1
            st.caption(f"✅ 생성 가능한 월 수: {cnt:,}개  ({start_v} ~ {end_v})")

    for msg in msgs:
        st.caption(msg)


# ---------------------------------------------------------------------------
# Column form — faker (ko_KR realistic data)
# ---------------------------------------------------------------------------

def _render_faker_form(uid: str) -> None:
    """Provider + locale selectors for Faker-based realistic data generation (FR-012)."""
    # ── Locale selector (Work B / Session 8) ─────────────────────────────────
    locale_default_label = _LOCALE_CODE_TO_LABEL.get("ko_KR", _LOCALE_LABELS[0])
    saved_locale_label = st.session_state.get(f"col_faker_locale_{uid}", locale_default_label)
    locale_default_idx = (
        _LOCALE_LABELS.index(saved_locale_label)
        if saved_locale_label in _LOCALE_LABELS
        else 0
    )
    st.selectbox(
        "언어 / 로케일",
        _LOCALE_LABELS,
        index=locale_default_idx,
        key=f"col_faker_locale_{uid}",
        help=(
            "생성될 데이터의 언어·지역을 선택합니다. "
            "같은 스펙 내 컬럼마다 서로 다른 로케일을 지정하는 혼합 로케일도 지원됩니다 (FR-012)."
        ),
    )
    selected_locale_label = st.session_state.get(f"col_faker_locale_{uid}", locale_default_label)
    selected_locale = _LOCALE_LABEL_TO_CODE.get(selected_locale_label, "ko_KR")

    # ── Provider selector ─────────────────────────────────────────────────────
    st.selectbox(
        "데이터 종류 (Provider)",
        _FAKER_PROVIDER_LABELS,
        key=f"col_faker_provider_{uid}",
        help=(
            f"Faker('{selected_locale}') 인스턴스를 사용하여 실제와 유사한 데이터를 생성합니다. "
            "언어를 바꾸려면 위 '언어/로케일'에서 선택해주세요."
        ),
    )

    # ── Dynamic example hint — locale-aware ───────────────────────────────────
    selected_provider_label = st.session_state.get(
        f"col_faker_provider_{uid}", _FAKER_PROVIDER_LABELS[0]
    )
    provider_key = _FAKER_LABEL_TO_PROVIDER.get(selected_provider_label, "company")
    locale_examples = _LOCALE_EXAMPLES.get(selected_locale, _LOCALE_EXAMPLES["ko_KR"])
    example = locale_examples.get(provider_key) or locale_examples.get("name", "")
    if example:
        st.caption(f"예시 값 ({selected_locale}): {example} …")

# ---------------------------------------------------------------------------
# Column form — outer container
# ---------------------------------------------------------------------------

def _render_column_form(idx: int, col: dict, row_count_hint: int) -> None:
    uid = col["uid"]
    current_name = st.session_state.get(f"col_name_{uid}", col.get("name", f"column_{idx + 1}"))
    current_dtype = st.session_state.get(f"col_dtype_{uid}", col.get("dtype", "integer"))

    total = len(st.session_state.columns)

    # #5: Always expanded so reruns don't auto-close the form while editing
    with st.expander(
        f"컬럼 {idx + 1}  ·  `{current_name}`  ({current_dtype})",
        expanded=True,
    ):
        # ── Header row: name input + order/delete buttons ─────────────────────
        name_col, up_col, dn_col, del_col = st.columns([3.5, 1, 1, 1])
        with name_col:
            # #3: on_change applies smart dtype defaults when keywords detected
            st.text_input(
                "컬럼 이름",
                value=col.get("name", f"column_{idx + 1}"),
                key=f"col_name_{uid}",
                help="영문자 또는 밑줄로 시작 (예: order_id, company_name)",
                on_change=_on_col_name_changed,
                args=(uid,),
            )
        with up_col:
            st.button(
                "⬆",
                key=f"up_{uid}",
                help="위로 이동",
                disabled=(idx == 0),
                use_container_width=True,
                on_click=_move_column_up,
                args=(idx,),
            )
        with dn_col:
            st.button(
                "⬇",
                key=f"dn_{uid}",
                help="아래로 이동",
                disabled=(idx == total - 1),
                use_container_width=True,
                on_click=_move_column_down,
                args=(idx,),
            )
        with del_col:
            st.button(
                "❌",
                key=f"del_{uid}",
                help="이 컬럼 삭제",
                use_container_width=True,
                on_click=_delete_column,
                args=(idx,),
            )

        # #4: text_area instead of text_input — better IME behaviour for Korean description
        st.text_area(
            "컬럼 설명 (Data Dictionary / AI 메타데이터)",
            key=f"col_desc_{uid}",
            height=60,
            placeholder="예: YYYYMM 형식의 기준 월 키 (DW 표준) — AI 에이전트가 이 컬럼의 의미를 파악합니다.",
            help="YAML 명세의 description 필드로 저장됩니다. allow_unicode=True로 한글이 그대로 보존됩니다.",
        )

        # #3: on_change marks dtype as user-set, preventing further smart-default overrides
        dtype_idx = _ALL_DTYPES.index(
            st.session_state.get(f"col_dtype_{uid}", col.get("dtype", "integer"))
        )
        st.selectbox(
            "데이터 타입",
            _ALL_DTYPES,
            index=dtype_idx,
            key=f"col_dtype_{uid}",
            on_change=_on_col_dtype_changed,
            args=(uid,),
        )
        dtype = st.session_state.get(f"col_dtype_{uid}", col.get("dtype", "integer"))

        st.markdown("---")

        if dtype in ("integer", "float"):
            _render_numeric_form(uid)
        elif dtype == "string":
            c1, c2 = st.columns(2)
            with c1:
                st.number_input("최소 길이 (min_length)", min_value=0, value=5, key=f"col_minlen_{uid}")
            with c2:
                st.number_input("최대 길이 (max_length)", min_value=1, value=10, key=f"col_maxlen_{uid}")
        elif dtype == "categorical":
            _render_categorical_form(uid, row_count_hint)
        elif dtype == "faker":
            _render_faker_form(uid)
        elif dtype == "month_key":
            _render_month_key_form(uid)
        elif dtype == "conditional_numeric":
            _render_conditional_numeric_form(uid)

        if dtype not in ("categorical",):
            st.markdown("---")
            nc, rc = st.columns(2)
            with nc:
                st.checkbox("NULL 허용", value=True, key=f"col_nullable_{uid}")
            with rc:
                st.slider(
                    "NULL 비율", 0.0, 1.0, 0.0, 0.01,
                    key=f"col_nullratio_{uid}",
                    disabled=not st.session_state.get(f"col_nullable_{uid}", True),
                )


# ---------------------------------------------------------------------------
# Spec building — collect widget state → Python dict
# ---------------------------------------------------------------------------

def _collect_numeric(entry: dict, uid: str) -> None:
    """Populate entry with numeric distribution spec from widget state."""
    selected = st.session_state.get(f"col_dist_sel_{uid}", ["균등 분포 (Uniform)"])
    if not selected:
        selected = ["균등 분포 (Uniform)"]

    is_mixture = len(selected) > 1

    if is_mixture:
        components = []
        for d in selected:
            dk = _DIST_TYPE[d]
            weight = float(st.session_state.get(f"col_w_{uid}_{dk}", 1.0))
            comp: dict[str, Any] = {"dist_type": dk, "weight": weight}
            if dk == "uniform":
                min_v = st.session_state.get(f"col_uni_min_{uid}")
                max_v = st.session_state.get(f"col_uni_max_{uid}")
                if min_v is not None:
                    comp["min_value"] = float(min_v)
                if max_v is not None:
                    comp["max_value"] = float(max_v)
            elif dk == "normal":
                comp["mean"] = float(st.session_state.get(f"col_norm_mean_{uid}", 0.0))
                comp["std_dev"] = float(st.session_state.get(f"col_norm_std_{uid}", 1.0))
                min_v = st.session_state.get(f"col_norm_min_{uid}")
                max_v = st.session_state.get(f"col_norm_max_{uid}")
                if min_v is not None:
                    comp["min_value"] = float(min_v)
                if max_v is not None:
                    comp["max_value"] = float(max_v)
            elif dk == "quantile":
                q_raw = st.session_state.get(f"col_q_{uid}", "").strip()
                if q_raw:
                    try:
                        q_vals = [float(q.strip()) for q in q_raw.split(",") if q.strip()]
                        if len(q_vals) >= 2:
                            comp["quantiles"] = q_vals
                    except ValueError:
                        pass
                min_v = st.session_state.get(f"col_q_min_{uid}")
                max_v = st.session_state.get(f"col_q_max_{uid}")
                if min_v is not None:
                    comp["min_value"] = float(min_v)
                if max_v is not None:
                    comp["max_value"] = float(max_v)
            components.append(comp)
        if len(components) >= 2:
            entry["mixture"] = components
    else:
        # Single distribution — use single-distribution fields
        dk = _DIST_TYPE.get(selected[0], "uniform")
        if dk == "uniform":
            min_v = st.session_state.get(f"col_uni_min_{uid}")
            max_v = st.session_state.get(f"col_uni_max_{uid}")
            if min_v is not None:
                entry["min_value"] = float(min_v)
            if max_v is not None:
                entry["max_value"] = float(max_v)
        elif dk == "normal":
            entry["mean"] = float(st.session_state.get(f"col_norm_mean_{uid}", 0.0))
            entry["std_dev"] = float(st.session_state.get(f"col_norm_std_{uid}", 1.0))
            min_v = st.session_state.get(f"col_norm_min_{uid}")
            max_v = st.session_state.get(f"col_norm_max_{uid}")
            if min_v is not None:
                entry["min_value"] = float(min_v)
            if max_v is not None:
                entry["max_value"] = float(max_v)
        elif dk == "quantile":
            q_raw = st.session_state.get(f"col_q_{uid}", "").strip()
            if q_raw:
                try:
                    q_vals = [float(q.strip()) for q in q_raw.split(",") if q.strip()]
                    if len(q_vals) >= 2:
                        entry["quantiles"] = q_vals
                except ValueError:
                    pass
            min_v = st.session_state.get(f"col_q_min_{uid}")
            max_v = st.session_state.get(f"col_q_max_{uid}")
            if min_v is not None:
                entry["min_value"] = float(min_v)
            if max_v is not None:
                entry["max_value"] = float(max_v)


def _collect_categorical(entry: dict, uid: str) -> None:
    """Populate entry with categorical spec from text_area state."""
    cat_mode: str = st.session_state.get(f"col_cat_mode_{uid}", "균등 분포")
    raw: str = st.session_state.get(f"col_cat_text_{uid}", "").strip()
    lines = [ln.strip() for ln in raw.splitlines() if ln.strip()][:100]

    if cat_mode == "정확한 건수":
        counts: dict[str, int] = {}
        for ln in lines:
            if ":" in ln:
                k, _, v = ln.rpartition(":")
                k = k.strip()
                try:
                    cnt = int(v.strip())
                    if cnt > 0 and k:
                        counts[k] = cnt
                except ValueError:
                    pass
        if counts:
            entry["counts"] = counts
    elif cat_mode == "확률 비율 (0~1)":
        cats: list[str] = []
        dist: dict[str, float] = {}
        for ln in lines:
            if ":" in ln:
                k, _, v = ln.rpartition(":")
                k = k.strip()
                try:
                    dist[k] = float(v.strip())
                    cats.append(k)
                except ValueError:
                    if k:
                        cats.append(k)
            elif ln:
                cats.append(ln)
        if cats:
            entry["categories"] = cats
        if dist:
            entry["distribution"] = dist
    else:  # 균등 분포
        cats = [ln for ln in lines if ln]
        if cats:
            entry["categories"] = cats


# ---------------------------------------------------------------------------
# Smart-default callbacks (#3)
# ---------------------------------------------------------------------------

def _on_col_name_changed(uid: str) -> None:
    """Auto-suggest dtype when column name contains known keywords.
    Only fires if the user has not yet explicitly changed the dtype.
    """
    if st.session_state.get(f"col_dtype_touched_{uid}", False):
        return
    name = st.session_state.get(f"col_name_{uid}", "").lower()
    for kw, (dtype, provider_label) in _SMART_DTYPE_MAP.items():
        if kw in name:
            st.session_state[f"col_dtype_{uid}"] = dtype
            if dtype == "faker":
                st.session_state[f"col_faker_provider_{uid}"] = provider_label
            break


def _on_col_dtype_changed(uid: str) -> None:
    """Mark dtype as user-set so smart defaults no longer override it."""
    st.session_state[f"col_dtype_touched_{uid}"] = True


def _collect_column(col: dict) -> dict[str, Any]:
    uid = col["uid"]
    dtype: str = st.session_state.get(f"col_dtype_{uid}", col.get("dtype", "integer"))
    name: str = st.session_state.get(f"col_name_{uid}", col.get("name", "column"))

    entry: dict[str, Any] = {
        "name": name,
        "dtype": dtype,
        "nullable": st.session_state.get(f"col_nullable_{uid}", True),
        "nullable_ratio": float(st.session_state.get(f"col_nullratio_{uid}", 0.0)),
    }

    # description — always included when non-empty (data dictionary / AI metadata)
    desc = st.session_state.get(f"col_desc_{uid}", "").strip()
    if desc:
        entry["description"] = desc

    if dtype in ("integer", "float"):
        _collect_numeric(entry, uid)
    elif dtype == "string":
        entry["min_length"] = int(st.session_state.get(f"col_minlen_{uid}", 5))
        entry["max_length"] = int(st.session_state.get(f"col_maxlen_{uid}", 10))
    elif dtype == "categorical":
        _collect_categorical(entry, uid)
    elif dtype == "faker":
        label = st.session_state.get(f"col_faker_provider_{uid}", _FAKER_PROVIDER_LABELS[0])
        entry["faker_provider"] = _FAKER_LABEL_TO_PROVIDER.get(label, "company")
        # locale — read from the locale dropdown (FR-012, Work B)
        locale_label = st.session_state.get(
            f"col_faker_locale_{uid}",
            _LOCALE_CODE_TO_LABEL.get("ko_KR", _LOCALE_LABELS[0]),
        )
        entry["locale"] = _LOCALE_LABEL_TO_CODE.get(locale_label, "ko_KR")
    elif dtype == "month_key":
        entry["start_month"] = int(st.session_state.get(f"col_mk_start_{uid}", 202601))
        entry["end_month"]   = int(st.session_state.get(f"col_mk_end_{uid}",   202612))
    elif dtype == "conditional_numeric":
        entry["depends_on"] = st.session_state.get(f"col_depends_on_{uid}", "").strip()
        cond_raw: str = st.session_state.get(f"col_conditions_{uid}", "")
        parsed = parse_conditions_text(cond_raw)
        if parsed:
            entry["conditions"] = parsed

    return entry


def _build_spec_dict(
    purpose: str,
    usage: str,
    data_context: str,
    row_count: int,
    seed: int | None,
    output_format: str,
) -> dict[str, Any]:
    col_defs = [_collect_column(c) for c in st.session_state.columns]
    spec: dict[str, Any] = {
        "purpose": purpose,
        "usage": usage,
        "data_context": data_context,
        "row_count": row_count,
        "column_count": len(col_defs),
        "column_definitions": col_defs,
        "output_format": output_format,
    }
    if seed is not None:
        spec["seed"] = seed
    return spec


# ---------------------------------------------------------------------------
# Workspace Save / Load (#6)
# ---------------------------------------------------------------------------

def _serialize_col(col: dict) -> dict[str, Any]:
    """Read all widget state for one column into a plain JSON-safe dict."""
    uid = col["uid"]
    dtype = st.session_state.get(f"col_dtype_{uid}", col.get("dtype", "integer"))
    state: dict[str, Any] = {
        "name":          st.session_state.get(f"col_name_{uid}", col.get("name", "")),
        "dtype":         dtype,
        "description":   st.session_state.get(f"col_desc_{uid}", ""),
        "nullable":      st.session_state.get(f"col_nullable_{uid}", True),
        "nullable_ratio": float(st.session_state.get(f"col_nullratio_{uid}", 0.0)),
    }
    if dtype in ("integer", "float"):
        state.update({
            "dist_mode":   st.session_state.get(f"col_dist_sel_{uid}", ["균등 분포 (Uniform)"]),
            "uni_min":     st.session_state.get(f"col_uni_min_{uid}"),
            "uni_max":     st.session_state.get(f"col_uni_max_{uid}"),
            "norm_mean":   st.session_state.get(f"col_norm_mean_{uid}", 0.0),
            "norm_std":    st.session_state.get(f"col_norm_std_{uid}", 1.0),
            "norm_min":    st.session_state.get(f"col_norm_min_{uid}"),
            "norm_max":    st.session_state.get(f"col_norm_max_{uid}"),
            "q_text":      st.session_state.get(f"col_q_{uid}", ""),
            "q_min":       st.session_state.get(f"col_q_min_{uid}"),
            "q_max":       st.session_state.get(f"col_q_max_{uid}"),
            "w_uniform":   st.session_state.get(f"col_w_{uid}_uniform"),
            "w_normal":    st.session_state.get(f"col_w_{uid}_normal"),
            "w_quantile":  st.session_state.get(f"col_w_{uid}_quantile"),
        })
    elif dtype == "string":
        state["min_length"] = st.session_state.get(f"col_minlen_{uid}", 5)
        state["max_length"] = st.session_state.get(f"col_maxlen_{uid}", 10)
    elif dtype == "categorical":
        state["cat_mode"] = st.session_state.get(f"col_cat_mode_{uid}", "균등 분포")
        state["cat_text"] = st.session_state.get(f"col_cat_text_{uid}", "")
    elif dtype == "faker":
        state["faker_provider"] = st.session_state.get(
            f"col_faker_provider_{uid}", _FAKER_PROVIDER_LABELS[0]
        )
        state["faker_locale"] = st.session_state.get(
            f"col_faker_locale_{uid}",
            _LOCALE_CODE_TO_LABEL.get("ko_KR", _LOCALE_LABELS[0]),
        )
    elif dtype == "month_key":
        state["start_month"] = st.session_state.get(f"col_mk_start_{uid}", 202601)
        state["end_month"]   = st.session_state.get(f"col_mk_end_{uid}",   202612)
    elif dtype == "conditional_numeric":
        state["depends_on"]     = st.session_state.get(f"col_depends_on_{uid}", "")
        state["conditions_text"] = st.session_state.get(f"col_conditions_{uid}", "")
    return state


def _restore_col(state: dict) -> dict[str, Any]:
    """Create a new column dict and restore widget state from a saved state dict."""
    uid = uuid.uuid4().hex[:8]
    col: dict[str, Any] = {"uid": uid, "name": state["name"], "dtype": state["dtype"]}
    ss = st.session_state

    ss[f"col_name_{uid}"]      = state["name"]
    ss[f"col_dtype_{uid}"]     = state["dtype"]
    ss[f"col_dtype_touched_{uid}"] = True  # preserve loaded dtype; no smart-default override
    ss[f"col_desc_{uid}"]      = state.get("description", "")
    ss[f"col_nullable_{uid}"]  = state.get("nullable", True)
    ss[f"col_nullratio_{uid}"] = float(state.get("nullable_ratio", 0.0))

    dtype = state["dtype"]
    if dtype in ("integer", "float"):
        ss[f"col_dist_sel_{uid}"] = state.get("dist_mode", ["균등 분포 (Uniform)"])
        for k in ("uni_min", "uni_max", "norm_min", "norm_max", "q_min", "q_max"):
            if state.get(k) is not None:
                fk = k.replace("uni_", "col_uni_").replace("norm_", "col_norm_").replace("q_", "col_q_")
                ss[f"{fk}{uid}"] = state[k]
        ss[f"col_norm_mean_{uid}"] = state.get("norm_mean", 0.0)
        ss[f"col_norm_std_{uid}"]  = state.get("norm_std",  1.0)
        ss[f"col_q_{uid}"]         = state.get("q_text", "")
        for dk in ("uniform", "normal", "quantile"):
            if state.get(f"w_{dk}") is not None:
                ss[f"col_w_{uid}_{dk}"] = state[f"w_{dk}"]
    elif dtype == "string":
        ss[f"col_minlen_{uid}"] = state.get("min_length", 5)
        ss[f"col_maxlen_{uid}"] = state.get("max_length", 10)
    elif dtype == "categorical":
        ss[f"col_cat_mode_{uid}"] = state.get("cat_mode", "균등 분포")
        ss[f"col_cat_text_{uid}"] = state.get("cat_text", "")
    elif dtype == "faker":
        ss[f"col_faker_provider_{uid}"] = state.get("faker_provider", _FAKER_PROVIDER_LABELS[0])
        ss[f"col_faker_locale_{uid}"] = state.get(
            "faker_locale", _LOCALE_CODE_TO_LABEL.get("ko_KR", _LOCALE_LABELS[0])
        )
    elif dtype == "month_key":
        ss[f"col_mk_start_{uid}"] = state.get("start_month", 202601)
        ss[f"col_mk_end_{uid}"]   = state.get("end_month",   202612)
    elif dtype == "conditional_numeric":
        ss[f"col_depends_on_{uid}"]  = state.get("depends_on", "")
        ss[f"col_conditions_{uid}"]  = state.get("conditions_text", "")
    return col


def _save_workspace() -> bytes:
    """Serialise current UI state → JSON bytes."""
    workspace = {
        "vdg_workspace_version": "1.0",
        "meta": {
            "purpose":       st.session_state.get("ws_purpose", ""),
            "usage":         st.session_state.get("ws_usage", ""),
            "data_context":  st.session_state.get("ws_data_context", ""),
            "row_count":     int(st.session_state.get("ws_row_count", 1000)),
            "seed_input":    st.session_state.get("ws_seed_input", ""),
            "output_format": st.session_state.get("ws_output_format", "csv"),
        },
        "columns": [_serialize_col(c) for c in st.session_state.columns],
    }
    return _json.dumps(workspace, ensure_ascii=False, indent=2, default=str).encode("utf-8")


def _load_workspace(raw: bytes | str) -> None:
    """Parse JSON/YAML workspace bytes → restore session state + rerun."""
    try:
        ws = _json.loads(raw)
    except Exception:
        ws = yaml.safe_load(raw)

    if not isinstance(ws, dict) or "vdg_workspace_version" not in ws:
        st.error("올바른 VDG 워크스페이스 파일이 아닙니다.")
        return

    meta = ws.get("meta", {})
    st.session_state["ws_purpose"]       = meta.get("purpose", "")
    st.session_state["ws_usage"]         = meta.get("usage", "")
    st.session_state["ws_data_context"]  = meta.get("data_context", "")
    st.session_state["ws_row_count"]     = int(meta.get("row_count", 1000))
    st.session_state["ws_seed_input"]    = str(meta.get("seed_input", ""))
    st.session_state["ws_output_format"] = meta.get("output_format", "csv")

    st.session_state.columns = [_restore_col(c) for c in ws.get("columns", [])]
    st.session_state.preview_rows = []
    st.session_state.output_path  = None
    # No explicit st.rerun() — callers are always Streamlit callbacks,
    # which auto-trigger a rerun after the callback completes.


def _apply_bulk_import(result: dict[str, Any]) -> None:
    """Apply parsed Excel/CSV bulk-import results to session state.

    Must be called from a Streamlit callback (on_click / on_change) so that
    ws_* session-state keys are modified BEFORE widgets are re-rendered.
    Streamlit auto-reruns after the callback — no explicit st.rerun() needed.
    """
    meta = result.get("meta", {})

    def _ms(key: str) -> str | None:
        v = meta.get(key)
        return str(v).strip() if v is not None and str(v).strip().lower() != "nan" else None

    if _ms("purpose"):
        st.session_state["ws_purpose"] = _ms("purpose")
    if _ms("usage"):
        st.session_state["ws_usage"] = _ms("usage")
    if _ms("data_context"):
        st.session_state["ws_data_context"] = _ms("data_context")
    try:
        rc = meta.get("row_count")
        if rc is not None and str(rc).strip().lower() not in ("", "nan"):
            st.session_state["ws_row_count"] = int(float(str(rc)))
    except (ValueError, TypeError):
        pass
    if _ms("output_format") in ("csv", "markdown"):
        st.session_state["ws_output_format"] = _ms("output_format")
    if _ms("seed"):
        st.session_state["ws_seed_input"] = _ms("seed")

    columns_data = result.get("columns", [])
    if columns_data:
        st.session_state.columns = [_restore_col(c) for c in columns_data]

    st.session_state.preview_rows = []
    st.session_state.output_path  = None
    # Auto-rerun via callback lifecycle — no explicit st.rerun() here.


# ---------------------------------------------------------------------------
# UI callbacks — must run BEFORE widgets are re-rendered (Streamlit lifecycle)
# ---------------------------------------------------------------------------

def _page_prev() -> None:
    if st.session_state.current_page > 0:
        st.session_state.current_page -= 1


def _page_next() -> None:
    total = len(st.session_state.columns)
    total_pages = max(1, (total + _COLS_PER_PAGE - 1) // _COLS_PER_PAGE)
    if st.session_state.current_page < total_pages - 1:
        st.session_state.current_page += 1


def _move_column_up(idx: int) -> None:
    """Swap column at ``idx`` with the one above it (idx - 1)."""
    cols = st.session_state.columns
    if idx > 0:
        cols[idx], cols[idx - 1] = cols[idx - 1], cols[idx]


def _move_column_down(idx: int) -> None:
    """Swap column at ``idx`` with the one below it (idx + 1)."""
    cols = st.session_state.columns
    if idx < len(cols) - 1:
        cols[idx], cols[idx + 1] = cols[idx + 1], cols[idx]


def _delete_column(idx: int) -> None:
    """Remove column at ``idx`` from the session-state column list."""
    cols = st.session_state.columns
    if 0 <= idx < len(cols):
        st.session_state.columns = cols[:idx] + cols[idx + 1:]


def _apply_preset_callback() -> None:
    """on_click callback for [템플릿 적용] button.

    Reads the currently selected preset from session_state and applies it.
    Because this runs inside Streamlit's callback phase, modifying ws_* keys
    is safe — widgets haven't been instantiated yet for the next frame.
    """
    sel = st.session_state.get("preset_selector", "(선택 안 함)")
    if sel and sel != "(선택 안 함)" and sel in PRESETS:
        _apply_bulk_import(PRESETS[sel])
    # If nothing selected, do nothing (button shows warning via st.session_state flag).
    else:
        st.session_state["_preset_warn"] = True


def _on_file_upload() -> None:
    """on_change callback for the file uploader.

    Reads the uploaded file from st.session_state['ws_uploader'] and applies
    the workspace / bulk-import.  Results (success / warning / error) are
    stored in '_import_msg' so the main flow can display them after rendering.
    """
    uploaded = st.session_state.get("ws_uploader")
    if not uploaded:
        return
    fname = uploaded.name.lower()
    raw = uploaded.getvalue()
    if fname.endswith(".csv"):
        try:
            result = parse_upload(raw, uploaded.name)
            n_cols = len(result.get("columns", []))
            if n_cols == 0:
                st.session_state["_import_msg"] = (
                    "warning",
                    "파싱된 컬럼이 없습니다. 파일 형식과 column_name 열을 확인해주세요.",
                )
            else:
                _apply_bulk_import(result)
                st.session_state["_import_msg"] = (
                    "success",
                    f"✅ {n_cols}개 컬럼 인식됨 — 폼이 자동으로 채워집니다.",
                )
        except Exception as exc:
            st.session_state["_import_msg"] = ("error", f"파일 파싱 오류: {exc}")
    else:
        _load_workspace(raw)


# ---------------------------------------------------------------------------
# Generation engine (streamed with progress bar)
# ---------------------------------------------------------------------------

def _run_generation(
    spec,
    seed: int,
    output_dir: Path,
    chunk_size: int,
) -> tuple[list[dict], Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    ext = ".csv" if spec.output_format == "csv" else ".md"
    output_path = output_dir / f"vdg_output{ext}"

    total_rows = spec.row_count
    progress_bar = st.progress(0.0, text="데이터 생성을 시작합니다...")
    status_placeholder = st.empty()

    preview: list[dict] = []
    rows_written = 0
    fieldnames = [col.name for col in spec.column_definitions]
    row_iter = generate_rows(spec, seed)

    if spec.output_format == "csv":
        formatter = CSVFormatter()
        first_chunk = True
        for chunk in chunk_rows(row_iter, chunk_size=chunk_size):
            if len(preview) < 20:
                preview.extend(chunk[: 20 - len(preview)])
            formatter.append_chunk(chunk, output_path, write_header=first_chunk, fieldnames=fieldnames)
            rows_written += len(chunk)
            first_chunk = False
            pct = min(rows_written / total_rows, 1.0)
            progress_bar.progress(pct, text=f"{rows_written:,} / {total_rows:,} 행 생성됨")
            status_placeholder.caption(f"청크 완료: {rows_written:,}행 → {output_path.name}")
    else:
        all_rows: list[dict] = []
        update_every = max(1, total_rows // 200)
        for row in row_iter:
            all_rows.append(row)
            if len(preview) < 20:
                preview.append(row)
            rows_written += 1
            if rows_written % update_every == 0 or rows_written == total_rows:
                pct = min(rows_written / total_rows, 1.0)
                progress_bar.progress(pct, text=f"{rows_written:,} / {total_rows:,} 행 생성됨")
        MarkdownFormatter().write_rows(iter(all_rows), output_path)

    progress_bar.progress(1.0, text="완료!")
    status_placeholder.empty()
    return preview, output_path


# ---------------------------------------------------------------------------
# Main UI
# ---------------------------------------------------------------------------

def main() -> None:
    st.set_page_config(
        page_title="VDG Agent — LGU+ Data Lab",
        page_icon="⚡",
        layout="wide",
        initial_sidebar_state="expanded",
    )
    _init_state()

    # ── Sidebar ──────────────────────────────────────────────────────────────
    with st.sidebar:
        st.markdown(
            "<h2 style='color:#E6007E; margin-bottom:0'>⚡ VDG Agent</h2>"
            "<p style='color:#666; font-size:0.85rem; margin-top:0'>LGU+ Data Lab</p>",
            unsafe_allow_html=True,
        )
        st.divider()
        st.header("환경 설정")
        output_dir = st.text_input(
            "출력 디렉토리",
            value="out",
            help="생성된 파일이 저장될 경로 (없으면 자동 생성)",
        )
        chunk_size = st.number_input(
            "청크 사이즈",
            min_value=100, max_value=1_000_000,
            value=50_000, step=5_000,
            help="한 번에 메모리에 올라가는 행 수. 낮을수록 메모리 절약.",
        )
        output_format = st.radio(
            "출력 포맷", ["csv", "markdown"],
            horizontal=True, key="ws_output_format",
        )
        st.divider()

        # ── 📚 Business Preset Loader ─────────────────────────────────────────
        st.subheader("📚 비즈니스 템플릿")
        st.selectbox(
            "템플릿 선택",
            options=["(선택 안 함)"] + PRESET_NAMES,
            key="preset_selector",
            label_visibility="collapsed",
            help="미리 정의된 비즈니스 시나리오를 선택하면 컬럼 설정이 자동으로 채워집니다.",
        )
        st.button(
            "✅ 템플릿 적용",
            use_container_width=True,
            key="apply_preset_btn",
            type="primary",
            on_click=_apply_preset_callback,   # callback runs before next render
        )
        if st.session_state.pop("_preset_warn", False):
            st.warning("적용할 템플릿을 먼저 선택해주세요.")
        st.divider()

        # ── #6 Workspace Save / Load + Bulk Import ───────────────────────────
        st.subheader("💾 작업 저장 / 불러오기")
        st.download_button(
            label="⬇️ 작업 저장하기 (.json)",
            data=_save_workspace(),
            file_name="vdg_workspace.json",
            mime="application/json",
            use_container_width=True,
            help="현재 데이터셋 정보와 컬럼 스펙 전체를 JSON 파일로 저장합니다.",
        )

        st.divider()
        st.subheader("📥 일괄 등록 (Bulk Import)")
        st.download_button(
            label="📋 CSV 템플릿 다운로드 (.csv)",
            data=generate_template(),
            file_name="vdg_bulk_import_template.csv",
            mime="text/csv",
            use_container_width=True,
            help="이 템플릿을 작성한 후 아래에 업로드하면 컬럼 설정이 자동으로 채워집니다.",
        )

        st.file_uploader(
            "⬆️ 작업/일괄등록 파일 업로드",
            type=["json", "yaml", "yml", "csv"],
            key="ws_uploader",
            on_change=_on_file_upload,   # callback runs before next render cycle
            help=(
                "• JSON/YAML — 저장된 워크스페이스 복원\n"
                "• CSV — CSV 명세서로 컬럼 일괄 등록"
            ),
        )
        # Display messages produced by _on_file_upload (stored in session_state
        # to avoid calling st.* inside a callback, which is not supported).
        msg = st.session_state.pop("_import_msg", None)
        if msg:
            kind, text = msg
            if kind == "success":
                st.success(text)
            elif kind == "warning":
                st.warning(text)
            else:
                st.error(text)

        st.divider()
        st.caption("VDG Agent v0.1.0")

    # ── Page header ───────────────────────────────────────────────────────────
    st.markdown("<h1 style='color:#E6007E'>Virtual Data Generator</h1>", unsafe_allow_html=True)
    st.markdown("YAML 스펙을 UI로 구성하고 AI 기반 합성 데이터를 생성합니다.")

    # Work 3: Safety banner — guards bulk-import/workspace paths where
    # generation_mode: llm specs can arrive even without the GUI dropdown.
    if not os.environ.get("ANTHROPIC_API_KEY"):
        st.info(
            "현재 환경에서는 LLM 기반 생성 기능이 비활성화되어 있습니다. "
            "관련 옵션을 선택해도 자동으로 규칙 기반으로 생성됩니다."
        )

    # ── Step 1: Dataset info ──────────────────────────────────────────────────
    st.subheader("1. 데이터셋 정보")
    left, right = st.columns(2)
    with left:
        purpose = st.text_area(
            "데이터 목적 (purpose) *",
            placeholder="예: 소매 판매 SQL 모델 단위 테스트",
            height=100, key="ws_purpose",
        )
        usage = st.text_area(
            "사용 용도 (usage) *",
            placeholder="예: 집계 쿼리를 합성 데이터로 검증",
            height=100, key="ws_usage",
        )
    with right:
        data_context = st.text_area(
            "데이터 컨텍스트 (data_context) *",
            placeholder="예: 2024년 한국 소매 판매 데이터 — 단일 트랜잭션 단위",
            height=100, key="ws_data_context",
        )
        rc_col, seed_col = st.columns(2)
        with rc_col:
            row_count = st.number_input(
                "생성 행 수 (row_count) *",
                min_value=1, max_value=10_000_000_000, value=1000,
                key="ws_row_count",
            )
        with seed_col:
            seed_input = st.text_input(
                "랜덤 시드 (선택)",
                placeholder="비워두면 자동", key="ws_seed_input",
            )

    seed: int | None = None
    if seed_input.strip():
        try:
            seed = int(seed_input.strip())
        except ValueError:
            st.warning("시드는 정수여야 합니다.")

    st.divider()

    # ── Step 2: Column definitions ────────────────────────────────────────────
    st.subheader("2. 컬럼 정의")
    st.caption(
        "수치형: 균등/정규/분위수 중 복수 선택 → 혼합 분포(Mixture) | "
        "카테고리형: 표 형태로 값 및 비중/건수 직접 입력"
    )

    # ── Pagination ────────────────────────────────────────────────────────────
    total_cols = len(st.session_state.columns)
    total_pages = max(1, (total_cols + _COLS_PER_PAGE - 1) // _COLS_PER_PAGE)
    # Clamp page index in case columns were deleted
    if st.session_state.current_page >= total_pages:
        st.session_state.current_page = total_pages - 1

    page_start = st.session_state.current_page * _COLS_PER_PAGE
    page_end   = min(page_start + _COLS_PER_PAGE, total_cols)

    for i in range(page_start, page_end):
        _render_column_form(i, st.session_state.columns[i], row_count_hint=int(row_count))

    # Navigation buttons — only shown when there are more than one page
    if total_pages > 1:
        nav_l, nav_m, nav_r = st.columns([2, 4, 2])
        with nav_l:
            st.button(
                "◀ 이전 10개",
                disabled=(st.session_state.current_page == 0),
                on_click=_page_prev,
                use_container_width=True,
            )
        with nav_m:
            st.caption(
                f"페이지 {st.session_state.current_page + 1} / {total_pages}  "
                f"({page_start + 1}–{page_end} / 전체 {total_cols}개 컬럼)",
            )
        with nav_r:
            st.button(
                "다음 10개 ▶",
                disabled=(st.session_state.current_page >= total_pages - 1),
                on_click=_page_next,
                use_container_width=True,
            )

    if st.button("+ 컬럼 추가", type="secondary"):
        st.session_state.columns.append(_new_column(len(st.session_state.columns) + 1))
        # Jump to the last page so the new column is immediately visible
        new_total = len(st.session_state.columns)
        st.session_state.current_page = (new_total - 1) // _COLS_PER_PAGE
        st.rerun()

    st.divider()

    # ── YAML spec preview ─────────────────────────────────────────────────────
    with st.expander("YAML 스펙 미리보기"):
        try:
            preview_spec = _build_spec_dict(
                purpose=purpose or "(입력 필요)",
                usage=usage or "(입력 필요)",
                data_context=data_context or "(입력 필요)",
                row_count=int(row_count),
                seed=seed,
                output_format=output_format,
            )
            st.code(
                yaml.dump(preview_spec, allow_unicode=True, default_flow_style=False, sort_keys=False),
                language="yaml",
            )
        except Exception as exc:
            st.warning(f"YAML 미리보기 오류: {exc}")

    st.divider()

    # ── Generate button ───────────────────────────────────────────────────────
    if st.button("⚡ 데이터 생성", type="primary", use_container_width=True):
        for field, label in [(purpose, "데이터 목적"), (usage, "사용 용도"), (data_context, "데이터 컨텍스트")]:
            if not field.strip():
                st.error(f"'{label}'을 입력해주세요.")
                st.stop()
        if not st.session_state.columns:
            st.error("최소 1개의 컬럼을 추가해주세요.")
            st.stop()

        spec_dict = _build_spec_dict(
            purpose=purpose.strip(),
            usage=usage.strip(),
            data_context=data_context.strip(),
            row_count=int(row_count),
            seed=seed,
            output_format=output_format,
        )

        val_ph = st.empty()
        with val_ph.container():
            st.info("스펙 검증 중...")
            try:
                input_spec = InputValidator().validate(spec_dict)
                SemanticValidator().validate(input_spec)
                PIIFilter().scan_input_spec(input_spec)
            except VDGValidationError as exc:
                _render_validation_error(exc)
                st.stop()
            except VDGError as exc:
                st.error(f"오류: {exc}")
                st.stop()
        val_ph.success("✅ 스키마 · 시맨틱 · PII 검증 통과")

        resolved_seed = SeedManager().resolve(input_spec.seed)
        st.caption(f"사용 시드: `{resolved_seed}`")
        # Q-004: counts 모드 컬럼 여부를 session_state에 저장 → Step 3 경고 표시용
        st.session_state.has_counts_cols = any(
            col.counts is not None for col in input_spec.column_definitions
        )

        try:
            preview_rows, output_path = _run_generation(
                spec=input_spec,
                seed=resolved_seed,
                output_dir=Path(output_dir),
                chunk_size=int(chunk_size),
            )
            st.session_state.preview_rows = preview_rows
            st.session_state.output_path = str(output_path)
            st.success(f"✅ {int(row_count):,}행 생성 완료 → `{output_path}`")
            # Work 3: when API key is absent, warn about any llm/hybrid columns
            # that were silently downgraded to rule-based generation.
            if not os.environ.get("ANTHROPIC_API_KEY"):
                fallback_cols = _llm_fallback_columns(input_spec)
                if fallback_cols:
                    st.warning(
                        "일부 컬럼(들)은 API 키가 없어 규칙 기반으로 대체 생성되었습니다: "
                        + ", ".join(f"`{c}`" for c in fallback_cols)
                    )
        except VDGError as exc:
            st.error(f"생성 오류: {exc}")
            st.stop()
        except Exception as exc:
            st.error(f"예상치 못한 오류: {exc}")
            st.stop()

    # ── Step 3: Result preview ────────────────────────────────────────────────
    if st.session_state.preview_rows:
        st.divider()
        st.subheader("3. 결과 미리보기 (첫 20행)")
        # Q-004: counts 모드 컬럼이 있으면 미리보기와 본 생성 첫 N행이 다를 수 있음을 경고
        if st.session_state.get("has_counts_cols", False):
            st.warning(
                "⚠ 이 스펙은 counts 모드 컬럼을 포함하여 미리보기가 본 생성과 일치하지 않을 수 있습니다"
            )
        st.dataframe(st.session_state.preview_rows, use_container_width=True)

        out_path = Path(st.session_state.output_path or "")
        if out_path.exists():
            with open(out_path, "rb") as fp:
                mime = "text/csv" if out_path.suffix == ".csv" else "text/markdown"
                st.download_button(
                    label=f"파일 다운로드 ({out_path.name})",
                    data=fp.read(),
                    file_name=out_path.name,
                    mime=mime,
                )

    # ── 데이터 사전 내보내기 ──────────────────────────────────────────────────
    _render_export_section(
        purpose=purpose,
        usage=usage,
        data_context=data_context,
        row_count=int(row_count),
        seed=seed,
        output_format=output_format,
    )


# ---------------------------------------------------------------------------
# Data Dictionary Export section
# ---------------------------------------------------------------------------

import json as _json


@st.cache_data(show_spinner=False)
def _cached_exports(spec_json: str, name: str) -> dict[str, bytes]:
    """Generate all 4 export formats, cached by spec content + document name."""
    spec = _json.loads(spec_json)
    return {
        "yaml": to_yaml(spec),
        "md":   to_markdown(spec, name),
        "docx": to_docx(spec, name),
        "pdf":  to_pdf(spec, name),
    }


def _render_export_section(
    *,
    purpose: str,
    usage: str,
    data_context: str,
    row_count: int,
    seed: int | None,
    output_format: str,
) -> None:
    st.divider()
    st.markdown(
        "<h3 style='color:#E6007E'>📝 데이터 사전 및 설정 내보내기</h3>",
        unsafe_allow_html=True,
    )

    has_spec = (
        purpose.strip()
        and usage.strip()
        and data_context.strip()
        and bool(st.session_state.columns)
    )

    if not has_spec:
        st.info(
            "데이터셋 정보(목적·용도·컨텍스트)와 최소 1개 컬럼을 입력하면 "
            "내보내기 버튼이 활성화됩니다."
        )
        return

    doc_name = st.text_input(
        "문서 제목 (파일명)",
        value="VDG_DataDictionary",
        key="export_doc_name",
        placeholder="저장될 파일명 및 문서 내부 제목",
        help="4가지 포맷 모두 이 이름을 기반으로 저장됩니다.",
    )
    doc_name = doc_name.strip() or "VDG_DataDictionary"

    spec_dict = _build_spec_dict(
        purpose=purpose.strip(),
        usage=usage.strip(),
        data_context=data_context.strip(),
        row_count=row_count,
        seed=seed,
        output_format=output_format,
    )

    try:
        spec_json = _json.dumps(spec_dict, ensure_ascii=False, default=str, sort_keys=True)
        exports = _cached_exports(spec_json, doc_name)
    except Exception as exc:
        st.warning(f"문서 생성 중 오류: {exc}")
        return

    c1, c2, c3, c4 = st.columns(4)
    with c1:
        st.download_button(
            label="📄 YAML",
            data=exports["yaml"],
            file_name=f"{doc_name}.yaml",
            mime="text/yaml",
            use_container_width=True,
            help="기계 가독형 스펙 파일 — AI 에이전트에 전달",
        )
    with c2:
        st.download_button(
            label="📋 Markdown",
            data=exports["md"],
            file_name=f"{doc_name}.md",
            mime="text/markdown",
            use_container_width=True,
            help="GitHub / Notion에서 바로 렌더링 가능",
        )
    with c3:
        st.download_button(
            label="📝 Word (.docx)",
            data=exports["docx"],
            file_name=f"{doc_name}.docx",
            mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            use_container_width=True,
            help="MS Word 형식 — 사내 공유 문서용",
        )
    with c4:
        st.download_button(
            label="📕 PDF",
            data=exports["pdf"],
            file_name=f"{doc_name}.pdf",
            mime="application/pdf",
            use_container_width=True,
            help="PDF — 최종 배포 및 인쇄용 (한글 지원)",
        )
    st.caption(
        "YAML은 다른 AI 에이전트가 데이터 스펙을 완전히 이해하는 데 사용됩니다. "
        "PDF는 한글 폰트(맑은 고딕/NanumGothic)가 자동 감지됩니다."
    )


if __name__ == "__main__":
    main()
