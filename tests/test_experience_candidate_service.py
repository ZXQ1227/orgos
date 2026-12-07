from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from fastapi import HTTPException
from orgos_api.api_authorization import current_actor_context
from orgos_api.experience_candidate_service import create_skill_candidate
from orgos_api.experience_schemas import SkillCandidateCreate
from orgos_api.models import AuditEvent, SkillCandidate, SkillCandidateDecision, SkillCandidateRevision


def _create_data():
    return SkillCandidateCreate.model_validate({
        "assessment_id": str(uuid4()),
        "candidate_policy_version": "candidate-v1",
        "idempotency_key": "request-12345678",
        "proposal": {
            "display_name": "Evidence summary",
            "purpose": "Summarize verified evidence for human review",
            "trigger_conditions": ["A case has verified evidence"],
            "required_inputs": [],
            "steps": [
                {"kind": "instruction", "description": "Review verified evidence"},
                {"kind": "human_review", "description": "Require human confirmation"},
            ],
            "allowed_tool_codes": [],
            "expected_output": {
                "format": "json",
                "fields": [{
                    "name": "summary",
                    "data_type": "string",
                    "required": True,
                    "description": "Evidence summary",
                }],
            },
            "failure_modes": ["Evidence is unavailable"],
            "stop_conditions": ["Evidence integrity cannot be verified"],
            "escalation_conditions": ["Conflicting evidence is found"],
            "limitations": ["Does not make enforcement decisions"],
            "excluded_scenarios": ["Unverified evidence"],
        },
    })


def _snapshot_result():
    return {
        "experience_version": 4,
        "content_hash": "a" * 64,
        "occurrence_set_hash": "b" * 64,
        "assessment_schema_version": 1,
        "scoring_policy_version": "ce1-quality-v1",
        "assessment_type": "deterministic",
        "assessment_hash": "c" * 64,
        "score": 95,
        "signals_json": {"occurrence_count": 5},
        "integrity_status": "verified",
    }


def _setup(
    monkeypatch, data, *, existing=None, assessment_hash="c" * 64,
    organization_id=None, experience_id=None,
):
    from orgos_api import experience_candidate_service as service

    organization_id = organization_id or uuid4()
    experience_id = experience_id or uuid4()
    agent_id = uuid4()
    experience = SimpleNamespace(
        id=experience_id,
        organization_id=organization_id,
        source_agent_id=agent_id,
        owner_issuer="orgos",
        owner_subject_id="user:alice",
        owner_actor_type="human",
        status="accepted",
        version=4,
        content_hash="a" * 64,
    )
    assessment = SimpleNamespace(
        id=data.assessment_id,
        organization_id=organization_id,
        experience_id=experience_id,
        experience_version=4,
        content_hash="a" * 64,
        assessment_schema_version=1,
        scoring_policy_version="ce1-quality-v1",
        assessment_type="deterministic",
        occurrence_set_hash="b" * 64,
        assessment_hash=assessment_hash,
        score=95,
        integrity_status="verified",
    )
    snapshot = {
        "experience_version": 4,
        "content_hash": "a" * 64,
        "expected_outcome": "completed",
        "occurrences": [{"id": "occurrence"}],
        "evidence": [{"id": "evidence"}],
    }
    policy = SimpleNamespace(version="candidate-v1")
    monkeypatch.setattr(service, "get_approved_candidate_policy", AsyncMock(return_value=policy))
    monkeypatch.setattr(service, "load_assessment_snapshot", AsyncMock(return_value=snapshot))
    monkeypatch.setattr(service, "evaluate_experience_quality", lambda **_: _snapshot_result())
    monkeypatch.setattr(
        service,
        "evaluate_candidate_eligibility",
        lambda *args, **kwargs: SimpleNamespace(
            eligible=True, policy_version="candidate-v1", reason_codes=()
        ),
    )
    monkeypatch.setattr(service, "require_current_agent_scope", lambda _: None)

    scalar_results = [existing] if existing is not None else [None, experience, None, assessment]
    session = SimpleNamespace(
        scalar=AsyncMock(side_effect=scalar_results),
        add=MagicMock(),
        add_all=MagicMock(),
        flush=AsyncMock(),
        commit=AsyncMock(),
        rollback=AsyncMock(),
        refresh=AsyncMock(),
    )
    token = current_actor_context.set({
        "iss": "orgos",
        "sub": "user:alice",
        "actor_type": "human",
        "org_ids": [str(organization_id)],
        "agent_ids": ["*"],
        "permissions": ["*"],
    })
    return session, organization_id, experience_id, token


@pytest.mark.asyncio
async def test_candidate_creation_commits_candidate_revision_decision_and_audit_atomically(monkeypatch):
    data = _create_data()
    session, organization_id, experience_id, token = _setup(monkeypatch, data)
    try:
        candidate = await create_skill_candidate(session, organization_id, experience_id, data)
    finally:
        current_actor_context.reset(token)

    assert isinstance(candidate, SkillCandidate)
    assert candidate.status == "in_review"
    assert candidate.current_revision == 1
    assert candidate.candidate_policy_version == "candidate-v1"
    assert candidate.source_integrity_status == "verified"
    assert candidate.idempotency_key == data.idempotency_key
    assert session.flush.await_count == 3
    session.commit.assert_awaited_once()
    session.rollback.assert_not_awaited()
    individually_added = [call.args[0] for call in session.add.call_args_list]
    batch_added = session.add_all.call_args.args[0]
    assert sum(isinstance(item, SkillCandidate) for item in individually_added) == 1
    assert sum(isinstance(item, SkillCandidateRevision) for item in individually_added) == 1
    assert sum(isinstance(item, SkillCandidateDecision) for item in batch_added) == 1
    assert sum(isinstance(item, AuditEvent) for item in batch_added) == 1


@pytest.mark.asyncio
async def test_candidate_creation_rejects_assessment_that_no_longer_matches_snapshot(monkeypatch):
    data = _create_data()
    session, organization_id, experience_id, token = _setup(
        monkeypatch, data, assessment_hash="d" * 64
    )
    try:
        with pytest.raises(HTTPException) as exc:
            await create_skill_candidate(session, organization_id, experience_id, data)
    finally:
        current_actor_context.reset(token)

    assert exc.value.status_code == 409
    session.add_all.assert_not_called()
    session.commit.assert_not_awaited()
    session.rollback.assert_awaited_once()


@pytest.mark.asyncio
async def test_candidate_creation_replays_same_idempotency_request_without_duplicate_write(monkeypatch):
    from orgos_api.experience_candidate_service import _request_hash

    data = _create_data()
    organization_id, experience_id = uuid4(), uuid4()
    _, request_hash = _request_hash(organization_id, experience_id, data)
    existing = SimpleNamespace(
        idempotency_request_hash=request_hash,
        created_by_issuer="orgos",
        created_by_subject_id="user:alice",
    )
    session, _, _, token = _setup(
        monkeypatch, data, existing=existing,
        organization_id=organization_id, experience_id=experience_id,
    )
    try:
        candidate = await create_skill_candidate(session, organization_id, experience_id, data)
    finally:
        current_actor_context.reset(token)

    assert candidate is existing
    session.scalar.assert_awaited_once()
    session.add_all.assert_not_called()
    session.commit.assert_not_awaited()
