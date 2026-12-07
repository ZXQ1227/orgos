from __future__ import annotations

from uuid import uuid4

import pytest
from orgos_api.experience_candidate import canonical_candidate_proposal_hash
from orgos_api.experience_schemas import (
    SkillCandidateDecisionRead,
    SkillCandidateRead,
    SkillCandidateRevisionRead,
)
from orgos_api.models import SkillCandidate, SkillCandidateDecision, SkillCandidateRevision
from pydantic import ValidationError
from sqlalchemy import CheckConstraint, ForeignKeyConstraint, UniqueConstraint


def test_skill_candidate_binds_exact_experience_and_assessment_provenance() -> None:
    table = SkillCandidate.__table__
    assert table.name == "skill_candidates"
    assert {
        "organization_id", "experience_id", "assessment_id", "source_agent_id",
        "owner_issuer", "owner_subject_id", "owner_actor_type",
        "source_experience_version", "source_content_hash",
        "source_occurrence_set_hash", "source_assessment_hash",
        "source_assessment_schema_version", "source_scoring_policy_version",
        "source_integrity_status", "candidate_policy_version", "status",
        "current_revision", "created_by_issuer", "created_by_subject_id",
        "created_by_actor_type", "idempotency_key", "idempotency_request_hash",
    } <= set(table.columns.keys())
    assert any(
        isinstance(constraint, UniqueConstraint)
        and constraint.name == "uq_skill_candidates_org_idempotency_key"
        for constraint in table.constraints
    )
    assert any(
        isinstance(constraint, CheckConstraint)
        and "idempotency_request_hash" in str(constraint.sqltext)
        for constraint in table.constraints
    )

    experience_fk = next(
        c for c in table.constraints
        if isinstance(c, ForeignKeyConstraint)
        and c.name == "fk_skill_candidates_experience_provenance"
    )
    assert tuple(e.target_fullname for e in experience_fk.elements) == (
        "experiences.id", "experiences.organization_id", "experiences.owner_issuer",
        "experiences.owner_subject_id", "experiences.owner_actor_type",
        "experiences.source_agent_id",
    )
    assessment_fk = next(
        c for c in table.constraints
        if isinstance(c, ForeignKeyConstraint)
        and c.name == "fk_skill_candidates_assessment_snapshot"
    )
    assert tuple(e.target_fullname for e in assessment_fk.elements) == (
        "experience_assessments.id", "experience_assessments.organization_id",
        "experience_assessments.experience_id", "experience_assessments.experience_version",
        "experience_assessments.content_hash", "experience_assessments.occurrence_set_hash",
        "experience_assessments.assessment_hash", "experience_assessments.assessment_schema_version",
        "experience_assessments.scoring_policy_version", "experience_assessments.integrity_status",
    )
    assert any(
        isinstance(c, CheckConstraint) and "source_integrity_status = 'verified'" in str(c.sqltext)
        for c in table.constraints
    )
    assert any(
        isinstance(c, ForeignKeyConstraint)
        and c.name == "fk_skill_candidates_source_agent_org"
        for c in table.constraints
    )
    assert any(
        isinstance(c, UniqueConstraint) and c.name == "uq_skill_candidates_source_policy"
        for c in table.constraints
    )
    current_revision_fk = next(
        c for c in table.constraints
        if isinstance(c, ForeignKeyConstraint)
        and c.name == "fk_skill_candidates_current_revision"
    )
    assert tuple(e.target_fullname for e in current_revision_fk.elements) == (
        "skill_candidate_revisions.candidate_id",
        "skill_candidate_revisions.organization_id",
        "skill_candidate_revisions.revision",
    )
    assert current_revision_fk.deferrable is True
    assert current_revision_fk.initially == "DEFERRED"


def test_skill_candidate_revision_and_decision_are_immutable_records() -> None:
    revision_constraints = SkillCandidateRevision.__table__.constraints
    decision_constraints = SkillCandidateDecision.__table__.constraints
    assert any(
        isinstance(c, ForeignKeyConstraint) and c.name == "fk_skill_candidate_revisions_candidate_owner"
        for c in revision_constraints
    )
    assert any(
        isinstance(c, ForeignKeyConstraint) and c.name == "fk_skill_candidate_decisions_revision_owner"
        for c in decision_constraints
    )
    revision_number_unique = next(
        c for c in revision_constraints
        if isinstance(c, UniqueConstraint)
        and c.name == "uq_skill_candidate_revisions_id_owner_number"
    )
    assert tuple(col.name for col in revision_number_unique.columns) == (
        "id", "organization_id", "candidate_id", "revision"
    )
    decision_revision_fk = next(
        c for c in decision_constraints
        if isinstance(c, ForeignKeyConstraint)
        and c.name == "fk_skill_candidate_decisions_revision_owner"
    )
    assert tuple(e.target_fullname for e in decision_revision_fk.elements) == (
        "skill_candidate_revisions.id",
        "skill_candidate_revisions.organization_id",
        "skill_candidate_revisions.candidate_id",
        "skill_candidate_revisions.revision",
    )
    assert "updated_at" not in SkillCandidateRevision.__table__.columns
    assert "updated_at" not in SkillCandidateDecision.__table__.columns


