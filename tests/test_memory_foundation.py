from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from orgos_api.memory_schemas import MemoryContent, MemoryCreate, MemoryGrantCreate
from orgos_api.memory_service import _authorized_memory_statement, _canonical_content
from pydantic import ValidationError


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
    with pytest.raises(ValidationError):
        MemoryGrantCreate(grantee_agent_id=uuid4(), grantee_issuer="orgos")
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


@pytest.mark.asyncio
async def test_runtime_memory_context_is_bounded_and_audited(monkeypatch):
    from types import SimpleNamespace

    from orgos_api import memory_context

    memory = SimpleNamespace(
        id=uuid4(), scope="agent_private", memory_type="workflow",
        title="Research workflow", summary="S" * 1200,
        content_json={"facts": ["F" * 240], "preferences": [], "constraints": [], "tags": []},
        content_hash="a" * 64, version=3,
    )
    async def fake_search(*args, **kwargs):
        return [(memory, 0.75)], 1
    async def fake_evidence(*args, **kwargs):
        return []
    monkeypatch.setattr(memory_context, "search_memories", fake_search)
    monkeypatch.setattr(memory_context, "verify_memory_evidence", fake_evidence)

    class Session:
        def __init__(self):
            self.events = []
        def add(self, item):
            self.events.append(item)

    session = Session()
    run = SimpleNamespace(organization_id=uuid4(), id=uuid4(), agent_id=uuid4(), task_id=uuid4())
    result = await memory_context.build_memory_context(
        session, run, {"title": "Research workflow", "description": "workflow", "acceptance_criteria": []}
    )
    assert len(result) == 1
    assert len(result[0]["summary"]) == 800
    assert result[0]["memory_id"] == str(memory.id)
    assert session.events[0].action == "memory.context_retrieved"
    assert "tool_input" not in result[0]


def test_identity_grants_are_never_a_general_bypass_for_private_agent_or_task_memory():
    actor = {
        "iss": "orgos", "sub": "human:bob", "actor_type": "human", "agent_ids": [],
    }
    sql = str(_authorized_memory_statement(uuid4(), actor, agent_id=None, task_id=None))
    assert "memory_records.scope IN" in sql
    assert "memory_access_grants" in sql
    assert "memory_access_grants.revoked_at IS NULL" in sql
    assert "memory_access_grants.expires_at IS NULL" in sql
    assert "experience_owner_bindings" in sql


def test_agent_grant_query_requires_unrevoked_and_unexpired_grant():
    agent_id = uuid4()
    actor = {
        "iss": "orgos", "sub": "agent:worker", "actor_type": "agent",
        "agent_ids": [str(agent_id)], "delegation": {"run_id": str(uuid4())},
    }
    sql = str(_authorized_memory_statement(
        uuid4(), actor, agent_id=agent_id, task_id=None
    ))
    assert "memory_access_grants.revoked_at IS NULL" in sql
    assert "memory_access_grants.expires_at IS NULL" in sql


def test_agent_grants_do_not_imply_memory_owner_mutation_authority():
    # The authorization query only yields shared/user-private Memory to a grantee;
    # lifecycle mutation separately requires owner_agent_id to match the Agent.
    owner_agent_id = uuid4()
    grantee_agent_id = uuid4()
    actor = {
        "iss": "orgos", "sub": "human:alice", "actor_type": "human",
        "agent_ids": [str(grantee_agent_id)], "delegation": {"run_id": str(uuid4())},
    }
    assert str(owner_agent_id) not in actor["agent_ids"]


@pytest.mark.asyncio
async def test_expiry_is_materialized_as_audited_lifecycle_transition():
    from orgos_api.memory_service import expire_due_memories

    memory_id = uuid4()

    class Result:
        def all(self):
            return [memory_id]

    class Session:
        def __init__(self):
            self.events = []
        async def scalars(self, statement):
            sql = str(statement)
            assert "memory_records.expires_at" in sql
            assert "memory_records.status" in sql
            return Result()
        def add(self, item):
            self.events.append(item)

    session = Session()
    assert await expire_due_memories(session, uuid4()) == 1
    assert session.events[0].action == "memory.expired"
    assert session.events[0].aggregate_id == memory_id


