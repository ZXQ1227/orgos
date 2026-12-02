from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest
from orgos_api.config import settings
from orgos_api.tool_runtime import (
    _calculate,
    _json_hash,
    execute_tool_call,
    recover_interrupted_tool_calls,
    renew_tool_call_lease,
    resume_parent_after_tool_call,
)
from orgos_api.worker_identity import create_worker_delegation


@pytest.fixture(autouse=True)
def worker_delegation_signing_secret(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        settings, "api_access_token_secret",
        "tool-runtime-test-delegation-secret-at-least-32-bytes",
    )


def _delegated_parent(call: SimpleNamespace) -> SimpleNamespace:
    payload, signature = create_worker_delegation(
        {
            "sub": "user:tool-runtime-test",
            "actor_type": "human",
            "org_ids": ["*"],
            "agent_ids": ["*"],
            "permissions": ["tool.invoke"],
        },
        call.run_id,
        call.organization_id,
        call.agent_id,
    )
    return SimpleNamespace(
        id=call.run_id,
        organization_id=call.organization_id,
        agent_id=call.agent_id,
        status="awaiting_tool_result",
        task_id=uuid4(),
        attempt_count=1,
        next_attempt_at=None,
        lease_owner="worker",
        lease_expires_at="lease",
        cancel_requested_at=None,
        delegation_payload=payload,
        delegation_signature=signature,
        delegation_revoked_at=None,
    )


def test_calculator_supports_bounded_arithmetic() -> None:
    assert _calculate("(12 + 8) * 2") == 40
    assert _calculate("-5 + 2.5") == -2.5


@pytest.mark.parametrize(
    "expression",
    [
        "__import__('os').system('id')",
        "open('/etc/passwd').read()",
        "[x for x in range(10)]",
        "2 ** 99",
    ],
)
def test_calculator_rejects_non_arithmetic_or_excessive_expressions(expression: str) -> None:
    with pytest.raises((ValueError, SyntaxError)):
        _calculate(expression)


def test_calculator_rejects_division_by_zero() -> None:
    with pytest.raises(ZeroDivisionError):
        _calculate("1 / 0")

@pytest.mark.asyncio
async def test_resume_parent_appends_provider_tool_result_once() -> None:
    call_id = uuid4()
    run_id = uuid4()
    organization_id = uuid4()
    provider_call_id = "call_provider_123"
    call = SimpleNamespace(
        id=call_id,
        run_id=run_id,
        organization_id=organization_id,
        agent_id=uuid4(),
        status="completed",
        result_json={"value": 42},
        error_code=None,
        error_message=None,
    )
    parent = _delegated_parent(call)
    linked = SimpleNamespace(payload={
        "tool_call_id": str(call_id),
        "provider_call_id": provider_call_id,
    })
    session = SimpleNamespace(
        scalar=AsyncMock(side_effect=[call, parent, SimpleNamespace(generation=0), None, linked, None]),
        get_bind=Mock(return_value=SimpleNamespace(dialect=SimpleNamespace(name="sqlite"))),
        execute=AsyncMock(),
        add=Mock(),
        commit=AsyncMock(),
    )

    resumed = await resume_parent_after_tool_call(session, call_id)

    assert resumed is True
    assert parent.status == "queued"
    assert parent.next_attempt_at is None
    assert parent.lease_owner is None
    assert parent.lease_expires_at is None
    messages = [
        item.args[0].payload["message"]
        for item in session.add.call_args_list
        if getattr(item.args[0], "event_type", None) == "provider.message"
    ]
    assert messages == [{
        "role": "tool",
        "tool_call_id": provider_call_id,
        "content": '{"value":42}',
    }]
    session.commit.assert_awaited_once()

