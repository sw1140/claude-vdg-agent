"""Bulk-import: CSV  →  VDG workspace dict.

Template layout (CSV)
---------------------
Row 1 : machine keys  (COL_KEYS)
Row 2 : guide labels  (skipped during parse)
Row 3+: one column spec per row
"""

from __future__ import annotations

import io
import re
from typing import Any

# ---------------------------------------------------------------------------
# Header definitions
# ---------------------------------------------------------------------------

DATASET_FIELDS: list[tuple[str, str, str]] = [
    ("purpose",       "데이터 목적 *",               "예: 고객 데이터 SQL 모델 단위 테스트"),
    ("usage",         "사용 용도 *",                 "예: 집계 쿼리를 합성 데이터로 검증"),
    ("data_context",  "데이터 컨텍스트 *",             "예: 2025년 기업 고객 거래 내역"),
    ("row_count",     "생성 행 수 *",                 "1 이상의 정수  (예: 1000)"),
    ("output_format", "출력 포맷 (csv/markdown)",     "csv 또는 markdown"),
    ("seed",          "랜덤 시드 (선택)",              "정수 또는 빈칸 → 자동 생성"),
]

# (key, guide text shown in row 2)
COL_KEYS: list[str] = [
    "column_name", "dtype", "description",
    "nullable", "nullable_ratio",
    "dist_mode", "min_value", "max_value", "mean", "std_dev", "quantiles",
    "categories", "distribution", "counts",
    "faker_provider", "start_month", "end_month",
    "min_length", "max_length",
    "depends_on", "conditions",          # conditional_numeric 전용
]

COL_GUIDES: dict[str, str] = {
    "column_name":    "영문/밑줄로 시작 (예: order_id)",
    "dtype":          "integer|float|string|date|datetime|boolean|categorical|faker|month_key",
    "description":    "컬럼 설명 (자유 입력)",
    "nullable":       "TRUE / FALSE",
    "nullable_ratio": "0.0 ~ 1.0  (예: 0.05)",
    "dist_mode":      "uniform | normal | quantile  ← integer/float 전용",
    "min_value":      "최솟값 (uniform 범위 / 정규·분위수 클리핑)",
    "max_value":      "최댓값 (uniform 범위 / 정규·분위수 클리핑)",
    "mean":           "평균값 ← dist_mode=normal 전용",
    "std_dev":        "표준편차 ← dist_mode=normal 전용",
    "quantiles":      "분위수 배열 쉼표구분 (예: 100,500,1000,5000,50000)",
    "categories":     "카테고리 목록 쉼표구분 (예: 서울,경기,부산,기타)",
    "distribution":   "카테고리:비율 쉼표구분 (예: 서울:0.4,경기:0.3,부산:0.2,기타:0.1)",
    "counts":         "카테고리:건수 쉼표구분 (예: 서울:400,경기:300,부산:200,기타:100)",
    "faker_provider": "company|name|last_name|first_name|address|phone_number|email|job|city",
    "start_month":    "시작 월 YYYYMM ← month_key 전용  (예: 202501)",
    "end_month":      "종료 월 YYYYMM ← month_key 전용  (예: 202512)",
    "min_length":     "최소 문자 길이 ← string 전용",
    "max_length":     "최대 문자 길이 ← string 전용",
    "depends_on":     "기준 컬럼명 ← conditional_numeric 전용  (예: cust_type)",
    "conditions":     "카테고리:최솟값~최댓값 | 구분자 ← conditional_numeric 전용  (예: SOHO:1~9 | SME:10~299 | Enterprise:300~10000)",
}

