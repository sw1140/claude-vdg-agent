"""Data-dictionary export: YAML, Markdown, Word (.docx), PDF.

Korean PDF strategy
-------------------
fpdf2 needs a TTF font file that covers the Hangul Unicode block (U+AC00-D7A3).
Priority order:
  1. C:\\Windows\\Fonts\\malgun.ttf  — always present on Windows 10/11
  2. NanumGothic.ttf in several Linux package paths  (apt fonts-nanum)
  3. Project-local assets/fonts/NanumGothic.ttf  (optional bundle)
  4. Fallback: fpdf2 core Helvetica + latin-1 safe text  (no crash, no Korean)
"""

from __future__ import annotations

import io
import os
from pathlib import Path
from typing import Any

# ---------------------------------------------------------------------------
# Korean font discovery
# ---------------------------------------------------------------------------

_FONT_CANDIDATES: list[str] = [
    r"C:\Windows\Fonts\malgun.ttf",
    r"C:\Windows\Fonts\NanumGothic.ttf",
    "/usr/share/fonts/truetype/nanum/NanumGothic.ttf",
    "/usr/share/fonts/truetype/nanum/NanumBarunGothic.ttf",
    "/usr/share/fonts/nanum/NanumGothic.ttf",
    str(Path(__file__).parents[3] / "assets" / "fonts" / "NanumGothic.ttf"),
]


def _find_korean_font() -> str | None:
    for p in _FONT_CANDIDATES:
        if os.path.exists(p):
            return p
    return None


# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------

_DTYPE_LABELS: dict[str, str] = {
    "integer":    "정수 (integer)",
    "float":      "실수 (float)",
    "string":     "문자열 (string)",
    "datetime":   "날짜시간 (datetime)",
    "date":       "날짜 (date)",
    "boolean":    "불리언 (boolean)",
    "categorical": "카테고리 (categorical)",
    "faker":               "Faker 한국어 (faker)",
    "month_key":           "월 키 YYYYMM (month_key)",
    "conditional_numeric": "조건부 수치형 (conditional_numeric)",
}

_FAKER_LABELS: dict[str, str] = {
    "company": "회사명", "name": "사람 이름", "last_name": "성(姓)",
    "first_name": "이름(名)", "address": "주소", "phone_number": "전화번호",
    "email": "이메일", "job": "직업", "city": "도시명",
}


def _dtype_label(dtype: str) -> str:
    return _DTYPE_LABELS.get(dtype, dtype)


