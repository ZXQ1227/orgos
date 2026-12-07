from sqlalchemy import CheckConstraint, ForeignKeyConstraint, Index, UniqueConstraint

from orgos_api.experience_schemas import (
    SkillCandidateCommand,
    SkillCandidateReview,
    SkillCandidateReviewGrantCreate,
    SkillCandidateRevise,
    SkillCandidateSupersede,
)
from orgos_api.models import (
    SkillCandidate,
    SkillCandidateDecision,
    SkillCandidateReviewGrant,
)


def test_candidate_authoring_schemas_require_idempotent_versioned_commands():
    command = SkillCandidateCommand(
        expected_revision=1,
        idempotency_key="submit-request-1",
    )
    assert command.expected_revision == 1

    try:
        SkillCandidateCommand(
            expected_revision=1,
            idempotency_key="  invalid-key  ",
        )
    except ValueError:
        pass
    else:
        raise AssertionError("non-canonical idempotency key was accepted")


def test_review_schema_requires_reason_for_rejection():
    try:
        SkillCandidateReview(
            expected_revision=1,
            idempotency_key="review-request-1",
            decision="reject",
        )
    except ValueError:
        pass
    else:
        raise AssertionError("review rejection without reason was accepted")


def test_reviewer_delegation_schema_requires_canonical_human_identity():
    grant = SkillCandidateReviewGrantCreate(
        reviewer_issuer="orgos",
        reviewer_subject_id="human:reviewer",
    )
    assert grant.reviewer_subject_id == "human:reviewer"

    try:
        SkillCandidateReviewGrantCreate(
            reviewer_issuer="orgos",
            reviewer_subject_id=" human:reviewer ",
        )
    except ValueError:
        pass
    else:
        raise AssertionError("non-canonical reviewer identity was accepted")


def test_candidate_models_enforce_withdrawal_delegation_and_command_idempotency():
    candidate_checks = {
        item.name: str(item.sqltext)
        for item in SkillCandidate.__table__.constraints
        if isinstance(item, CheckConstraint)
    }
    assert "'withdrawn'" in candidate_checks["ck_skill_candidates_status"]
    assert any(
        isinstance(item, ForeignKeyConstraint)
        and item.name == "fk_skill_candidates_successor_same_org"
        for item in SkillCandidate.__table__.constraints
    )

    decision_checks = {
        item.name: str(item.sqltext)
        for item in SkillCandidateDecision.__table__.constraints
        if isinstance(item, CheckConstraint)
    }
    assert "'revised'" in decision_checks["ck_skill_candidate_decisions_type"]
    assert "'withdrawn'" in decision_checks["ck_skill_candidate_decisions_type"]
    assert "command_idempotency_key" in decision_checks[
        "ck_skill_candidate_decisions_idempotency"
    ]
    assert any(
        isinstance(item, Index)
        and item.name == "uq_skill_candidate_decisions_command_idempotency"
        and item.unique
        for item in SkillCandidateDecision.__table__.indexes
    )

    grant_checks = {
        item.name: str(item.sqltext)
        for item in SkillCandidateReviewGrant.__table__.constraints
        if isinstance(item, CheckConstraint)
    }
    assert "reviewer_issuer" in grant_checks[
        "ck_skill_candidate_review_grants_distinct_humans"
    ]
    assert any(
        isinstance(item, ForeignKeyConstraint)
        and item.name == "fk_skill_candidate_review_grants_candidate"
        for item in SkillCandidateReviewGrant.__table__.constraints
    )
    assert any(
        isinstance(item, UniqueConstraint)
        and item.name == "uq_skill_candidate_review_grants_reviewer"
        for item in SkillCandidateReviewGrant.__table__.constraints
    )
