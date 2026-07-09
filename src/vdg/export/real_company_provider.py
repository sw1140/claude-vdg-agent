"""Custom Faker provider backed by real Korean company-name CSV files.

Four public-data CSV files are loaded from the project root, deduplicated,
and cached for the lifetime of the process.  If a file is missing or
unreadable it is silently skipped; generation falls back to Faker's built-in
``company`` provider only if the combined list ends up empty.

Registration (in generator.py):
    from vdg.export.real_company_provider import RealKoreanCompanyProvider
    _faker_ko.add_provider(RealKoreanCompanyProvider)

After registration ``faker.company()`` returns a real company name drawn
uniformly at random from the ~50 k-name pool.
"""

from __future__ import annotations

import random
from functools import lru_cache
from pathlib import Path

from faker.providers import BaseProvider

# Project root: src/vdg/export/ → src/vdg/ → src/ → project root
_PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent.parent

_CSV_SOURCES: list[tuple[str, str]] = [
    ("중소벤처기업부_벤처기업명단_20260521.csv",
     "업체명"),
    ("중소벤처기업부_스마트제조혁신추진단 스마트공장공급기업_20250910.csv",
     "기업명"),
    ("한국산업기술진흥원_지역기업정보_20230728.csv",
     "기업명"),
    ("한국콘텐츠진흥원_대중문화예술기획업 등록기업 현황_20250808.csv",
     "기업명"),
]


@lru_cache(maxsize=1)
def _load_company_names() -> list[str]:
    """Load, deduplicate, and cache all company names from the CSV sources."""
    import pandas as pd

    names: set[str] = set()
    for filename, col in _CSV_SOURCES:
        path = _PROJECT_ROOT / filename
        for enc in ("cp949", "utf-8-sig", "utf-8"):
            try:
                df = pd.read_csv(path, encoding=enc, usecols=[col], dtype=str)
                valid = df[col].dropna().str.strip()
                valid = valid[valid != ""]
                names.update(valid.tolist())
                break
            except Exception:
                continue  # try next encoding or skip this file

    return sorted(names) if names else []


class RealKoreanCompanyProvider(BaseProvider):
    """Faker provider that returns real Korean company names."""

    def company_name(self) -> str:
        names = _load_company_names()
        if names:
            return random.choice(names)
        # Fallback when CSV files are absent.
        # Do NOT call self.generator.format("company") — company() is overridden
        # by this class, which would cause infinite recursion.
        _WORDS = ["대한", "한국", "글로벌", "미래", "신성", "동양", "중앙", "태양"]
        _SUFFIXES = ["주식회사", "(주)", "유한회사", "합자회사"]
        return f"{random.choice(_WORDS)}{random.choice(_SUFFIXES)}"

    def company(self) -> str:
        return self.company_name()