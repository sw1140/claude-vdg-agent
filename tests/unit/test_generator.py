"""Unit tests for vdg.streaming.generator — basic correctness per dtype."""

from __future__ import annotations

import datetime as dt
import itertools
import re
from typing import Any

import pytest

from vdg.schemas.input_spec import InputSpec
from vdg.streaming.generator import generate_rows

pytestmark = pytest.mark.unit


def _spec(columns: list[dict[str, Any]], *, row_count: int = 100) -> InputSpec:
    return InputSpec.model_validate(
        {
            "purpose": "gen test",
            "usage": "gen test",
            "column_count": len(columns),
            "column_definitions": columns,
            "data_context": "gen test ctx",
            "row_count": row_count,
        }
    )


class TestGeneratorBasic:
    def test_yields_exact_row_count(self) -> None:
        spec = _spec([{"name": "a", "dtype": "integer"}], row_count=37)
        rows = list(generate_rows(spec, seed=0))
        assert len(rows) == 37

    def test_row_has_all_columns(self) -> None:
        spec = _spec(
            [
                {"name": "a", "dtype": "integer"},
                {"name": "b", "dtype": "string"},
                {"name": "c", "dtype": "boolean"},
            ],
            row_count=5,
        )
        for row in generate_rows(spec, seed=0):
            assert set(row.keys()) == {"a", "b", "c"}


class TestGeneratorDtypes:
    def test_integer_within_bounds(self) -> None:
        spec = _spec(
            [{"name": "x", "dtype": "integer", "min_value": 10, "max_value": 20}],
            row_count=200,
        )
        for row in generate_rows(spec, seed=1):
            assert isinstance(row["x"], int) and not isinstance(row["x"], bool)
            assert 10 <= row["x"] <= 20

    def test_float_within_bounds(self) -> None:
        spec = _spec(
            [{"name": "x", "dtype": "float", "min_value": -1.0, "max_value": 1.0}],
            row_count=200,
        )
        for row in generate_rows(spec, seed=1):
            assert isinstance(row["x"], float)
            assert -1.0 <= row["x"] <= 1.0

    def test_boolean(self) -> None:
        spec = _spec([{"name": "b", "dtype": "boolean"}], row_count=200)
        rows = list(generate_rows(spec, seed=2))
        for row in rows:
            assert isinstance(row["b"], bool)
        # Both True and False should appear in 200 draws.
        values = {row["b"] for row in rows}
        assert values == {True, False}

    def test_string_within_length_bounds(self) -> None:
        spec = _spec(
            [
                {
                    "name": "s",
                    "dtype": "string",
                    "min_length": 3,
                    "max_length": 7,
                }
            ],
            row_count=100,
        )
        for row in generate_rows(spec, seed=3):
            assert isinstance(row["s"], str)
            assert 3 <= len(row["s"]) <= 7
            assert re.fullmatch(r"[a-z]+", row["s"]) is not None

    def test_date_iso_format(self) -> None:
        spec = _spec([{"name": "d", "dtype": "date"}], row_count=50)
        for row in generate_rows(spec, seed=4):
            assert isinstance(row["d"], str)
            parsed = dt.date.fromisoformat(row["d"])
            assert parsed.year == 2024

    def test_datetime_iso_format(self) -> None:
        spec = _spec([{"name": "t", "dtype": "datetime"}], row_count=50)
        for row in generate_rows(spec, seed=5):
            assert isinstance(row["t"], str)
            parsed = dt.datetime.fromisoformat(row["t"])
            assert parsed.year == 2024


class TestGeneratorCategorical:
    def test_categorical_with_distribution(self) -> None:
        spec = _spec(
            [
                {
                    "name": "c",
                    "dtype": "categorical",
                    "categories": ["a", "b"],
                    "distribution": {"a": 0.8, "b": 0.2},
                }
            ],
            row_count=1000,
        )
        values = [row["c"] for row in generate_rows(spec, seed=6)]
        assert set(values) <= {"a", "b"}
        # Roughly 80/20 with some slack. The KPI-001 test does stricter checks.
        count_a = values.count("a")
        assert 700 <= count_a <= 900

    def test_categorical_categories_only_uniform(self) -> None:
        spec = _spec(
            [{"name": "c", "dtype": "categorical", "categories": ["x", "y", "z"]}],
            row_count=300,
        )
        values = [row["c"] for row in generate_rows(spec, seed=7)]
        assert set(values) == {"x", "y", "z"}