def test_candidate_read_schema_rejects_non_human_creator() -> None:
    payload = {
        "id": uuid4(), "organization_id": uuid4(), "experience_id": uuid4(),
        "assessment_id": uuid4(), "source_agent_id": uuid4(),
        "owner_issuer": "orgos", "owner_subject_id": "user_agent", "owner_actor_type": "user_agent",
        "source_experience_version": 1, "source_content_hash": "a" * 64,
        "source_occurrence_set_hash": "b" * 64, "source_assessment_hash": "c" * 64,
        "source_assessment_schema_version": 1, "source_scoring_policy_version": "quality-v1",
        "source_integrity_status": "verified", "candidate_policy_version": "candidate-v1",
        "status": "draft", "current_revision": 1, "created_by_issuer": "orgos",
        "created_by_subject_id": "agent-1", "created_by_actor_type": "agent",
        "created_at": "2026-12-04T00:00:00Z", "updated_at": "2026-12-04T00:00:00Z",
    }
    with pytest.raises(ValidationError):
        SkillCandidateRead.model_validate(payload)


def test_candidate_decision_read_requires_rejection_reason_at_schema_boundary() -> None:
    # Database check remains authoritative; this read model validates actor and decision vocabulary.
    payload = {
        "id": uuid4(), "organization_id": uuid4(), "candidate_id": uuid4(),
        "revision_id": uuid4(), "expected_revision": 1, "decision_type": "unknown",
        "reason": None, "actor_issuer": "orgos", "actor_subject_id": "human-1",
        "actor_type": "human", "created_at": "2026-12-04T00:00:00Z",
    }
    with pytest.raises(ValidationError):
        SkillCandidateDecisionRead.model_validate(payload)



def test_candidate_revision_read_schema_requires_human_author() -> None:
    payload = {
        "id": uuid4(),
        "organization_id": uuid4(),
        "candidate_id": uuid4(),
        "revision": 1,
        "schema_version": 1,
        "proposal_json": {"name": "Example"},
        "content_hash": "d" * 64,
        "created_by_issuer": "orgos",
        "created_by_subject_id": "agent-1",
        "created_by_actor_type": "agent",
        "created_at": "2026-12-04T00:00:00Z",
    }
    with pytest.raises(ValidationError):
        SkillCandidateRevisionRead.model_validate(payload)



def test_candidate_revision_read_schema_rejects_mismatched_proposal_hash() -> None:
    proposal = {"name": "Evidence summary", "steps": [{"kind": "inspect"}]}
    payload = {
        "id": uuid4(),
        "organization_id": uuid4(),
        "candidate_id": uuid4(),
        "revision": 1,
        "schema_version": 1,
        "proposal_json": proposal,
        "content_hash": "e" * 64,
        "created_by_issuer": "orgos",
        "created_by_subject_id": "human:author",
        "created_by_actor_type": "human",
        "created_at": "2026-12-04T00:00:00Z",
    }
    with pytest.raises(ValidationError, match="content_hash"):
        SkillCandidateRevisionRead.model_validate(payload)


def test_candidate_revision_read_schema_accepts_canonical_proposal_hash() -> None:
    proposal = {"name": "Evidence summary", "steps": [{"kind": "inspect"}]}
    payload = {
        "id": uuid4(),
        "organization_id": uuid4(),
        "candidate_id": uuid4(),
        "revision": 1,
        "schema_version": 1,
        "proposal_json": proposal,
        "content_hash": canonical_candidate_proposal_hash(proposal),
        "created_by_issuer": "orgos",
        "created_by_subject_id": "human:author",
        "created_by_actor_type": "human",
        "created_at": "2026-12-04T00:00:00Z",
    }
    assert SkillCandidateRevisionRead.model_validate(payload).content_hash == payload["content_hash"]