def _col_params(col: dict[str, Any]) -> list[tuple[str, str]]:
    """Return [(label, value)] pairs for ALL dtype-specific parameters.

    Covers mixture components, normal distribution, quantiles, categorical
    distributions/counts, faker providers, and month_key ranges — nothing omitted.
    """
    dtype = col.get("dtype", "")
    params: list[tuple[str, str]] = []

    if dtype in ("integer", "float"):
        if col.get("mixture"):
            # ── 혼합 분포 (Mixture) ──────────────────────────────────────────
            comps = col["mixture"]
            # Normalise weights for display
            total_w = sum(float(c.get("weight", 1)) for c in comps) or 1.0
            for i, c in enumerate(comps, 1):
                dt   = c.get("dist_type", "")
                w    = float(c.get("weight", 1))
                pct  = w / total_w
                params.append((f"혼합 {i} 분포", f"{dt}  |  가중치 {w} ({pct:.1%})"))
                # Per-component params
                if dt == "uniform":
                    lo = c.get("min_value")
                    hi = c.get("max_value")
                    params.append((
                        f"  ↳ 균등 범위",
                        f"{lo if lo is not None else '기본값'} ~ {hi if hi is not None else '기본값'}",
                    ))
                elif dt == "normal":
                    params.append((f"  ↳ 평균 (mean)", str(c.get("mean", ""))))
                    params.append((f"  ↳ 표준편차 (std_dev)", str(c.get("std_dev", ""))))
                    lo = c.get("min_value")
                    hi = c.get("max_value")
                    if lo is not None or hi is not None:
                        params.append((
                            f"  ↳ 클리핑 범위",
                            f"{lo if lo is not None else '없음'} ~ {hi if hi is not None else '없음'}",
                        ))
                elif dt == "quantile":
                    qs = c.get("quantiles", [])
                    params.append((f"  ↳ 분위수 배열", ", ".join(str(q) for q in qs)))
                    lo = c.get("min_value")
                    hi = c.get("max_value")
                    if lo is not None or hi is not None:
                        params.append((
                            f"  ↳ 클리핑 범위",
                            f"{lo if lo is not None else '없음'} ~ {hi if hi is not None else '없음'}",
                        ))

        elif col.get("quantiles"):
            # ── 분위수 분포 ──────────────────────────────────────────────────
            qs = col["quantiles"]
            params.append(("분포 방식", "분위수 (Quantile)"))
            params.append(("분위수 배열", ", ".join(str(q) for q in qs)))
            params.append(("분위수 개수", f"{len(qs)}개  (p0 ~ p100 등간격)"))
            lo = col.get("min_value")
            hi = col.get("max_value")
            params.append((
                "클리핑 범위",
                f"{lo if lo is not None else '없음'} ~ {hi if hi is not None else '없음'}",
            ))

        elif col.get("mean") is not None:
            # ── 정규 분포 ────────────────────────────────────────────────────
            params.append(("분포 방식", "정규 분포 (Normal)"))
            params.append(("평균 (mean)", str(col["mean"])))
            if col.get("std_dev") is not None:
                params.append(("표준편차 (std_dev)", str(col["std_dev"])))
            if col.get("median") is not None:
                params.append(("중앙값 (median, 참고)", str(col["median"])))
            lo = col.get("min_value")
            hi = col.get("max_value")
            params.append((
                "클리핑 범위",
                f"{lo if lo is not None else '없음'} ~ {hi if hi is not None else '없음'}",
            ))

        else:
            # ── 균등 분포 ────────────────────────────────────────────────────
            params.append(("분포 방식", "균등 분포 (Uniform)"))
            lo = col.get("min_value")
            hi = col.get("max_value")
            params.append(("최솟값", str(lo) if lo is not None else "기본값 (int=0, float=0.0)"))
            params.append(("최댓값", str(hi) if hi is not None else "기본값 (int=100, float=1.0)"))

    elif dtype == "string":
        params.append(("최소 길이 (min_length)", str(col.get("min_length", 5))))
        params.append(("최대 길이 (max_length)", str(col.get("max_length", 10))))

    elif dtype == "categorical":
        if col.get("counts"):
            cnt_items = list(col["counts"].items())
            params.append(("분배 방식", f"정확한 건수 지정 (총 {sum(col['counts'].values()):,}건)"))
            for k, v in cnt_items[:12]:
                params.append((f"  {k}", f"{v:,}건"))
            if len(cnt_items) > 12:
                params.append(("  (이하 생략)", f"…{len(cnt_items) - 12}개 더"))
        elif col.get("distribution"):
            dist_items = list(col["distribution"].items())
            params.append(("분배 방식", "확률 비율 (Distribution)"))
            for k, v in dist_items[:12]:
                params.append((f"  {k}", f"{float(v):.1%}"))
            if len(dist_items) > 12:
                params.append(("  (이하 생략)", f"…{len(dist_items) - 12}개 더"))
        elif col.get("categories"):
            cats = col["categories"]
            params.append(("분배 방식", "균등 분포"))
            joined = ", ".join(cats[:15])
            if len(cats) > 15:
                joined += f" 외 {len(cats) - 15}개"
            params.append(("카테고리 목록", joined))
            params.append(("카테고리 수", f"{len(cats)}개"))

    elif dtype == "faker":
        prov = col.get("faker_provider", "")
        params.append(("Faker Provider", f"{_FAKER_LABELS.get(prov, prov)} ({prov})"))
        params.append(("로케일", "ko_KR (한국어)"))

    elif dtype == "month_key":
        start = col.get("start_month", 202401)
        end   = col.get("end_month",   202412)
        sy, sm = divmod(start, 100)
        ey, em = divmod(end, 100)
        cnt = (ey - sy) * 12 + (em - sm) + 1
        params.append(("시작 월 (start_month)", str(start)))
        params.append(("종료 월 (end_month)",   str(end)))
        params.append(("생성 가능 월 수",        f"{cnt}개"))

    elif dtype == "conditional_numeric":
        params.append(("기준 컬럼 (depends_on)", col.get("depends_on") or "—"))
        conditions = col.get("conditions", {})
        if conditions:
            params.append(("조건 수", f"{len(conditions)}개"))
            for cat, cond in list(conditions.items())[:15]:
                lo = cond.get("min")
                hi = cond.get("max")
                range_str = (
                    f"{lo} ~ {hi}" if lo is not None and hi is not None
                    else (f"{lo} ~" if lo is not None else f"~ {hi}")
                )
                params.append((f"  {cat}", range_str))
            if len(conditions) > 15:
                params.append(("  (이하 생략)", f"…{len(conditions) - 15}개 더"))

    return params