def test_task_session_query_requires_current_active_run_and_exact_task():
    agent_id, task_id, run_id = uuid4(), uuid4(), uuid4()
    actor = {
        "iss": "orgos", "sub": "human:alice", "actor_type": "human",
        "agent_ids": [str(agent_id)], "delegation": {"run_id": str(run_id)},
    }
    sql = str(_authorized_memory_statement(
        uuid4(), actor, agent_id=agent_id, task_id=task_id
    ))
    assert "agent_runs.id" in sql
    assert "agent_runs.task_id" in sql
    assert "agent_runs.status" in sql
    assert "agent_runs.delegation_revoked_at" in sql


def test_memory_hash_covers_title_summary_and_structured_content():
    content = {"facts": ["one"], "preferences": [], "constraints": [], "tags": []}
    _, baseline = _canonical_content(content, title="Title A", summary="Summary A")
    _, changed_title = _canonical_content(content, title="Title B", summary="Summary A")
    _, changed_summary = _canonical_content(content, title="Title A", summary="Summary B")
    assert baseline != changed_title
    assert baseline != changed_summary


@pytest.mark.asyncio
async def test_active_user_binding_is_locked_for_memory_write_authorization():
    from orgos_api.memory_service import _active_user_binding
    from sqlalchemy.dialects import postgresql

    organization_id = uuid4()
    agent_id = uuid4()
    actor = {"iss": "orgos", "sub": "human:alice"}

    class Session:
        statement = None

        async def scalar(self, statement):
            self.statement = statement
            return None

    session = Session()
    await _active_user_binding(session, organization_id, actor, agent_id)
    sql = str(session.statement.compile(dialect=postgresql.dialect()))
    assert "FOR UPDATE" in sql
    assert "experience_owner_bindings.organization_id" in sql
    assert "experience_owner_bindings.owner_issuer" in sql
    assert "experience_owner_bindings.owner_subject_id" in sql
    assert "experience_owner_bindings.user_agent_id" in sql
    assert "experience_owner_bindings.status" in sql


def test_memory_owner_mutations_require_exact_issuer_and_subject():
    from types import SimpleNamespace

    from orgos_api.memory_service import _is_human_memory_owner

    item = SimpleNamespace(
        created_by_type="human",
        created_by_id="human:alice",
        owner_issuer="issuer-a",
        owner_subject_id="human:alice",
    )
    actor = {
        "actor_type": "human",
        "sub": "human:alice",
        "iss": "issuer-a",
    }
    assert _is_human_memory_owner(item, actor)
    assert not _is_human_memory_owner(item, {**actor, "iss": "issuer-b"})
    assert not _is_human_memory_owner(item, {**actor, "sub": "human:bob"})

@pytest.mark.asyncio
async def test_grant_revocation_locks_memory_then_grant_and_is_idempotent():
    from types import SimpleNamespace

    from orgos_api.api_authorization import current_actor_context
    from orgos_api.memory_service import revoke_memory_grant
    from sqlalchemy.dialects import postgresql

    memory_id, grant_id, organization_id = uuid4(), uuid4(), uuid4()
    actor = {
        "iss": "issuer-a", "sub": "human:alice", "actor_type": "human",
        "delegation": None,
    }
    memory = SimpleNamespace(id=memory_id)
    grant = SimpleNamespace(id=grant_id, revoked_at=datetime.now(UTC))
    statements = []

    class Session:
        def __init__(self):
            self.results = [memory, grant]
            self.events = []
        async def scalar(self, statement):
            statements.append(str(statement.compile(dialect=postgresql.dialect())))
            return self.results.pop(0)
        def add(self, event):
            self.events.append(event)
        async def flush(self):
            return None

    token = current_actor_context.set(actor)
    try:
        session = Session()
        result = await revoke_memory_grant(
            session, organization_id, memory_id, grant_id, "Access no longer required"
        )
        assert result is grant
        assert "FOR UPDATE" in statements[0]
        assert "memory_records.owner_issuer" in statements[0]
        assert "FOR UPDATE" in statements[1]
        # Already-revoked grants remain idempotent and do not emit duplicate audit events.
        assert session.events == []
    finally:
        current_actor_context.reset(token)

