"""Integration test: FR-010 references field — runtime value-level referential integrity.

PRD FR-010 Acceptance Criteria: "외래키 매핑 정합성 100%"

SemanticValidator는 스키마 레벨(대상 컬럼 존재·dtype 일치·순환 탐지)만 검증하고,
generate_rows()는 col.references 필드를 무시하고 각 컬럼을 독립적으로 생성한다.

이 테스트가 통과하면: FR-010 [~] → [x] 갱신
이 테스트가 실패하면: 사용자에게 보고 후 구현 vs PRD 기대치 조정 결정 필요
"""

from __future__ import annotations

import pytest

from vdg.schemas.input_spec import InputSpec
from vdg.streaming.generator import generate_rows

pytestmark = pytest.mark.integration


class TestReferencesSchemaValidation:
    """스키마 레벨 references 검증 — SemanticValidator 동작 확인."""

    def test_self_reference_rejected(self) -> None:
        """자기 자신을 참조하는 컬럼은 ValidationError를 발생시켜야 한다."""
        from vdg.errors import ValidationError
        from vdg.validators.semantic_validator import SemanticValidator

        spec = InputSpec.model_validate(
            {
                "purpose": "test",
                "usage": "test",
                "column_count": 1,
                "column_definitions": [
                    {
                        "name": "col_a",
                        "dtype": "categorical",
                        "categories": ["X", "Y"],
                        "references": "col_a",  # 자기 참조
                    }
                ],
                "data_context": "test",
                "row_count": 10,
            }
        )
        with pytest.raises(ValidationError):
            SemanticValidator().validate(spec)

    def test_nonexistent_target_rejected(self) -> None:
        """존재하지 않는 컬럼을 참조하면 ValidationError를 발생시켜야 한다."""
        from vdg.errors import ValidationError
        from vdg.validators.semantic_validator import SemanticValidator

        spec = InputSpec.model_validate(
            {
                "purpose": "test",
                "usage": "test",
                "column_count": 1,
                "column_definitions": [
                    {
                        "name": "col_a",
                        "dtype": "categorical",
                        "categories": ["X", "Y"],
                        "references": "no_such_column",
                    }
                ],
                "data_context": "test",
                "row_count": 10,
            }
        )
        with pytest.raises(ValidationError):
            SemanticValidator().validate(spec)

    def test_dtype_mismatch_rejected(self) -> None:
        """dtype이 다른 컬럼 간 references는 ValidationError를 발생시켜야 한다."""
        from vdg.errors import ValidationError
        from vdg.validators.semantic_validator import SemanticValidator

        spec = InputSpec.model_validate(
            {
                "purpose": "test",
                "usage": "test",
                "column_count": 2,
                "column_definitions": [
                    {"name": "parent_col", "dtype": "integer", "min_value": 1, "max_value": 100},
                    {
                        "name": "child_col",
                        "dtype": "categorical",
                        "categories": ["A", "B"],
                        "references": "parent_col",
                    },
                ],
                "data_context": "test",
                "row_count": 10,
            }
        )
        with pytest.raises(ValidationError):
            SemanticValidator().validate(spec)

    def test_valid_same_dtype_references_accepted(self) -> None:
        """같은 dtype의 유효한 references는 ValidationError 없이 통과해야 한다."""
        from vdg.validators.semantic_validator import SemanticValidator

        spec = InputSpec.model_validate(
            {
                "purpose": "test",
                "usage": "test",
                "column_count": 2,
                "column_definitions": [
                    {
                        "name": "parent_col",
                        "dtype": "categorical",
                        "categories": ["A", "B"],
                    },
                    {
                        "name": "child_col",
                        "dtype": "categorical",
                        "categories": ["A", "B"],
                        "references": "parent_col",
                    },
                ],
                "data_context": "test",
                "row_count": 50,
            }
        )
        SemanticValidator().validate(spec)  # 예외 없어야 함


class TestReferencesValueIntegrity:
    """런타임 값 레벨 참조 무결성 검증.

    PRD FR-010 수용 기준: "외래키 매핑 정합성 100%"

    테스트 설계:
        parent_col: categorical, distribution={A:1.0, B:0.0}  → 항상 'A'만 생성
        child_col : categorical, categories=[A, B, C], references=parent_col
                   → FK가 강제된다면: child는 parent가 실제 생성한 값({A})에서만 뽑아야 함
                   → FK가 강제 안 된다면: child는 자신의 categories=[A,B,C]에서 균등 뽑기 → B,C 포함

    현재 generate_rows()는 col.references를 무시하므로 child_col이 B,C를 생성할 가능성이
    매우 높음(200행 × 1/3 확률). 이 경우 테스트 FAIL.
    """

    def test_child_values_subset_of_parent_generated_values(self) -> None:
        """FK 무결성: child_col 값은 parent_col이 실제 생성한 값 집합 내에 있어야 한다."""
        spec = InputSpec.model_validate(
            {
                "purpose": "FK integrity test",
                "usage": "references field validation",
                "column_count": 2,
                "column_definitions": [
                    {
                        "name": "parent_col",
                        "dtype": "categorical",
                        "categories": ["A", "B"],
                        "distribution": {"A": 1.0, "B": 0.0},  # 항상 'A'만 생성
                    },
                    {
                        "name": "child_col",
                        "dtype": "categorical",
                        "categories": ["A", "B", "C"],  # 'C'는 parent가 절대 생성 안 함
                        "references": "parent_col",
                    },
                ],
                "data_context": "FK integrity test context",
                "row_count": 200,
            }
        )
        rows = list(generate_rows(spec, seed=42))

        parent_vals = {row["parent_col"] for row in rows}
        child_vals = {row["child_col"] for row in rows}

        # 사전 검증: parent_col이 실제로 'A'만 생성했는지
        assert parent_vals == {"A"}, (
            f"parent_col should only generate 'A' with distribution={{A:1.0, B:0.0}}, "
            f"got {parent_vals}"
        )

        # FK 무결성 본 검증: child의 모든 값은 parent의 생성 값 집합 내에 있어야 함
        extra_vals = child_vals - parent_vals
        assert not extra_vals, (
            f"[FR-010 FAIL] 참조 무결성 위반: child_col이 {extra_vals}를 생성했으나 "
            f"이 값들은 parent_col의 생성 값 집합 {parent_vals}에 없음. "
            f"generator.py의 _generate_value()가 col.references를 무시하고 "
            f"child 컬럼을 독립적으로 생성하기 때문임. "
            f"PRD FR-010 수용기준 '외래키 매핑 정합성 100%' 미충족."
        )