# Example rows in the template (Columns sheet, rows 3-8)
_EXAMPLE_ROWS: list[list[str]] = [
    # column_name  dtype         description       null   ratio  dist_mode  min   max   mean  std  quantiles                    categories        distribution                          counts                             faker_provider  start   end     minl  maxl
    ["month_key",  "month_key",  "YYYYMM 기준 월 키", "FALSE","0",    "",        "",   "",   "",   "",  "",                          "",               "",                                   "",                                "",             "202501","202512","",  "", "",         ""],
    ["company",    "faker",      "고객사 법인명",      "TRUE", "0.02", "",        "",   "",   "",   "",  "",                          "",               "",                                   "",                                "company",      "",     "",     "",  "", "",         ""],
    ["age",        "integer",    "나이(세)",           "FALSE","0",    "normal",  "18", "65", "35", "10","",                          "",               "",                                   "",                                "",             "",     "",     "",  "", "",         ""],
    ["score",      "float",      "점수",               "TRUE", "0.05", "quantile","",   "",   "",   "",  "0.1,1.0,5.0,20.0,100.0",    "",               "",                                   "",                                "",             "",     "",     "",  "", "",         ""],
    ["region",     "categorical","지역 구분",          "FALSE","0",    "",        "",   "",   "",   "",  "",                          "서울,경기,부산,기타","",                                "서울:400,경기:300,부산:200,기타:100",  "",             "",     "",     "",  "", "",         ""],
    ["memo",       "string",     "비고",               "TRUE", "0.1",  "",        "",   "",   "",   "",  "",                          "",               "",                                   "",                                "",             "",     "",     "5",  "50","",         ""],
    ["emp_count",  "conditional_numeric","직원 수 (조건부)", "FALSE","0", "",     "",   "",   "",   "",  "",                          "",               "",                                   "",                                "",             "",     "",     "",  "", "region",   "SOHO:1~9 | SME:10~299 | Enterprise:300~10000"],
]


# ---------------------------------------------------------------------------
# Template generator
# ---------------------------------------------------------------------------

def generate_template() -> bytes:
    """Return a UTF-8-BOM CSV template for bulk column import.

    Row 1 : COL_KEYS  (machine-readable header)
    Row 2 : COL_GUIDES (guide text — skipped by parser)
    Row 3+: _EXAMPLE_ROWS (example column specs)

    Encoded as utf-8-sig so Excel opens it correctly on Korean Windows.
    """
    import csv

    buf = io.StringIO()
    writer = csv.writer(buf)

    writer.writerow(COL_KEYS)
    writer.writerow([COL_GUIDES.get(k, "") for k in COL_KEYS])
    for row_vals in _EXAMPLE_ROWS:
        padded = list(row_vals) + [""] * len(COL_KEYS)
        writer.writerow(padded[: len(COL_KEYS)])

    return buf.getvalue().encode("utf-8-sig")


# ---------------------------------------------------------------------------
# Parser helpers
# ---------------------------------------------------------------------------

_VALID_DTYPES = frozenset({
    "integer", "float", "string", "date", "datetime",
    "boolean", "categorical", "faker", "month_key",
    "conditional_numeric",
})

_DIST_MODE_MAP: dict[str, str] = {
    "uniform":  "균등 분포 (Uniform)",
    "normal":   "정규 분포 (Normal)",
    "quantile": "분위수 분포 (Quantile)",
}

_FAKER_PROVIDER_MAP: dict[str, str] = {
    "company":      "회사명 (company)",
    "name":         "사람 이름 (name)",
    "last_name":    "성(姓) (last_name)",
    "first_name":   "이름(名) (first_name)",
    "address":      "주소 (address)",
    "phone_number": "전화번호 (phone_number)",
    "email":        "이메일 (email)",
    "job":          "직업/직종 (job)",
    "city":         "도시명 (city)",
}

_VALID_COL_NAME_RE = re.compile(r'^[A-Za-z_][A-Za-z0-9_]*$')


# ---------------------------------------------------------------------------
# Conditions text parser  (shared with app.py)
# ---------------------------------------------------------------------------