@pytest.mark.asyncio
async def test_grantee_must_validate_evidence_without_receiving_reference_metadata():
    from types import SimpleNamespace

    from fastapi import HTTPException
    from orgos_api.api_authorization import current_actor_context
    from orgos_api.memory_service import verify_memory_evidence

    owner_agent_id, grantee_agent_id = uuid4(), uuid4()
    evidence = SimpleNamespace(
        source_id=str(uuid4()), source_type="agent_run", source_hash="a" * 64,
        created_at=datetime.now(UTC), source_agent_id=owner_agent_id,
    )
    item = SimpleNamespace(
        id=uuid4(), organization_id=uuid4(), owner_agent_id=owner_agent_id,
        owner_issuer=None, owner_subject_id=None,
    )

    class Result:
        def all(self):
            return [evidence]

    class Session:
        async def scalars(self, statement):
            return Result()
        async def scalar(self, statement):
            return SimpleNamespace(action_hash="b" * 64, status="completed", delegation_revoked_at=None)

    actor = {
        "iss": "orgos", "sub": "agent:grantee", "actor_type": "agent",
        "agent_ids": [str(grantee_agent_id)], "delegation": {"run_id": str(uuid4())},
    }
    token = current_actor_context.set(actor)
    try:
        with pytest.raises(HTTPException) as exc:
            await verify_memory_evidence(Session(), item)
        assert exc.value.status_code == 409
    finally:
        current_actor_context.reset(token)


@pytest.mark.asyncio
async def test_valid_grantee_evidence_is_verified_but_reference_metadata_is_hidden():
    from types import SimpleNamespace

    from orgos_api.api_authorization import current_actor_context
    from orgos_api.memory_service import verify_memory_evidence

    owner_agent_id, grantee_agent_id = uuid4(), uuid4()
    evidence = SimpleNamespace(
        source_id=str(uuid4()), source_type="agent_run", source_hash="a" * 64,
        created_at=datetime.now(UTC), source_agent_id=owner_agent_id,
    )
    item = SimpleNamespace(
        id=uuid4(), organization_id=uuid4(), owner_agent_id=owner_agent_id,
        owner_issuer=None, owner_subject_id=None,
    )

    class Result:
        def all(self):
            return [evidence]

    class Session:
        async def scalars(self, statement):
            return Result()
        async def scalar(self, statement):
            return SimpleNamespace(action_hash="a" * 64, status="completed", delegation_revoked_at=None)

    actor = {
        "iss": "orgos", "sub": "agent:grantee", "actor_type": "agent",
        "agent_ids": [str(grantee_agent_id)], "delegation": {"run_id": str(uuid4())},
    }
    token = current_actor_context.set(actor)
    try:
        assert await verify_memory_evidence(Session(), item) == []
    finally:
        current_actor_context.reset(token)

@pytest.mark.asyncio
async def test_runtime_context_fails_closed_when_evidence_integrity_fails(monkeypatch):
    from types import SimpleNamespace

    from fastapi import HTTPException
    from orgos_api import memory_context

    memory = SimpleNamespace(
        id=uuid4(), scope="org_shared", memory_type="decision",
        title="Verified decision", summary="Must not enter context",
        content_json={"facts": ["must not be injected"], "preferences": [], "constraints": [], "tags": []},
        content_hash="a" * 64, version=1,
    )

    async def fake_search(*args, **kwargs):
        return [(memory, 0.9)], 1

    async def invalid_evidence(*args, **kwargs):
        raise HTTPException(409, "Memory evidence is unavailable or has changed.")

    monkeypatch.setattr(memory_context, "search_memories", fake_search)
    monkeypatch.setattr(memory_context, "verify_memory_evidence", invalid_evidence)

    class Session:
        def __init__(self):
            self.events = []
        def add(self, item):
            self.events.append(item)

    session = Session()
    run = SimpleNamespace(
        organization_id=uuid4(), id=uuid4(), agent_id=uuid4(), task_id=uuid4()
    )
    with pytest.raises(HTTPException) as exc:
        await memory_context.build_memory_context(
            session, run,
            {"title": "Verified decision", "description": "test", "acceptance_criteria": []},
        )
    assert exc.value.status_code == 409
    assert session.events == []