class TestGeneratorNullable:
    def test_nullable_ratio_one_produces_only_nulls(self) -> None:
        spec = _spec(
            [
                {
                    "name": "n",
                    "dtype": "integer",
                    "nullable": True,
                    "nullable_ratio": 1.0,
                }
            ],
            row_count=50,
        )
        for row in generate_rows(spec, seed=8):
            assert row["n"] is None

    def test_nullable_ratio_zero_no_nulls(self) -> None:
        spec = _spec(
            [
                {
                    "name": "n",
                    "dtype": "integer",
                    "min_value": 0,
                    "max_value": 5,
                    "nullable": True,
                    "nullable_ratio": 0.0,
                }
            ],
            row_count=50,
        )
        for row in generate_rows(spec, seed=9):
            assert row["n"] is not None


class TestGeneratorLaziness:
    def test_generator_is_lazy(self) -> None:
        # row_count=10**9 — calling generate_rows() must not iterate or allocate.
        spec = _spec([{"name": "a", "dtype": "integer"}], row_count=10**9)
        gen = generate_rows(spec, seed=0)
        # If we only ask for 3 rows we should get them in microseconds without
        # touching the rest of the 1B-row plan.
        head = [next(gen) for _ in range(3)]
        assert len(head) == 3


class TestGeneratorExtendedTypes:
    """FR-002: 확장 타입 3종(faker, month_key, conditional_numeric) 기본 동작 검증."""

    faker = pytest.importorskip("faker", reason="Faker package not installed")

    def test_faker_name_returns_nonempty_string(self) -> None:
        """faker dtype은 Faker ko_KR 메서드 결과를 비어있지 않은 문자열로 반환해야 한다."""
        spec = _spec(
            [{"name": "user_name", "dtype": "faker", "faker_provider": "name"}],
            row_count=20,
        )
        rows = list(generate_rows(spec, seed=10))
        for row in rows:
            assert isinstance(row["user_name"], str), "faker result must be str"
            assert len(row["user_name"]) > 0, "faker result must not be empty"

    def test_faker_company_returns_nonempty_string(self) -> None:
        """faker company provider는 비어있지 않은 문자열을 반환해야 한다."""
        spec = _spec(
            [{"name": "corp", "dtype": "faker", "faker_provider": "company"}],
            row_count=20,
        )
        rows = list(generate_rows(spec, seed=11))
        for row in rows:
            assert isinstance(row["corp"], str)
            assert len(row["corp"]) > 0

    def test_month_key_within_specified_range(self) -> None:
        """month_key dtype은 start_month~end_month 범위 내 유효한 YYYYMM 정수를 반환해야 한다."""
        spec = _spec(
            [{"name": "month", "dtype": "month_key", "start_month": 202401, "end_month": 202412}],
            row_count=100,
        )
        rows = list(generate_rows(spec, seed=20))
        for row in rows:
            val = row["month"]
            assert isinstance(val, int), f"month_key must be int, got {type(val)}"
            year, mon = divmod(val, 100)
            assert year == 2024, f"year must be 2024, got {year}"
            assert 1 <= mon <= 12, f"month must be 1-12, got {mon}"

    def test_month_key_multi_year_range(self) -> None:
        """month_key는 다년도 범위(202301~202412)에서 올바른 YYYYMM을 반환해야 한다."""
        spec = _spec(
            [{"name": "month", "dtype": "month_key", "start_month": 202301, "end_month": 202412}],
            row_count=200,
        )
        rows = list(generate_rows(spec, seed=21))
        months_seen = {row["month"] for row in rows}
        for m in months_seen:
            year, mon = divmod(m, 100)
            assert 2023 <= year <= 2024, f"year out of range: {year}"
            assert 1 <= mon <= 12, f"month out of range: {mon}"
        # 범위 내 다양한 달이 생성되어야 함(단조성 없음)
        assert len(months_seen) > 1, "month_key should generate diverse months across 200 rows"

    def test_conditional_numeric_respects_category_bounds(self) -> None:
        """conditional_numeric은 depends_on 컬럼 값에 따른 범위 내 float을 반환해야 한다."""
        spec = _spec(
            [
                {
                    "name": "tier",
                    "dtype": "categorical",
                    "categories": ["SOHO", "SME", "Enterprise"],
                },
                {
                    "name": "emp_count",
                    "dtype": "conditional_numeric",
                    "depends_on": "tier",
                    "conditions": {
                        "SOHO": {"min": 1.0, "max": 9.0},
                        "SME": {"min": 10.0, "max": 299.0},
                        "Enterprise": {"min": 300.0, "max": 10000.0},
                    },
                },
            ],
            row_count=300,
        )
        rows = list(generate_rows(spec, seed=30))
        for row in rows:
            tier = row["tier"]
            emp = row["emp_count"]
            if emp is None:
                continue
            assert isinstance(emp, float), f"conditional_numeric must return float, got {type(emp)}"
            if tier == "SOHO":
                assert 1.0 <= emp <= 9.0, f"SOHO emp_count {emp} out of [1,9]"
            elif tier == "SME":
                assert 10.0 <= emp <= 299.0, f"SME emp_count {emp} out of [10,299]"
            elif tier == "Enterprise":
                assert 300.0 <= emp <= 10000.0, f"Enterprise emp_count {emp} out of [300,10000]"

    def test_conditional_numeric_fallback_for_unmapped_category(self) -> None:
        """conditions에 없는 카테고리는 col.min_value/max_value 폴백을 사용해야 한다."""
        spec = _spec(
            [
                {
                    "name": "tier",
                    "dtype": "categorical",
                    "categories": ["A", "B", "UNKNOWN"],
                    "distribution": {"A": 0.3, "B": 0.3, "UNKNOWN": 0.4},
                },
                {
                    "name": "score",
                    "dtype": "conditional_numeric",
                    "depends_on": "tier",
                    "min_value": 0.0,
                    "max_value": 100.0,
                    "conditions": {
                        "A": {"min": 10.0, "max": 50.0},
                        "B": {"min": 60.0, "max": 90.0},
                        # UNKNOWN 키 없음 → min_value/max_value 폴백
                    },
                },
            ],
            row_count=200,
        )
        rows = list(generate_rows(spec, seed=31))
        for row in rows:
            score = row["score"]
            if score is None:
                continue
            # 폴백 포함 전체 범위 [0, 100] 내에 있어야 함
            assert 0.0 <= score <= 100.0, f"score {score} out of global [0, 100]"