@pytest.mark.asyncio
async def test_resume_parent_does_not_duplicate_existing_tool_result() -> None:
    call_id = uuid4()
    call = SimpleNamespace(
        id=call_id,
        run_id=uuid4(),
        organization_id=uuid4(),
        agent_id=uuid4(),
        status="completed",
    )
    parent = _delegated_parent(call)
    linked = SimpleNamespace(payload={
        "tool_call_id": str(call_id),
        "provider_call_id": "call_provider_123",
    })
    session = SimpleNamespace(
        scalar=AsyncMock(side_effect=[call, parent, SimpleNamespace(generation=0), None, linked, uuid4()]),
        get_bind=Mock(return_value=SimpleNamespace(dialect=SimpleNamespace(name="sqlite"))),
        execute=AsyncMock(),
        add=Mock(),
        commit=AsyncMock(),
    )

    resumed = await resume_parent_after_tool_call(session, call_id)

    assert resumed is True
    assert parent.status == "queued"
    assert not any(
        getattr(item.args[0], "event_type", None) == "provider.message"
        for item in session.add.call_args_list
    )
    session.commit.assert_awaited_once()

@pytest.mark.asyncio
async def test_execute_tool_call_checks_version_and_runs_calculator() -> None:
    call = SimpleNamespace(
        id=uuid4(),
        organization_id=uuid4(),
        run_id=uuid4(),
        agent_id=uuid4(),
        tool_code="calculator",
        tool_version="1.0.0",
        side_effect_mode="pure",
        status="running",
        input_json={"expression": "6 * 7"},
        input_hash=_json_hash({"expression": "6 * 7"}),
        output_schema_snapshot={
            "type": "object", "required": ["value"],
            "properties": {"value": {"type": "number"}}, "additionalProperties": False,
        },
        requires_approval=False,
        approved_at=None,
        approved_by=None,
        approval_expires_at=None,
        result_json=None,
        output_hash=None,
        completed_at=None,
        error_code=None,
        error_message=None,
    )
    parent = _delegated_parent(call)
    tool = SimpleNamespace(
        enabled=True,
        version="1.0.0",
        side_effect_mode="pure",
        requires_approval=False,
        input_schema={
            "type": "object",
            "required": ["expression"],
            "properties": {"expression": {"type": "string"}},
            "additionalProperties": False,
        },
    )
    session = SimpleNamespace(
        scalar=AsyncMock(side_effect=[call, parent, object(), SimpleNamespace(generation=0), None]),
        get=AsyncMock(return_value=tool),
        get_bind=Mock(return_value=SimpleNamespace(dialect=SimpleNamespace(name="sqlite"))),
        execute=AsyncMock(),
        add=Mock(),
        commit=AsyncMock(),
        refresh=AsyncMock(),
    )

    result = await execute_tool_call(session, call.id)

    assert result.status == "completed"
    assert result.result_json == {"value": 42}
    assert result.output_hash is not None
    session.commit.assert_awaited_once()

@pytest.mark.asyncio
async def test_execute_tool_call_rejects_output_outside_call_schema_snapshot() -> None:
    call = SimpleNamespace(
        id=uuid4(), organization_id=uuid4(), run_id=uuid4(), agent_id=uuid4(),
        tool_code="calculator", tool_version="1.0.0", side_effect_mode="pure",
        status="running", input_json={"expression": "6 * 7"},
        input_hash=_json_hash({"expression": "6 * 7"}),
        output_schema_snapshot={
            "type": "object", "required": ["answer"],
            "properties": {"answer": {"type": "number"}}, "additionalProperties": False,
        },
        requires_approval=False, approved_at=None, approved_by=None,
        approval_expires_at=None, result_json=None, output_hash=None,
        completed_at=None, error_code=None, error_message=None,
    )
    parent = _delegated_parent(call)
    tool = SimpleNamespace(
        enabled=True, version="1.0.0", side_effect_mode="pure",
        requires_approval=False,
        input_schema={
            "type": "object", "required": ["expression"],
            "properties": {"expression": {"type": "string"}},
            "additionalProperties": False,
        },
    )
    session = SimpleNamespace(
        scalar=AsyncMock(side_effect=[call, parent, object(), SimpleNamespace(generation=0), None]),
        get=AsyncMock(return_value=tool),
        get_bind=Mock(return_value=SimpleNamespace(dialect=SimpleNamespace(name="sqlite"))),
        execute=AsyncMock(), add=Mock(), commit=AsyncMock(), refresh=AsyncMock(),
    )

    result = await execute_tool_call(session, call.id)

    assert result.status == "failed"
    assert result.error_code == "tool_execution_failed"
    assert result.result_json is None
    assert "answer" in result.error_message