# ---------------------------------------------------------------------------
# YAML export
# ---------------------------------------------------------------------------

def to_yaml(spec_dict: dict[str, Any]) -> bytes:
    import yaml
    return yaml.dump(
        spec_dict,
        allow_unicode=True,
        default_flow_style=False,
        sort_keys=False,
    ).encode("utf-8")


# ---------------------------------------------------------------------------
# Markdown export
# ---------------------------------------------------------------------------

def to_markdown(spec_dict: dict[str, Any], dataset_name: str = "VDG_DataDictionary") -> bytes:
    L: list[str] = []
    a = L.append

    a(f"# 데이터 사전 — {dataset_name}")
    a("")
    a("> 이 문서는 VDG Agent에 의해 자동 생성된 데이터 명세서입니다.")
    a("")

    # ── 1. 데이터셋 기본 정보 ────────────────────────────────────────────────
    a("## 1. 데이터셋 기본 정보")
    a("")
    a("| 항목 | 내용 |")
    a("|:-----|:-----|")
    a(f"| 데이터 목적 | {spec_dict.get('purpose', '')} |")
    a(f"| 사용 용도 | {spec_dict.get('usage', '')} |")
    a(f"| 데이터 컨텍스트 | {spec_dict.get('data_context', '')} |")
    a(f"| 생성 행 수 | {spec_dict.get('row_count', 0):,}행 |")
    a(f"| 출력 포맷 | {spec_dict.get('output_format', 'csv').upper()} |")
    seed = spec_dict.get("seed")
    a(f"| 랜덤 시드 | {seed if seed is not None else '자동 생성'} |")
    a(f"| 컬럼 수 | {spec_dict.get('column_count', 0)}개 |")
    a("")

    # ── 2. 컬럼 요약 ────────────────────────────────────────────────────────
    a("## 2. 컬럼 요약")
    a("")
    a("| # | 컬럼명 | 데이터 타입 | 설명 (Data Dictionary) | NULL 허용 | NULL 비율 |")
    a("|:-:|:-------|:-----------|:-----------------------|:--------:|:--------:|")
    for i, col in enumerate(spec_dict.get("column_definitions", []), 1):
        name = col.get("name", "")
        dtype = _dtype_label(col.get("dtype", ""))
        desc = col.get("description") or "—"
        nullable = "✅" if col.get("nullable", True) else "❌"
        ratio = f"{col.get('nullable_ratio', 0.0):.1%}"
        a(f"| {i} | `{name}` | {dtype} | {desc} | {nullable} | {ratio} |")
    a("")

    # ── 3. 컬럼 상세 명세 ───────────────────────────────────────────────────
    a("## 3. 컬럼 상세 명세")
    a("")
    for i, col in enumerate(spec_dict.get("column_definitions", []), 1):
        name = col.get("name", "")
        dtype = col.get("dtype", "")
        a(f"### {i}. `{name}` — {_dtype_label(dtype)}")
        a("")
        if col.get("description"):
            a(f"> **설명 (Data Dictionary):** {col['description']}")
            a("")
        params = _col_params(col)
        if params:
            a("| 파라미터 | 값 |")
            a("|:---------|:---|")
            for lbl, val in params:
                a(f"| {lbl} | {val} |")
            a("")
        a(f"- **NULL 허용:** {'예' if col.get('nullable', True) else '아니오'}")
        a(f"- **NULL 비율:** {col.get('nullable_ratio', 0.0):.1%}")
        a("")

    return "\n".join(L).encode("utf-8")


