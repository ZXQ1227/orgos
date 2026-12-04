from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest
from fastapi import HTTPException
from orgos_api.experience_candidate_policy import CandidateEligibilityPolicy
from orgos_api.experience_candidate_policy_registry import (
    CandidatePolicyCreate,
    approve_candidate_policy,
    create_candidate_policy,
    disable_candidate_policy,
    get_approved_candidate_policy,
)
from orgos_api.models import SkillCandidatePolicy, SkillCandidatePolicyDecision
from sqlalchemy import CheckConstraint, ForeignKeyConstraint, UniqueConstraint


def _policy_row(**overrides):
    values = {
        "id": uuid4(),
        "organization_id": uuid4(),
        "version": "candidate-v1",
        "status": "draft",
        "revision": 1,
        "min_occurrences": 3,
        "min_score": 80,
        "allowed_scoring_policy_versions": ["ce1-quality-v1"],
        "created_by_issuer": "orgos",
        "created_by_subject_id": "author",
        "created_by_actor_type": "human",
        "approved_by_issuer": None,
        "approved_by_subject_id": None,
        "approved_by_actor_type": None,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def test_candidate_policy_registry_models_have_tenant_and_version_constraints() -> None:
    policy_table = SkillCandidatePolicy.__table__
    decision_table = SkillCandidatePolicyDecision.__table__

    assert {
        "organization_id", "version", "status", "revision", "min_occurrences",
        "min_score", "allowed_scoring_policy_versions", "created_by_issuer",
        "created_by_subject_id", "approved_by_issuer", "approved_by_subject_id",
    } <= set(policy_table.columns.keys())
    assert any(
        isinstance(item, UniqueConstraint)
        and item.name == "uq_skill_candidate_policies_org_version"
        for item in policy_table.constraints
    )
    assert any(
        isinstance(item, CheckConstraint)
        and item.name == "ck_skill_candidate_policies_separate_approver"
        for item in policy_table.constraints
    )
    policy_fk = next(
        item for item in decision_table.constraints
        if isinstance(item, ForeignKeyConstraint)
        and item.name == "fk_skill_candidate_policy_decisions_policy"
    )
    assert tuple(element.target_fullname for element in policy_fk.elements) == (
        "skill_candidate_policies.id",
        "skill_candidate_policies.organization_id",
        "skill_candidate_policies.version",
    )


def test_policy_create_schema_rejects_duplicate_or_noncanonical_scoring_versions() -> None:
    with pytest.raises(ValueError, match="unique"):
        CandidatePolicyCreate(
            version="candidate-v1",
            min_occurrences=3,
            min_score=80,
            allowed_scoring_policy_versions=["ce1-quality-v1", "ce1-quality-v1"],
        )
    with pytest.raises(ValueError, match="canonical"):
        CandidatePolicyCreate(
            version="candidate-v1",
            min_occurrences=3,
            min_score=80,
            allowed_scoring_policy_versions=[" ce1-quality-v1"],
        )


@pytest.mark.asyncio
async def test_policy_create_requires_human_and_persists_draft_only() -> None:
    session = Mock()
    session.flush = AsyncMock()
    session.commit = AsyncMock()
    session.refresh = AsyncMock()

    with pytest.raises(HTTPException) as error:
        await create_candidate_policy(
            session,
            uuid4(),
            CandidatePolicyCreate(
                version="candidate-v1",
                min_occurrences=3,
                min_score=80,
                allowed_scoring_policy_versions=["ce1-quality-v1"],
            ),
            actor_issuer="orgos",
            actor_subject_id="agent-1",
            actor_type="agent",
        )
    assert error.value.status_code == 403
    session.add.assert_not_called()
    session.commit.assert_not_awaited()


@pytest.mark.asyncio
async def test_policy_approval_requires_separate_human_and_current_revision() -> None:
    row = _policy_row()
    session = Mock()
    session.scalar = AsyncMock(return_value=row)
    session.add = Mock()
    session.commit = AsyncMock()
    session.refresh = AsyncMock()

    with pytest.raises(HTTPException) as error:
        await approve_candidate_policy(
            session,
            row.organization_id,
            row.id,
            1,
            actor_issuer="orgos",
            actor_subject_id="author",
            actor_type="human",
        )
    assert error.value.status_code == 403
    session.commit.assert_not_awaited()

    with pytest.raises(HTTPException) as stale:
        await approve_candidate_policy(
            session,
            row.organization_id,
            row.id,
            2,
            actor_issuer="orgos",
            actor_subject_id="reviewer",
            actor_type="human",
        )
    assert stale.value.status_code == 409
    session.commit.assert_not_awaited()


@pytest.mark.asyncio
async def test_policy_approval_is_revision_checked_and_audited() -> None:
    row = _policy_row()
    session = Mock()
    session.scalar = AsyncMock(return_value=row)
    session.add = Mock()
    session.commit = AsyncMock()
    session.refresh = AsyncMock()

    result = await approve_candidate_policy(
        session,
        row.organization_id,
        row.id,
        1,
        actor_issuer="orgos",
        actor_subject_id="reviewer",
        actor_type="human",
    )

    assert result.status == "approved"
    assert result.revision == 2
    assert result.approved_by_subject_id == "reviewer"
    decisions = [
        call.args[0] for call in session.add.call_args_list
        if isinstance(call.args[0], SkillCandidatePolicyDecision)
    ]
    assert len(decisions) == 1
    assert decisions[0].decision_type == "approved"
    assert decisions[0].policy_revision == 2
    session.commit.assert_awaited_once()
    statement = session.scalar.await_args.args[0]
    assert statement._for_update_arg is not None
    assert statement.get_execution_options().get("populate_existing") is True


@pytest.mark.asyncio
async def test_policy_disable_requires_reason_and_appends_decision() -> None:
    row = _policy_row(
        status="approved",
        revision=2,
        approved_by_issuer="orgos",
        approved_by_subject_id="reviewer",
        approved_by_actor_type="human",
    )
    session = Mock()
    session.scalar = AsyncMock(return_value=row)
    session.add = Mock()
    session.commit = AsyncMock()
    session.refresh = AsyncMock()

    with pytest.raises(HTTPException) as error:
        await disable_candidate_policy(
            session, row.organization_id, row.id, 2, "  ",
            actor_issuer="orgos", actor_subject_id="operator", actor_type="human",
        )
    assert error.value.status_code == 422
    session.commit.assert_not_awaited()

    result = await disable_candidate_policy(
        session, row.organization_id, row.id, 2, "Policy superseded",
        actor_issuer="orgos", actor_subject_id="operator", actor_type="human",
    )
    assert result.status == "disabled"
    assert result.revision == 3
    decision = next(
        call.args[0] for call in session.add.call_args_list
        if isinstance(call.args[0], SkillCandidatePolicyDecision)
    )
    assert decision.decision_type == "disabled"
    assert decision.policy_revision == 3
    assert decision.reason == "Policy superseded"
    session.commit.assert_awaited_once()


@pytest.mark.asyncio
async def test_policy_resolver_requires_explicit_approved_version() -> None:
    session = Mock()
    session.scalar = AsyncMock(return_value=None)
    assert await get_approved_candidate_policy(session, uuid4(), "candidate-v1") is None

    organization_id = uuid4()
    row = _policy_row(
        organization_id=organization_id,
        status="approved",
        revision=2,
        approved_by_issuer="orgos",
        approved_by_subject_id="reviewer",
        approved_by_actor_type="human",
    )
    session.scalar = AsyncMock(return_value=row)
    policy = await get_approved_candidate_policy(session, organization_id, "candidate-v1")
    assert isinstance(policy, CandidateEligibilityPolicy)
    assert policy.organization_id == organization_id
    assert policy.version == "candidate-v1"
    assert policy.status == "approved"
    statement = session.scalar.await_args.args[0]
    assert statement._for_update_arg is not None
    assert statement.get_execution_options().get("populate_existing") is True


@pytest.mark.asyncio
async def test_policy_create_persists_unapproved_version_and_audit_event() -> None:
    session = Mock()
    session.flush = AsyncMock()
    session.commit = AsyncMock()
    session.refresh = AsyncMock()
    organization_id = uuid4()

    result = await create_candidate_policy(
        session,
        organization_id,
        CandidatePolicyCreate(
            version="candidate-v2",
            min_occurrences=4,
            min_score=85,
            allowed_scoring_policy_versions=["ce1-quality-v1"],
        ),
        actor_issuer="orgos",
        actor_subject_id="policy-author",
        actor_type="human",
    )

    assert result.organization_id == organization_id
    assert result.version == "candidate-v2"
    assert result.status == "draft"
    assert result.revision == 1
    assert result.approved_by_subject_id is None
    added = [call.args[0] for call in session.add.call_args_list]
    assert len(added) == 2
    assert added[0] is result
    assert added[1].action == "skill_candidate_policy.created"
    assert added[1].actor_type == "human"
    assert len(added[1].actor_id) == 64
    session.commit.assert_awaited_once()
