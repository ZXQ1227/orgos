import pytest
from fastapi import HTTPException
from orgos_api.experience_schemas import (
    SkillCandidateCommand,
    SkillCandidateReview,
    SkillCandidateReviewGrantCreate,
    SkillCandidateRevise,
)
from orgos_api.models import (
    SkillCandidate,
    SkillCandidateDecision,
    SkillCandidateReviewGrant,
)
from sqlalchemy import CheckConstraint, ForeignKeyConstraint, Index


def test_candidate_authoring_schemas_require_idempotent_versioned_commands():
    command = SkillCandidateCommand(
        expected_revision=1,
        idempotency_key="submit-request-1",
    )
    assert command.expected_revision == 1

    with pytest.raises(ValueError):
        SkillCandidateCommand(
            expected_revision=1,
            idempotency_key="  invalid-key  ",
        )


def test_review_schema_requires_reason_for_rejection():
    with pytest.raises(ValueError):
        SkillCandidateReview(
            expected_revision=1,
            idempotency_key="review-request-1",
            decision="reject",
        )


def test_reviewer_delegation_schema_requires_canonical_human_identity():
    grant = SkillCandidateReviewGrantCreate(
        reviewer_issuer="orgos",
        reviewer_subject_id="human:reviewer",
    )
    assert grant.reviewer_subject_id == "human:reviewer"

    with pytest.raises(ValueError):
        SkillCandidateReviewGrantCreate(
            reviewer_issuer="orgos",
            reviewer_subject_id=" human:reviewer ",
        )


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
        and item.name == "fk_skill_candidate_review_grants_candidate_owner"
        for item in SkillCandidateReviewGrant.__table__.constraints
    )
    assert any(
        isinstance(item, Index)
        and item.name == "uq_skill_candidate_review_grants_active_reviewer"
        and item.unique
        for item in SkillCandidateReviewGrant.__table__.indexes
    )