# ---------------------------------------------------------------------------
# Word (.docx) export
# ---------------------------------------------------------------------------

def to_docx(spec_dict: dict[str, Any], dataset_name: str = "VDG_DataDictionary") -> bytes:
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Cm, RGBColor

    # A4 usable width = 21 - 2×2.54 ≈ 15.9 cm
    # All column-width lists must sum to ≤ 15.9 cm.
    KV_WIDTHS   = [3.5, 12.4]                  # 2-col KV: label + value
    SUM_WIDTHS  = [0.8, 2.8, 3.5, 7.3, 1.5]   # 5-col summary
    PARAM_WIDTHS = [3.5, 12.4]                  # 2-col detail params

    LGU_PINK_HEX = "E6007E"

    def _fix_table(table, widths_cm: list[float]) -> None:
        """Lock column widths and disable Word's AutoFit."""
        tblPr = table._tbl.tblPr

        # Fixed layout (prevents AutoFit from overriding our widths)
        lay = OxmlElement("w:tblLayout")
        lay.set(qn("w:type"), "fixed")
        tblPr.append(lay)

        # Declare total table width in twips (1 cm ≈ 567 twips)
        tblW = OxmlElement("w:tblW")
        tblW.set(qn("w:w"), str(int(sum(widths_cm) * 567)))
        tblW.set(qn("w:type"), "dxa")
        tblPr.append(tblW)

        # Apply fixed width to every cell in every row
        for row in table.rows:
            for cell, w in zip(row.cells, widths_cm):
                cell.width = Cm(w)

    def _header_cell(cell, text: str) -> None:
        """Write bold white text on LGU+ pink background."""
        para = cell.paragraphs[0]
        para.clear()
        run = para.add_run(text)
        run.bold = True
        run.font.color.rgb = RGBColor(255, 255, 255)

        tcPr = cell._tc.get_or_add_tcPr()
        shd = OxmlElement("w:shd")
        shd.set(qn("w:val"), "clear")
        shd.set(qn("w:color"), "auto")
        shd.set(qn("w:fill"), LGU_PINK_HEX)
        tcPr.append(shd)

    def _label_cell(cell, text: str) -> None:
        """Write bold text on light gray background."""
        para = cell.paragraphs[0]
        para.clear()
        run = para.add_run(text)
        run.bold = True

        tcPr = cell._tc.get_or_add_tcPr()
        shd = OxmlElement("w:shd")
        shd.set(qn("w:val"), "clear")
        shd.set(qn("w:color"), "auto")
        shd.set(qn("w:fill"), "F0F0F0")
        tcPr.append(shd)

    # ── Document setup ────────────────────────────────────────────────────────
    doc = Document()
    title = doc.add_heading(f"데이터 사전 — {dataset_name}", level=1)
    title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    sub = doc.add_paragraph("이 문서는 VDG Agent에 의해 자동 생성된 데이터 명세서입니다.")
    sub.alignment = WD_ALIGN_PARAGRAPH.CENTER
    doc.add_paragraph()

    # ── 1. 데이터셋 기본 정보 ────────────────────────────────────────────────
    doc.add_heading("1. 데이터셋 기본 정보", level=2)
    info_rows = [
        ("데이터 목적",    spec_dict.get("purpose", "")),
        ("사용 용도",      spec_dict.get("usage", "")),
        ("데이터 컨텍스트", spec_dict.get("data_context", "")),
        ("생성 행 수",     f"{spec_dict.get('row_count', 0):,}행"),
        ("출력 포맷",      spec_dict.get("output_format", "csv").upper()),
        ("랜덤 시드",
         str(spec_dict["seed"]) if spec_dict.get("seed") is not None else "자동 생성"),
        ("컬럼 수",        f"{spec_dict.get('column_count', 0)}개"),
    ]
    tbl = doc.add_table(rows=1, cols=2)
    tbl.style = "Table Grid"
    _header_cell(tbl.rows[0].cells[0], "항목")
    _header_cell(tbl.rows[0].cells[1], "내용")
    for lbl, val in info_rows:
        r = tbl.add_row().cells
        _label_cell(r[0], lbl)
        r[1].text = str(val)
    _fix_table(tbl, KV_WIDTHS)
    doc.add_paragraph()

    # ── 2. 컬럼 요약 ────────────────────────────────────────────────────────
    doc.add_heading("2. 컬럼 요약", level=2)
    col_defs = spec_dict.get("column_definitions", [])
    if col_defs:
        ctbl = doc.add_table(rows=1, cols=5)
        ctbl.style = "Table Grid"
        for j, h in enumerate(["#", "컬럼명", "데이터 타입", "설명 (Data Dictionary)", "NULL 비율"]):
            _header_cell(ctbl.rows[0].cells[j], h)
        for i, col in enumerate(col_defs, 1):
            r = ctbl.add_row().cells
            r[0].text = str(i)
            r[1].text = col.get("name", "")
            r[2].text = _dtype_label(col.get("dtype", ""))
            r[3].text = col.get("description") or "—"
            r[4].text = f"{col.get('nullable_ratio', 0.0):.1%}"
        _fix_table(ctbl, SUM_WIDTHS)
    doc.add_paragraph()

    # ── 3. 컬럼 상세 명세 ───────────────────────────────────────────────────
    doc.add_heading("3. 컬럼 상세 명세", level=2)
    for i, col in enumerate(col_defs, 1):
        doc.add_heading(
            f"{i}. {col.get('name', '')}  ({_dtype_label(col.get('dtype', ''))})",
            level=3,
        )

        # Description outside the table (allows free-form wrapping)
        if col.get("description"):
            p = doc.add_paragraph()
            p.add_run("설명: ").bold = True
            p.add_run(col["description"])

        # Parameter table
        detail_rows: list[tuple[str, str]] = _col_params(col)
        detail_rows.append((
            "NULL 허용 / 비율",
            f"{'예' if col.get('nullable', True) else '아니오'}  /  "
            f"{col.get('nullable_ratio', 0.0):.1%}",
        ))

        ptbl = doc.add_table(rows=1, cols=2)
        ptbl.style = "Table Grid"
        _header_cell(ptbl.rows[0].cells[0], "파라미터")
        _header_cell(ptbl.rows[0].cells[1], "값")
        for lbl, val in detail_rows:
            r = ptbl.add_row().cells
            _label_cell(r[0], lbl)
            r[1].text = val
        _fix_table(ptbl, PARAM_WIDTHS)
        doc.add_paragraph()

    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