def parse_conditions_text(text: str) -> dict[str, dict[str, float]]:
    """Parse ``'CAT:min~max | CAT:min~max'`` → ``{cat: {min: x, max: y}}``.

    Rules
    -----
    * Segments are split on ``|`` (pipe).
    * Each segment must contain a ``:`` separating the category name from the range.
    * The range can be ``min~max``, ``min~`` (no upper bound), or ``~max`` (no lower bound).
    * Numeric values are coerced to ``float``.  Non-numeric tokens are silently skipped.
    * Category names are stripped of whitespace.

    Examples
    --------
    ``"SOHO:1~9 | SME:10~299 | Enterprise:300~10000"``
    → ``{"SOHO": {"min": 1.0, "max": 9.0}, "SME": {"min": 10.0, "max": 299.0}, ...}``
    """
    result: dict[str, dict[str, float]] = {}
    for segment in text.split("|"):
        segment = segment.strip()
        if ":" not in segment:
            continue
        cat, _, range_str = segment.partition(":")
        cat = cat.strip()
        if not cat:
            continue
        cond: dict[str, float] = {}
        range_str = range_str.strip()
        if "~" in range_str:
            lo_s, _, hi_s = range_str.partition("~")
            try:
                if lo_s.strip():
                    cond["min"] = float(lo_s.strip())
            except ValueError:
                pass
            try:
                if hi_s.strip():
                    cond["max"] = float(hi_s.strip())
            except ValueError:
                pass
        if cond:
            result[cat] = cond
    return result


def _s(val: Any, default: str = "") -> str:
    """Return a clean string or default."""
    if val is None:
        return default
    s = str(val).strip()
    return default if s.lower() == "nan" else s


def _f(val: Any) -> float | None:
    v = _s(val)
    if not v:
        return None
    try:
        return float(v)
    except ValueError:
        return None


def _i(val: Any) -> int | None:
    v = _s(val)
    if not v:
        return None
    try:
        return int(float(v))
    except ValueError:
        return None


def _b(val: Any, default: bool = True) -> bool:
    v = _s(val).upper()
    if v in ("FALSE", "F", "0", "NO", "아니오"):
        return False
    if v in ("TRUE", "T", "1", "YES", "예"):
        return True
    return default


def _parse_col_row(row: dict[str, Any]) -> dict[str, Any] | None:
    """Convert one Excel/CSV row to a column state dict (compatible with _restore_col).

    Returns None for blank or guide rows.
    """
    col_name = _s(row.get("column_name", ""))
    if not col_name or not _VALID_COL_NAME_RE.match(col_name):
        return None

    dtype = _s(row.get("dtype", "integer")).lower()
    if dtype not in _VALID_DTYPES:
        dtype = "integer"

    state: dict[str, Any] = {
        "name":          col_name,
        "dtype":         dtype,
        "description":   _s(row.get("description", "")),
        "nullable":      _b(row.get("nullable"), True),
        "nullable_ratio": float(_s(row.get("nullable_ratio", "0")) or "0"),
    }

    if dtype in ("integer", "float"):
        dm_raw = _s(row.get("dist_mode", "uniform")).lower()
        if dm_raw not in _DIST_MODE_MAP:
            dm_raw = "uniform"
        state["dist_mode"] = [_DIST_MODE_MAP[dm_raw]]

        lo = _f(row.get("min_value"))
        hi = _f(row.get("max_value"))
        mn = _f(row.get("mean"))
        sd = _f(row.get("std_dev"))

        # Bounds/clipping shared across all modes
        state["uni_min"]   = lo
        state["uni_max"]   = hi
        state["norm_min"]  = lo
        state["norm_max"]  = hi
        state["q_min"]     = lo
        state["q_max"]     = hi
        state["norm_mean"] = mn if mn is not None else 0.0
        state["norm_std"]  = sd if sd is not None else 1.0

        q_raw = _s(row.get("quantiles", "")).replace(" ", "")
        state["q_text"] = q_raw

    elif dtype == "string":
        state["min_length"] = _i(row.get("min_length")) or 5
        state["max_length"] = _i(row.get("max_length")) or 10

    elif dtype == "categorical":
        counts_raw = _s(row.get("counts", ""))
        dist_raw   = _s(row.get("distribution", ""))
        cats_raw   = _s(row.get("categories", ""))

        if counts_raw:
            # Priority 1: exact counts  →  "cat:N,cat:N" → "cat:N\ncat:N"
            lines = [p.strip() for p in counts_raw.split(",") if ":" in p.strip()]
            state["cat_mode"] = "정확한 건수"
            state["cat_text"] = "\n".join(lines)
        elif dist_raw:
            # Priority 2: probability distribution  →  "cat:r,cat:r"
            lines = [p.strip() for p in dist_raw.split(",") if ":" in p.strip()]
            state["cat_mode"] = "확률 비율 (0~1)"
            state["cat_text"] = "\n".join(lines)
        else:
            # Priority 3: uniform  →  "서울,경기,..."
            cats = [c.strip() for c in cats_raw.split(",") if c.strip()]
            state["cat_mode"] = "균등 분포"
            state["cat_text"] = "\n".join(cats)

    elif dtype == "faker":
        prov = _s(row.get("faker_provider", "company")).lower()
        state["faker_provider"] = _FAKER_PROVIDER_MAP.get(prov, "회사명 (company)")

    elif dtype == "month_key":
        state["start_month"] = _i(row.get("start_month")) or 202601
        state["end_month"]   = _i(row.get("end_month"))   or 202612

    elif dtype == "conditional_numeric":
        state["depends_on"] = _s(row.get("depends_on", ""))
        # Parse the pipe-separated conditions string into a conditions text
        # that _restore_col can directly put into col_conditions_{uid}.
        cond_raw = _s(row.get("conditions", ""))
        state["conditions_text"] = cond_raw  # kept as-is; the UI widget stores the raw string

    return state


