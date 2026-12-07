from datetime import UTC, datetime
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import HTTPException

from orgos_api.experience_candidate import canonical_candidate_proposal_hash
from orgos_api.experience_candidate_read_routes import _list_item


def test_candidate_read_projection_is_owner_private_and_integrity_checked() -> None:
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
    candidate_id = uuid4()
    revision_id = uuid4()
    now = datetime.now(UTC)
    candidate = SimpleNamespace(
        id=candidate_id,
        experience_id=uuid4(),
        assessment_id=uuid4(),
        source_agent_id=uuid4(),
        status="in_review",
        candidate_policy_version="candidate-v1",
        current_revision=1,
        created_at=now,
        updated_at=now,
    )
    revision = SimpleNamespace(
        id=revision_id,
        revision=1,
        schema_version=1,
        proposal_json=proposal,
        content_hash=canonical_candidate_proposal_hash(proposal),
        created_at=now,
    )

    result = _list_item(candidate, revision)
    assert result.revision.proposal_json["display_name"] == "Evidence synthesis"
    assert result.status == "in_review"
    assert "owner_issuer" not in result.model_dump()
    assert "owner_subject_id" not in result.model_dump()


def test_candidate_read_projection_fails_closed_on_revision_hash_mismatch() -> None:
    now = datetime.now(timezone.utc)
    candidate = SimpleNamespace(
        id=uuid4(),
        experience_id=uuid4(),
        assessment_id=uuid4(),
        source_agent_id=uuid4(),
        status="in_review",
        candidate_policy_version="candidate-v1",
        current_revision=1,
        created_at=now,
        updated_at=now,
    )
    revision = SimpleNamespace(
        id=uuid4(),
        revision=1,
        schema_version=1,
        proposal_json={"display_name": "Tampered"},
        content_hash="0" * 64,
        created_at=now,
    )
    with pytest.raises(HTTPException) as error:
        _list_item(candidate, revision)
    assert error.value.status_code == 409


def test_candidate_query_is_scoped_to_human_owner_organization_and_agent() -> None:
    from orgos_api.api_authorization import current_actor_context
    from orgos_api.experience_candidate_read_routes import _candidate_query

    organization_id = uuid4()
    agent_id = uuid4()
    token = current_actor_context.set({
        "iss": "orgos",
        "sub": "human:alice",
        "actor_type": "human",
        "agent_ids": [str(agent_id)],
    })
    try:
        statement = _candidate_query(organization_id)
    finally:
        current_actor_context.reset(token)

    sql = str(statement)
    assert "skill_candidates.organization_id" in sql
    assert "skill_candidates.owner_issuer" in sql
    assert "skill_candidates.owner_subject_id" in sql
    assert "skill_candidates.owner_actor_type" in sql
    assert "skill_candidates.source_agent_id" in sql


def test_candidate_query_rejects_non_human_owner() -> None:
    from orgos_api.api_authorization import current_actor_context
    from orgos_api.experience_candidate_read_routes import _candidate_query

    token = current_actor_context.set({
        "iss": "orgos",
        "sub": "agent:writer",
        "actor_type": "agent",
        "agent_ids": ["*"],
    })
    try:
        with pytest.raises(HTTPException) as error:
            _candidate_query(uuid4())
    finally:
        current_actor_context.reset(token)
    assert error.value.status_code == 403