@pytest.mark.asyncio
async def test_execute_tool_call_fails_closed_when_tool_version_changes() -> None:
    call = SimpleNamespace(
        id=uuid4(),
        organization_id=uuid4(),
        run_id=uuid4(),
        agent_id=uuid4(),
        tool_code="calculator",
        tool_version="1.0.0",
        status="running",
        input_json={"expression": "1 + 1"},
        input_hash=_json_hash({"expression": "1 + 1"}),
        requires_approval=False,
        approved_at=None,
        approved_by=None,
        approval_expires_at=None,
        result_json=None,
        output_hash=None,
        completed_at=None,
        error_code=None,
        error_message=None,
    )
    parent = _delegated_parent(call)
    tool = SimpleNamespace(
        enabled=True,
        version="2.0.0",
        side_effect_mode="non_idempotent",
        requires_approval=False,
        input_schema={"type": "object"},
    )
    session = SimpleNamespace(
        scalar=AsyncMock(side_effect=[call, parent, object(), SimpleNamespace(generation=0), None]),
        get=AsyncMock(return_value=tool),
        get_bind=Mock(return_value=SimpleNamespace(dialect=SimpleNamespace(name="sqlite"))),
        execute=AsyncMock(),
        add=Mock(),
        commit=AsyncMock(),
        refresh=AsyncMock(),
    )

    result = await execute_tool_call(session, call.id)

    assert result.status == "failed"
    assert result.error_code == "tool_execution_failed"
    assert "version changed" in result.error_message
    assert result.result_json is None

@pytest.mark.asyncio
async def test_execute_tool_call_rejects_expired_approval() -> None:
    call = SimpleNamespace(
        id=uuid4(),
        organization_id=uuid4(),
        run_id=uuid4(),
        agent_id=uuid4(),
        tool_code="python_sandbox",
        tool_version="1.0.0",
        status="running",
        input_json={"code": "print('safe')"},
        input_hash=_json_hash({"code": "print('safe')"}),
        requires_approval=True,
        approved_at=datetime.now(UTC) - timedelta(minutes=20),
        approved_by="human:local-dev",
        approval_expires_at=datetime.now(UTC) - timedelta(minutes=5),
        result_json=None,
        output_hash=None,
        completed_at=None,
        error_code=None,
        error_message=None,
    )
    parent = _delegated_parent(call)
    tool = SimpleNamespace(
        enabled=True,
        version="1.0.0",
        side_effect_mode="non_idempotent",
        requires_approval=True,
        input_schema={
            "type": "object",
            "required": ["code"],
            "properties": {"code": {"type": "string"}},
            "additionalProperties": False,
        },
    )
    session = SimpleNamespace(
        scalar=AsyncMock(side_effect=[call, parent, object(), SimpleNamespace(generation=0), None]),
        get=AsyncMock(return_value=tool),
        get_bind=Mock(return_value=SimpleNamespace(dialect=SimpleNamespace(name="sqlite"))),
        execute=AsyncMock(),
        add=Mock(),
        commit=AsyncMock(),
        refresh=AsyncMock(),
    )

    result = await execute_tool_call(session, call.id)

    assert result.status == "failed"
    assert result.error_code == "tool_execution_failed"
    assert "current approval bound to its exact execution scope" in result.error_message


@pytest.mark.asyncio
async def test_execute_tool_call_rejects_wrong_or_expired_worker_lease() -> None:
    call = SimpleNamespace(
        id=uuid4(),
        status="running",
        lease_owner="worker-a",
        lease_expires_at=datetime.now(UTC) + timedelta(minutes=1),
    )
    session = SimpleNamespace(
        scalar=AsyncMock(return_value=call),
        get=AsyncMock(),
    )

    with pytest.raises(RuntimeError, match="active tool-call lease"):
        await execute_tool_call(session, call.id, "worker-b")

    session.get.assert_not_awaited()

