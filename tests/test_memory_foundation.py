from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from pydantic import ValidationError

from orgos_api.memory_schemas import MemoryContent, MemoryCreate, MemoryGrantCreate
from orgos_api.memory_service import _authorized_memory_statement, _canonical_content


def test_memory_content_rejects_raw_prompt_and_tool_payload_fields():
    with pytest.raises(ValidationError):
        MemoryContent.model_validate({"facts": ["safe"], "raw_prompt": "private transcript"})
    with pytest.raises(ValidationError):
        MemoryContent.model_validate({"tool_input": {"password": "secret"}})


def test_memory_content_hash_is_canonical_and_stable():
    left, left_hash = _canonical_content({"facts": ["one"], "tags": ["work"]})
    right, right_hash = _canonical_content({"tags": ["work"], "facts": ["one"]})
    assert left == right
    assert left_hash == right_hash
    assert len(left_hash) == 64


def test_task_session_requires_task_and_expiry():
    with pytest.raises(ValidationError):
        MemoryCreate(
            scope="task_session", owner_agent_id=uuid4(), memory_type="task_context",
            title="Task context", summary="bounded summary",
            content=MemoryContent(), task_id=None,
        )
    item = MemoryCreate(
        scope="task_session", owner_agent_id=uuid4(), task_id=uuid4(),
        expires_at=datetime.now(UTC) + timedelta(minutes=10),
        memory_type="task_context", title="Task context", summary="bounded summary",
        content=MemoryContent(),
    )
    assert item.scope == "task_session"


def test_memory_grant_requires_exactly_one_target():
    with pytest.raises(ValidationError):
        MemoryGrantCreate()
    with pytest.raises(ValidationError):
        MemoryGrantCreate(grantee_agent_id=uuid4(), grantee_issuer="orgos", grantee_subject_id="human:1")
    assert MemoryGrantCreate(grantee_agent_id=uuid4()).grantee_agent_id is not None


def test_authorized_query_contains_scope_and_lifecycle_filters():
    actor = {"iss": "orgos", "sub": "human:alice", "actor_type": "human", "agent_ids": []}
    statement = _authorized_memory_statement(uuid4(), actor, agent_id=None, task_id=None)
    sql = str(statement)
    assert "memory_records.organization_id" in sql
    assert "memory_records.status" in sql
    assert "memory_records.expires_at" in sql
    assert "memory_records.scope" in sql


def test_human_principal_does_not_gain_agent_private_scope_from_agent_membership():
    actor = {
        "iss": "orgos", "sub": "human:alice", "actor_type": "human",
        "agent_ids": [str(uuid4())],
    }
    statement = _authorized_memory_statement(uuid4(), actor, agent_id=None, task_id=None)
    sql = str(statement)
    assert "memory_records.scope" in sql
    # The human branch is limited to user_private/org_shared plus explicit grants.
    assert "agent_private" not in sql


def test_delegated_agent_query_is_scoped_to_its_agent_and_active_lifecycle():
    agent_id = uuid4()
    actor = {
        "iss": "orgos", "sub": "human:alice", "actor_type": "human",
        "agent_ids": [str(agent_id)], "delegation": {"run_id": str(uuid4())},
    }
    statement = _authorized_memory_statement(uuid4(), actor, agent_id=agent_id, task_id=None)
    sql = str(statement)
    assert "memory_records.owner_agent_id" in sql
    assert "memory_records.status" in sql
    assert "memory_records.expires_at" in sql