# ---------------------------------------------------------------------------
# PDF export — Korean-safe
# ---------------------------------------------------------------------------

def _find_bold_variant(font_path: str) -> str:
    """Return path to bold variant of a TTF font, falling back to the regular file."""
    p = Path(font_path)
    stem = p.stem.lower()
    candidates: list[Path] = []
    # Malgun Gothic: malgun.ttf → malgunbd.ttf
    if stem == "malgun":
        candidates.append(p.parent / "malgunbd.ttf")
    # NanumGothic: NanumGothic.ttf → NanumGothicBold.ttf
    if "nanum" in stem:
        candidates.append(p.parent / (p.stem + "Bold.ttf"))
    for c in candidates:
        if c.exists():
            return str(c)
    return font_path  # fall back: use regular for bold (no crash, slightly lighter text)


def to_pdf(spec_dict: dict[str, Any], dataset_name: str = "VDG_DataDictionary") -> bytes:
    import logging
    from fpdf import FPDF, FontFace
    from fpdf.enums import TableBordersLayout

    for _lg in ("fpdf.ttfonts", "fontTools", "fontTools.subset", "fontTools.ttLib"):
        logging.getLogger(_lg).setLevel(logging.ERROR)

    font_path = _find_korean_font()
    font_name = "helvetica"

    pdf = FPDF()
    pdf.set_auto_page_break(auto=True, margin=15)

    if font_path:
        try:
            bold_path = _find_bold_variant(font_path)
            pdf.add_font("kr", fname=font_path)
            pdf.add_font("kr", style="B", fname=bold_path)
            font_name = "kr"
        except Exception:
            font_name = "helvetica"

    LGU_PINK = (230, 0, 126)

    def sf(txt: str) -> str:
        """Encode-safe text. No truncation — table() handles wrapping."""
        txt = str(txt)
        if font_name == "helvetica":
            txt = txt.encode("latin-1", errors="replace").decode("latin-1")
        return txt

    def section_header(text: str) -> None:
        pdf.set_font(font_name, style="B", size=11)
        pdf.set_fill_color(*LGU_PINK)
        pdf.set_text_color(255, 255, 255)
        pdf.cell(0, 8, text=sf(text), border=0, fill=True,
                 new_x="LMARGIN", new_y="NEXT")
        pdf.set_text_color(0, 0, 0)
        pdf.ln(2)

    # Usable page width = 210 − 2×10 = 190 mm
    KV_WIDTHS      = (50, 140)               # 2-col KV: 50+140=190
    SUMMARY_WIDTHS = (8, 34, 42, 86, 20)     # 5-col summary: 8+34+42+86+20=190
    PARAM_WIDTHS   = (52, 138)               # 2-col detail: 52+138=190

    HEADER_STYLE = FontFace(
        emphasis="B",
        fill_color=LGU_PINK,
        color=(255, 255, 255),
    )
    LABEL_STYLE = FontFace(emphasis="B", fill_color=(245, 245, 245))

    # Common table() kwargs to avoid repetition
    def _tbl_kw(col_widths: tuple, has_header: bool = True) -> dict:
        return dict(
            col_widths=col_widths,
            line_height=5.5,
            text_align="LEFT",
            headings_style=HEADER_STYLE,
            first_row_as_headings=has_header,
            num_heading_rows=1 if has_header else 0,
            borders_layout=TableBordersLayout.ALL,
            wrapmode="CHAR",   # character-level wrap — safe for Korean
        )

    pdf.add_page()

    # ── 제목 ─────────────────────────────────────────────────────────────────
    pdf.set_font(font_name, style="B", size=16)
    pdf.set_text_color(*LGU_PINK)
    pdf.cell(0, 12, text=sf(f"데이터 사전  |  {dataset_name}"),
             new_x="LMARGIN", new_y="NEXT", align="C")
    pdf.set_font(font_name, size=9)
    pdf.set_text_color(120, 120, 120)
    pdf.cell(0, 6, text="Generated by VDG Agent",
             new_x="LMARGIN", new_y="NEXT", align="C")
    if font_name == "helvetica":
        pdf.set_font(font_name, style="I", size=8)
        pdf.set_text_color(200, 60, 60)
        pdf.cell(0, 5,
                 text="[Note] Korean font not found. Install fonts-nanum or run on Windows.",
                 new_x="LMARGIN", new_y="NEXT", align="C")
    pdf.set_text_color(0, 0, 0)
    pdf.ln(4)

    # ── 1. 데이터셋 기본 정보 ────────────────────────────────────────────────
    section_header("1.  데이터셋 기본 정보")
    info_rows = [
        ("데이터 목적",    spec_dict.get("purpose", "")),
        ("사용 용도",      spec_dict.get("usage", "")),
        ("데이터 컨텍스트", spec_dict.get("data_context", "")),
        ("생성 행 수",     f"{spec_dict.get('row_count', 0):,}행"),
        ("출력 포맷",      spec_dict.get("output_format", "csv").upper()),
        ("랜덤 시드",
         str(spec_dict["seed"]) if spec_dict.get("seed") is not None else "자동 생성"),
        ("컬럼 수",        f"{spec_dict.get('column_count', 0)}개"),
    ]
    pdf.set_font(font_name, size=9)
    with pdf.table(**_tbl_kw(KV_WIDTHS)) as table:
        row = table.row()
        row.cell(sf("항목"))
        row.cell(sf("내용"))
        for lbl, val in info_rows:
            row = table.row()
            row.cell(sf(lbl), style=LABEL_STYLE)
            row.cell(sf(val))
    pdf.ln(5)

    # ── 2. 컬럼 요약 ─────────────────────────────────────────────────────────
    section_header("2.  컬럼 요약")
    col_defs = spec_dict.get("column_definitions", [])
    pdf.set_font(font_name, size=9)
    with pdf.table(**_tbl_kw(SUMMARY_WIDTHS)) as table:
        row = table.row()
        for h in ["#", "컬럼명", "데이터 타입", "설명 (Data Dictionary)", "NULL 비율"]:
            row.cell(sf(h))
        for i, col in enumerate(col_defs, 1):
            row = table.row()
            row.cell(str(i))
            row.cell(sf(col.get("name", "")))
            row.cell(sf(_dtype_label(col.get("dtype", ""))))
            row.cell(sf(col.get("description") or "—"))
            row.cell(f"{col.get('nullable_ratio', 0.0):.1%}")
    pdf.ln(5)

    # ── 3. 컬럼 상세 명세 ───────────────────────────────────────────────────
    section_header("3.  컬럼 상세 명세")
    for i, col in enumerate(col_defs, 1):
        if pdf.get_y() > 240:   # ensure column header + at least 2 rows fit
            pdf.add_page()
        pdf.ln(3)

        # Column name/type header bar
        pdf.set_font(font_name, style="B", size=10)
        pdf.set_fill_color(235, 235, 248)
        pdf.cell(
            0, 7.5,
            text=sf(f"  {i}.  {col.get('name', '')}   |   {_dtype_label(col.get('dtype', ''))}"),
            border=1, fill=True, new_x="LMARGIN", new_y="NEXT",
        )

        # Build all detail rows: description + type params + nullable
        detail_rows: list[tuple[str, str]] = []
        if col.get("description"):
            detail_rows.append(("설명 (Data Dictionary)", col["description"]))
        detail_rows.extend(_col_params(col))
        detail_rows.append((
            "NULL 허용 / 비율",
            f"{'예' if col.get('nullable', True) else '아니오'}  /  "
            f"{col.get('nullable_ratio', 0.0):.1%}",
        ))

        # Render as a table — text wraps freely within column width
        pdf.set_font(font_name, size=9)
        with pdf.table(**_tbl_kw(PARAM_WIDTHS, has_header=False)) as table:
            for lbl, val in detail_rows:
                row = table.row()
                row.cell(sf(lbl), style=LABEL_STYLE)
                row.cell(sf(val))

    return bytes(pdf.output())


__all__ = ["to_yaml", "to_markdown", "to_docx", "to_pdf"]