@pytest.mark.asyncio
async def test_execute_tool_call_rejects_expired_lease_even_for_owner() -> None:
    call = SimpleNamespace(
        id=uuid4(),
        status="running",
        lease_owner="worker-a",
        lease_expires_at=datetime.now(UTC) - timedelta(seconds=1),
    )
    session = SimpleNamespace(
        scalar=AsyncMock(return_value=call),
        get=AsyncMock(),
    )

    with pytest.raises(RuntimeError, match="active tool-call lease"):
        await execute_tool_call(session, call.id, "worker-a")

    session.get.assert_not_awaited()


@pytest.mark.asyncio
async def test_renew_tool_call_lease_requires_current_owner_and_generation() -> None:
    call = SimpleNamespace(
        lease_heartbeat_at=None,
        lease_expires_at=None,
    )
    session = SimpleNamespace(
        scalar=AsyncMock(return_value=call),
        commit=AsyncMock(),
    )

    renewed = await renew_tool_call_lease(
        session, uuid4(), "worker-a", 4
    )

    assert renewed is True
    assert call.lease_heartbeat_at is not None
    assert call.lease_expires_at > call.lease_heartbeat_at
    session.commit.assert_awaited_once()


@pytest.mark.asyncio
async def test_recover_interrupted_tool_calls_requeues_only_pure_tools() -> None:
    pure = SimpleNamespace(
        id=uuid4(), organization_id=uuid4(), run_id=uuid4(),
        side_effect_mode="pure", lease_owner="dead-worker",
        lease_expires_at=datetime.now(UTC) - timedelta(seconds=1),
        lease_generation=2, status="running", error_code="old",
        error_message="old", completed_at=None, tool_code="calculator",
    )
    side_effecting = SimpleNamespace(
        id=uuid4(), organization_id=uuid4(), run_id=uuid4(),
        side_effect_mode="non_idempotent", lease_owner="dead-worker",
        lease_expires_at=datetime.now(UTC) - timedelta(seconds=1),
        lease_generation=7, status="running", error_code=None,
        error_message=None, completed_at=None, tool_code="external_action",
        tool_version="1.0.0", input_hash="d" * 64,
        idempotency_key="interrupted-call-key-0001",
    )
    result = SimpleNamespace(all=lambda: [pure, side_effecting])
    session = SimpleNamespace(
        scalars=AsyncMock(side_effect=[result, SimpleNamespace(all=lambda: [])]),
        scalar=AsyncMock(side_effect=[None, None, None, None]),
        add=Mock(),
        flush=AsyncMock(),
        commit=AsyncMock(),
    )

    recovered = await recover_interrupted_tool_calls(session)

    assert recovered == 2
    assert pure.status == "queued"
    assert pure.lease_owner is None
    assert pure.error_code is None
    assert side_effecting.status == "unknown_outcome"
    assert side_effecting.error_code == "tool_worker_interrupted"
    assert side_effecting.lease_owner is None
    event_types = [
        item.args[0].event_type
        for item in session.add.call_args_list
        if hasattr(item.args[0], "event_type")
    ]
    assert "tool.call_requeued" in event_types
    assert "tool.call_unknown_outcome" in event_types
    assert "case_opened" in event_types
    session.commit.assert_awaited_once()


@pytest.mark.asyncio
async def test_unknown_outcome_does_not_resume_parent_before_operator_reconciliation() -> None:
    call = SimpleNamespace(
        id=uuid4(),
        status="unknown_outcome",
    )
    session = SimpleNamespace(
        scalar=AsyncMock(return_value=call),
        add=Mock(),
        commit=AsyncMock(),
    )

    resumed = await resume_parent_after_tool_call(session, call.id)

    assert resumed is False
    session.scalar.assert_awaited_once()
    session.add.assert_not_called()
    session.commit.assert_not_awaited()