def _df_to_col_states(df) -> list[dict[str, Any]]:
    """Convert a pandas DataFrame of column rows → list of state dicts."""
    results = []
    for _, row in df.iterrows():
        state = _parse_col_row(row.to_dict())
        if state:
            results.append(state)
    return results


# ---------------------------------------------------------------------------
# Public parse entry point
# ---------------------------------------------------------------------------

def parse_upload(data: bytes, filename: str) -> dict[str, Any]:
    """Parse an uploaded .xlsx or .csv file → workspace dict.

    Returns::
        {
          "meta":    { purpose, usage, data_context, row_count, output_format, seed },
          "columns": [ column_state_dict, ... ],
        }
    """
    import pandas as pd

    fname = filename.lower()

    if fname.endswith(".csv"):
        # utf-8-sig strips BOM from our template; falls back to cp949 for
        # Korean Windows-native CSV files that weren't generated by VDG.
        for enc in ("utf-8-sig", "utf-8", "cp949"):
            try:
                df = pd.read_csv(io.BytesIO(data), encoding=enc)
                break
            except Exception:
                continue
        else:
            df = pd.read_csv(io.BytesIO(data))
        # Drop guide row if present (column_name not a valid identifier)
        if not df.empty:
            first_cn = _s(df.iloc[0].get("column_name", ""))
            if first_cn and not _VALID_COL_NAME_RE.match(first_cn):
                df = df.iloc[1:].reset_index(drop=True)
        return {"meta": {}, "columns": _df_to_col_states(df)}

    # ── Excel (.xlsx only, openpyxl engine hard-coded) ───────────────────────
    xl = pd.ExcelFile(io.BytesIO(data), engine="openpyxl")
    meta: dict[str, Any] = {}
    col_rows: list[dict[str, Any]] = []

    if "Dataset" in xl.sheet_names:
        df_meta = xl.parse("Dataset", header=0)
        for _, row in df_meta.iterrows():
            field = _s(row.iloc[0] if len(row) > 0 else "")
            value = row.iloc[1] if len(row) > 1 else ""
            if field and field.lower() not in ("field", "nan"):
                meta[field] = value

    if "Columns" in xl.sheet_names:
        df_cols = xl.parse("Columns", header=0)
        # Row 2 (guide) always has non-identifier text in column_name → skip automatically
        # _parse_col_row returns None for any row whose column_name fails the identifier check
        col_rows = _df_to_col_states(df_cols)

    return {"meta": meta, "columns": col_rows}


__all__ = ["generate_template", "parse_upload", "parse_conditions_text",
           "COL_KEYS", "DATASET_FIELDS"]