@pytest.mark.asyncio
async def test_candidate_revision_is_a_new_immutable_revision_and_returns_to_draft(monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock, MagicMock
    from uuid import uuid4

    from orgos_api.experience_candidate_service import revise_skill_candidate

    candidate = SimpleNamespace(
        id=uuid4(), organization_id=uuid4(), source_agent_id=uuid4(),
        current_revision=2, status="rejected",
    )
    proposal = {
        "display_name": "Evidence synthesis",
        "purpose": "Summarize verified evidence",
        "trigger_conditions": ["A case has enough verified evidence"],
        "required_inputs": [],
        "steps": [{"kind": "instruction", "description": "Review source references"}],
        "allowed_tool_codes": [],
        "expected_output": {"format": "markdown", "fields": []},
        "failure_modes": [],
        "stop_conditions": [],
        "escalation_conditions": [],
        "limitations": [],
        "excluded_scenarios": [],
    }
    data = SkillCandidateRevise(
        expected_revision=2,
        idempotency_key="revision-request-1",
        proposal=proposal,
    )
    session = SimpleNamespace(
        add=MagicMock(),
        flush=AsyncMock(),
        scalar=AsyncMock(return_value=None),
    )
    monkeypatch.setattr(
        "orgos_api.experience_candidate_service._locked_candidate",
        AsyncMock(return_value=(candidate, "orgos", "author", "human")),
    )
    monkeypatch.setattr(
        "orgos_api.experience_candidate_service._command_replay",
        AsyncMock(return_value=None),
    )
    monkeypatch.setattr(
        "orgos_api.experience_candidate_service._verify_candidate_source",
        AsyncMock(),
    )
    monkeypatch.setattr(
        "orgos_api.experience_candidate_service._record_command",
        AsyncMock(),
    )

    result = await revise_skill_candidate(
        session, candidate.organization_id, candidate.id, data
    )

    assert result is candidate
    assert candidate.current_revision == 3
    assert candidate.status == "draft"
    revision = session.add.call_args.args[0]
    assert revision.revision == 3
    assert revision.created_by_subject_id == "author"


@pytest.mark.asyncio
async def test_candidate_review_rejects_missing_delegation(monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock
    from uuid import uuid4

    from orgos_api.experience_candidate_service import review_skill_candidate

    candidate = SimpleNamespace(
        id=uuid4(), organization_id=uuid4(), source_agent_id=uuid4(),
        current_revision=1, status="in_review",
    )
    data = SkillCandidateReview(
        expected_revision=1,
        idempotency_key="review-request-1",
        decision="approve_for_evaluation",
    )
    session = SimpleNamespace(scalar=AsyncMock(return_value=None))
    monkeypatch.setattr(
        "orgos_api.experience_candidate_service._locked_candidate_for_review",
        AsyncMock(return_value=(candidate, "orgos", "reviewer", "human")),
    )
    monkeypatch.setattr(
        "orgos_api.experience_candidate_service._command_replay",
        AsyncMock(return_value=None),
    )
    monkeypatch.setattr(
        "orgos_api.experience_candidate_service._require_active_review_grant",
        AsyncMock(side_effect=HTTPException(403, "No active review grant.")),
    )

    with pytest.raises(HTTPException) as error:
        await review_skill_candidate(
            session, candidate.organization_id, candidate.id, data, data.decision
        )
    assert error.value.status_code == 403
    assert candidate.status == "in_review"


@pytest.mark.asyncio
async def test_candidate_author_cannot_review_own_candidate(monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock
    from uuid import uuid4

    from orgos_api.experience_candidate_service import review_skill_candidate

    candidate = SimpleNamespace(
        id=uuid4(), organization_id=uuid4(), source_agent_id=uuid4(),
        current_revision=1, status="in_review",
    )
    data = SkillCandidateReview(
        expected_revision=1,
        idempotency_key="review-request-2",
        decision="approve_for_evaluation",
    )
    session = SimpleNamespace(scalar=AsyncMock())
    monkeypatch.setattr(
        "orgos_api.experience_candidate_service._locked_candidate_for_review",
        AsyncMock(side_effect=HTTPException(403, "Candidate author cannot review.")),
    )

    with pytest.raises(HTTPException) as error:
        await review_skill_candidate(
            session, candidate.organization_id, candidate.id, data, data.decision
        )
    assert error.value.status_code == 403
    session.scalar.assert_not_awaited()


@pytest.mark.asyncio
async def test_candidate_submit_promotes_only_current_draft_after_source_verification(monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock
    from uuid import uuid4

    from orgos_api.experience_candidate import canonical_candidate_proposal_hash
    from orgos_api.experience_candidate_service import submit_skill_candidate

    proposal = {
        "display_name": "Evidence synthesis",
        "purpose": "Summarize verified evidence",
        "trigger_conditions": ["A case has enough verified evidence"],
        "required_inputs": [],
        "steps": [{"kind": "instruction", "description": "Review source references"}],
        "allowed_tool_codes": [],
        "expected_output": {"format": "markdown", "fields": []},
        "failure_modes": [],
        "stop_conditions": [],
        "escalation_conditions": [],
        "limitations": [],
        "excluded_scenarios": [],
    }
    candidate = SimpleNamespace(
        id=uuid4(), organization_id=uuid4(), source_agent_id=uuid4(),
        current_revision=1, status="draft",
    )
    revision = SimpleNamespace(
        proposal_json=proposal,
        content_hash=canonical_candidate_proposal_hash(proposal),
    )
    data = SkillCandidateCommand(
        expected_revision=1,
        idempotency_key="submit-command-1",
    )
    session = SimpleNamespace(scalar=AsyncMock(return_value=revision))
    monkeypatch.setattr(
        "orgos_api.experience_candidate_service._locked_candidate",
        AsyncMock(return_value=(candidate, "orgos", "author", "human")),
    )
    monkeypatch.setattr(
        "orgos_api.experience_candidate_service._command_replay",
        AsyncMock(return_value=None),
    )
    verify = AsyncMock()
    monkeypatch.setattr(
        "orgos_api.experience_candidate_service._verify_candidate_source",
        verify,
    )
    record = AsyncMock()
    monkeypatch.setattr(
        "orgos_api.experience_candidate_service._record_command",
        record,
    )

    result = await submit_skill_candidate(
        session, candidate.organization_id, candidate.id, data
    )

    assert result.status == "in_review"
    verify.assert_awaited_once_with(session, candidate)
    assert record.await_args.args[3] == "submitted"


@pytest.mark.asyncio
async def test_review_grant_revocation_blocks_even_idempotent_replay(monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock
    from uuid import uuid4

    from orgos_api.experience_candidate_service import review_skill_candidate

    candidate = SimpleNamespace(
        id=uuid4(), organization_id=uuid4(), source_agent_id=uuid4(),
        current_revision=1, status="approved_for_evaluation",
    )
    data = SkillCandidateReview(
        expected_revision=1,
        idempotency_key="review-replay-1",
        decision="approve_for_evaluation",
    )
    session = SimpleNamespace()
    monkeypatch.setattr(
        "orgos_api.experience_candidate_service._locked_candidate_for_review",
        AsyncMock(return_value=(candidate, "orgos", "reviewer", "human")),
    )
    grant_check = AsyncMock(side_effect=HTTPException(403, "Review grant revoked."))
    monkeypatch.setattr(
        "orgos_api.experience_candidate_service._require_active_review_grant",
        grant_check,
    )
    replay = AsyncMock(return_value=candidate)
    monkeypatch.setattr(
        "orgos_api.experience_candidate_service._command_replay",
        replay,
    )

    with pytest.raises(HTTPException) as error:
        await review_skill_candidate(
            session, candidate.organization_id, candidate.id, data, data.decision
        )

    assert error.value.status_code == 403
    replay.assert_not_awaited()