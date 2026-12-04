from sqlalchemy import CheckConstraint, ForeignKeyConstraint, UniqueConstraint

from orgos_api.experience_schemas import ExperienceAssessmentRead
from orgos_api.models import Experience, ExperienceAssessment


def test_assessment_is_version_bound_and_tenant_scoped() -> None:
    table = ExperienceAssessment.__table__

    assert table.name == "experience_assessments"
    assert {
        "organization_id",
        "experience_id",
        "experience_version",
        "content_hash",
        "occurrence_set_hash",
        "assessment_schema_version",
        "scoring_policy_version",
        "assessment_type",
        "assessment_hash",
        "score",
        "dimension_scores_json",
        "signals_json",
        "evidence_snapshot_json",
        "integrity_status",
        "assessed_by_type",
        "assessed_by_id",
        "assessed_at",
    } <= set(table.columns.keys())

    owner_fk = next(
        constraint
        for constraint in table.constraints
        if isinstance(constraint, ForeignKeyConstraint)
        and tuple(column.name for column in constraint.columns)
        == ("experience_id", "organization_id")
    )
    assert tuple(element.target_fullname for element in owner_fk.elements) == (
        "experiences.id",
        "experiences.organization_id",
    )

    unique = next(
        constraint
        for constraint in table.constraints
        if isinstance(constraint, UniqueConstraint)
        and constraint.name == "uq_experience_assessments_target_policy"
    )
    assert tuple(column.name for column in unique.columns) == (
        "organization_id",
        "experience_id",
        "experience_version",
        "content_hash",
        "occurrence_set_hash",
        "assessment_schema_version",
        "scoring_policy_version",
    )

    assert "updated_at" not in table.columns
    assert any(
        isinstance(constraint, CheckConstraint)
        and "score >= 0" in str(constraint.sqltext)
        for constraint in table.constraints
    )


def test_experience_exposes_composite_tenant_reference_for_assessments() -> None:
    assert any(
        isinstance(constraint, UniqueConstraint)
        and constraint.name == "uq_experiences_id_organization"
        and tuple(column.name for column in constraint.columns)
        == ("id", "organization_id")
        for constraint in Experience.__table__.constraints
    )


def test_assessment_read_schema_rejects_out_of_range_scores() -> None:
    from datetime import UTC, datetime
    from uuid import uuid4

    payload = {
        "id": uuid4(),
        "organization_id": uuid4(),
        "experience_id": uuid4(),
        "experience_version": 1,
        "content_hash": "a" * 64,
        "occurrence_set_hash": "b" * 64,
        "assessment_schema_version": 1,
        "scoring_policy_version": "ce1-quality-v1",
        "assessment_type": "deterministic",
        "assessment_hash": "c" * 64,
        "score": 101,
        "dimension_scores_json": {},
        "signals_json": {},
        "evidence_snapshot_json": {},
        "integrity_status": "verified",
        "assessed_by_type": "system",
        "assessed_by_id": "ce1-quality-engine",
        "assessed_at": datetime.now(UTC),
    }
    try:
        ExperienceAssessmentRead.model_validate(payload)
    except Exception as exc:
        assert "score" in str(exc)
    else:
        raise AssertionError("Out-of-range assessment score was accepted")