class TestPreviewSeedSync:
    """Q-004 Option A: 동일 시드에서 미리보기 행 == 본 생성 첫 N행.

    preview spec(row_count=N)과 full spec(row_count=M, M>>N)에 같은 seed를 넣으면
    generate_rows() 첫 N행이 바이트 단위로 동일해야 한다.

    조건: counts 모드 컬럼 없음 (counts는 row_count에 의존해 사전 셔플 → 비동기 원인).
    """

    def test_preview_matches_first_n_of_full_generate(self) -> None:
        """preview(row_count=20)의 결과가 full generate의 첫 20행과 동일해야 한다."""
        PREVIEW_N = 20
        SEED = 20260528

        common_cols = [
            {"name": "order_id", "dtype": "integer", "min_value": 1, "max_value": 999999},
            {
                "name": "region",
                "dtype": "categorical",
                "categories": ["seoul", "gyeonggi", "busan"],
                "distribution": {"seoul": 0.40, "gyeonggi": 0.35, "busan": 0.25},
            },
            {"name": "amount", "dtype": "float", "min_value": 1000.0, "max_value": 500000.0},
        ]

        spec_preview = _spec(common_cols, row_count=PREVIEW_N)
        spec_full = _spec(common_cols, row_count=1000)

        preview_rows = list(generate_rows(spec_preview, SEED))
        full_first_n = list(itertools.islice(generate_rows(spec_full, SEED), PREVIEW_N))

        assert preview_rows == full_first_n, (
            "Q-004 Option A 위반: preview 결과가 full generate 첫 N행과 다름. "
            "row_count 변경이 초기 RNG 상태에 영향을 주고 있음."
        )

    def test_preview_seed_sync_with_boolean_and_string(self) -> None:
        """boolean, string 컬럼 포함 시에도 preview와 full generate 첫 N행이 동일해야 한다."""
        PREVIEW_N = 10
        SEED = 42

        common_cols = [
            {"name": "is_active", "dtype": "boolean"},
            {"name": "code", "dtype": "string", "min_length": 4, "max_length": 8},
        ]

        spec_preview = _spec(common_cols, row_count=PREVIEW_N)
        spec_full = _spec(common_cols, row_count=500)

        preview_rows = list(generate_rows(spec_preview, SEED))
        full_first_n = list(itertools.islice(generate_rows(spec_full, SEED), PREVIEW_N))

        assert preview_rows == full_first_n