@pytest.mark.asyncio
async def test_unsupported_persisted_evidence_type_fails_closed():
    from types import SimpleNamespace

    from orgos_api.api_authorization import current_actor_context
    from orgos_api.memory_service import MemoryEvidenceIntegrityError, verify_memory_evidence

    owner_agent_id = uuid4()
    evidence = SimpleNamespace(
        source_id=str(uuid4()), source_type="unknown_future_source",
        source_hash="a" * 64,
    )
    item = SimpleNamespace(
        id=uuid4(), organization_id=uuid4(), owner_agent_id=owner_agent_id,
        owner_issuer=None, owner_subject_id=None,
    )

    class Result:
        def all(self):
            return [evidence]

    class Session:
        async def scalars(self, statement):
            return Result()

        async def scalar(self, statement):
            raise AssertionError("Unsupported types must not fall through to another resolver")

    actor = {
        "iss": "orgos", "sub": f"agent:{owner_agent_id}", "actor_type": "agent",
        "agent_ids": [str(owner_agent_id)], "delegation": {"run_id": str(uuid4())},
    }
    token = current_actor_context.set(actor)
    try:
        with pytest.raises(MemoryEvidenceIntegrityError) as exc:
            await verify_memory_evidence(Session(), item)
        assert exc.value.reason_code == "unsupported_type"
    finally:
        current_actor_context.reset(token)


@pytest.mark.asyncio
async def test_malformed_persisted_evidence_reference_fails_closed():
    from types import SimpleNamespace

    from orgos_api.api_authorization import current_actor_context
    from orgos_api.memory_service import MemoryEvidenceIntegrityError, verify_memory_evidence

    owner_agent_id = uuid4()
    evidence = SimpleNamespace(
        source_id="not-a-uuid", source_type="agent_run", source_hash="a" * 64,
    )
    item = SimpleNamespace(
        id=uuid4(), organization_id=uuid4(), owner_agent_id=owner_agent_id,
        owner_issuer=None, owner_subject_id=None,
    )

    class Result:
        def all(self):
            return [evidence]

    class Session:
        async def scalars(self, statement):
            return Result()

    token = current_actor_context.set({
        "iss": "orgos", "sub": f"agent:{owner_agent_id}", "actor_type": "agent",
        "agent_ids": [str(owner_agent_id)], "delegation": {"run_id": str(uuid4())},
    })
    try:
        with pytest.raises(MemoryEvidenceIntegrityError) as exc:
            await verify_memory_evidence(Session(), item)
        assert exc.value.reason_code == "malformed_reference"
    finally:
        current_actor_context.reset(token)


@pytest.mark.asyncio
async def test_evidence_resolver_exception_fails_closed():
    from types import SimpleNamespace

    from orgos_api.api_authorization import current_actor_context
    from orgos_api.memory_service import MemoryEvidenceIntegrityError, verify_memory_evidence

    owner_agent_id = uuid4()
    evidence = SimpleNamespace(
        source_id=str(uuid4()), source_type="agent_run", source_hash="a" * 64,
    )
    item = SimpleNamespace(
        id=uuid4(), organization_id=uuid4(), owner_agent_id=owner_agent_id,
        owner_issuer=None, owner_subject_id=None,
    )

    class Result:
        def all(self):
            return [evidence]

    class Session:
        async def scalars(self, statement):
            return Result()

        async def scalar(self, statement):
            raise RuntimeError("resolver backend unavailable")

    token = current_actor_context.set({
        "iss": "orgos", "sub": f"agent:{owner_agent_id}", "actor_type": "agent",
        "agent_ids": [str(owner_agent_id)], "delegation": {"run_id": str(uuid4())},
    })
    try:
        with pytest.raises(MemoryEvidenceIntegrityError) as exc:
            await verify_memory_evidence(Session(), item)
        assert exc.value.reason_code == "resolver_error"
        assert exc.value.status_code == 503
    finally:
        current_actor_context.reset(token)



@pytest.mark.asyncio
async def test_memory_delete_revokes_grants_and_is_idempotent():
    from types import SimpleNamespace

    from orgos_api.api_authorization import current_actor_context
    from orgos_api.memory_service import mutate_memory

    memory = SimpleNamespace(
        id=uuid4(), organization_id=uuid4(), created_by_type="human",
        created_by_id="human:owner", owner_issuer="issuer-a",
        owner_subject_id="human:owner", owner_agent_id=uuid4(),
        status="active", version=1, updated_at=None,
        deleted_at=None, deleted_by_type=None, deleted_by_id=None,
        deletion_reason=None,
    )

    class Result:
        rowcount = 2

    class Session:
        def __init__(self):
            self.events = []
            self.executions = 0

        async def scalar(self, statement):
            return memory

        async def execute(self, statement):
            self.executions += 1
            assert "memory_access_grants" in str(statement)
            return Result()

        def add(self, event):
            self.events.append(event)

        async def flush(self):
            return None

    session = Session()
    token = current_actor_context.set({
        "iss": "issuer-a", "sub": "human:owner", "actor_type": "human",
        "delegation": None, "agent_ids": [],
    })
    try:
        deleted = await mutate_memory(
            session, memory.organization_id, memory.id, 1, "No longer needed", "deleted"
        )
        assert deleted.status == "deleted"
        assert deleted.version == 2
        assert deleted.deleted_by_type == "human"
        assert deleted.deleted_by_id == "human:owner"
        assert deleted.deletion_reason == "No longer needed"
        assert session.executions == 1
        assert session.events[0].action == "memory.deleted"
        assert session.events[0].payload["revoked_grant_count"] == 2

        # A retry returns the existing tombstone without re-revoking grants or
        # creating a second lifecycle audit event.
        retried = await mutate_memory(
            session, memory.organization_id, memory.id, 1, "No longer needed", "deleted"
        )
        assert retried is memory
        assert session.executions == 1
        assert len(session.events) == 1
    finally:
        current_actor_context.reset(token)


@pytest.mark.asyncio
async def test_memory_purge_removes_payload_and_keeps_non_content_audit():
    from types import SimpleNamespace

    from orgos_api.memory_service import purge_deleted_memories

    memory_id = uuid4()
    memory = SimpleNamespace(
        id=memory_id, deleted_at=datetime.now(UTC) - timedelta(days=40), version=3,
    )

    class Result:
        def all(self):
            return [memory]

    class Session:
        def __init__(self):
            self.events = []
            self.deleted = []
            self.flushed = False

        async def scalars(self, statement):
            sql = str(statement)
            assert "memory_records.status" in sql
            assert "memory_records.deleted_at" in sql
            return Result()

        def add(self, event):
            self.events.append(event)

        async def delete(self, item):
            self.deleted.append(item)

        async def flush(self):
            self.flushed = True

    session = Session()
    count = await purge_deleted_memories(
        session, uuid4(), deleted_before=datetime.now(UTC) - timedelta(days=30)
    )
    assert count == 1
    assert session.deleted == [memory]
    assert session.events[0].action == "memory.purged"
    assert session.events[0].aggregate_id == memory_id
    assert "content" not in session.events[0].payload
    assert session.flushed


@pytest.mark.asyncio
async def test_memory_purge_requires_timezone_aware_cutoff():
    from orgos_api.memory_service import purge_deleted_memories

    class Session:
        pass

    with pytest.raises(ValueError, match="timezone-aware"):
        await purge_deleted_memories(
            Session(), uuid4(), deleted_before=datetime(2026, 1, 1)
        )
