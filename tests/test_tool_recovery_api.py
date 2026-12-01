import asyncio
import hashlib
import hmac
import json
import os
from collections.abc import Iterator
from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from orgos_api.approval_auth import get_approval_actor
from orgos_api.config import settings
from orgos_api.database import get_session_factory
from orgos_api.execution_provider import OpenAICompatibleProvider, ProviderTool
from orgos_api.main import app
from orgos_api.models import (
    AgentInstance,
    AgentRun,
    AgentRunEvent,
    AgentToolCall,
    AgentToolGrant,
    Base,
    Organization,
    Role,
    Task,
    ToolDefinition,
    ToolRecoveryCase,
    ToolRecoveryEvent,
)
from orgos_api.recovery_evidence import canonical_evidence_payload
from orgos_api.tool_recovery import ensure_tool_recovery_case
from orgos_api.tool_runtime import create_tool_call, execute_tool_call, resume_parent_after_tool_call
from sqlalchemy import create_engine, select, text
from sqlalchemy.engine import Engine


@pytest.fixture(autouse=True)
def clean_database() -> Iterator[None]:
    if not settings.database_url:
        pytest.skip("DATABASE_URL is required for tool recovery integration tests")
    engine: Engine = create_engine(settings.database_url)
    with engine.begin() as connection:
        Base.metadata.drop_all(connection)
        Base.metadata.create_all(connection)
    yield
    with engine.begin() as connection:
        Base.metadata.drop_all(connection)
    engine.dispose()


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    actor = {
        "sub": "user:recovery-operator",
        "org_ids": [],
        "agent_ids": ["*"],
        "permissions": ["tool.recovery.manage"],
    }
    monkeypatch.setitem(app.dependency_overrides, get_approval_actor, lambda: actor)
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.pop(get_approval_actor, None)


async def seed_unknown_call() -> tuple[str, str, str]:
    factory = get_session_factory()
    async with factory() as session:
        org = Organization(name="Recovery Co", slug=f"recovery-{uuid4().hex[:8]}")
        session.add(org)
        await session.flush()
        role = Role(
            organization_id=org.id,
            name="Operator",
            code="operator",
            responsibility="Operate tools",
        )
        session.add(role)
        await session.flush()
        agent = AgentInstance(
            organization_id=org.id,
            role_id=role.id,
            display_name="Recovery Agent",
        )
        session.add(agent)
        await session.flush()
        task = Task(
            organization_id=org.id,
            title="Reconcile external operation",
            description="Test task",
        )
        session.add(task)
        await session.flush()
        run = AgentRun(
            organization_id=org.id,
            task_id=task.id,
            agent_id=agent.id,
            status="awaiting_tool_result",
            risk_level="medium",
            action_hash="a" * 64,
            idempotency_key=f"run-{uuid4()}",
        )
        tool = ToolDefinition(
            code="external_action",
            name="External Action",
            description="Test external side effect",
            version="1.0.0",
            risk_level="medium",
            requires_approval=True,
            execution_mode="remote_http",
            side_effect_mode="non_idempotent",
            input_schema={"type": "object"},
            output_schema={
                "type": "object",
                "required": ["receipt_id", "status"],
                "properties": {
                    "receipt_id": {"type": "string"},
                    "status": {"type": "string", "enum": ["issued"]},
                },
                "additionalProperties": False,
            },
            timeout_seconds=10,
            enabled=True,
        )
        session.add_all([run, tool])
        await session.flush()
        grant = AgentToolGrant(
            organization_id=org.id,
            agent_id=agent.id,
            tool_code=tool.code,
            enabled=True,
            granted_by="user:test",
            revision=1,
            reason="Test grant",
        )
        call = AgentToolCall(
            organization_id=org.id,
            run_id=run.id,
            agent_id=agent.id,
            tool_code=tool.code,
            tool_version=tool.version,
            side_effect_mode=tool.side_effect_mode,
            idempotency_key=f"call-{uuid4()}",
            input_json={"target": "invoice-42"},
            input_hash="b" * 64,
            output_schema_snapshot={
                "type": "object",
                "required": ["receipt_id", "status"],
                "properties": {
                    "receipt_id": {"type": "string"},
                    "status": {"type": "string", "enum": ["issued"]},
                },
                "additionalProperties": False,
            },
            replay_policy_snapshot="manual_only",
            status="unknown_outcome",
            risk_level="medium",
            requires_approval=True,
            error_code="tool_execution_timeout",
            error_message="Request timed out",
            approved_by="user:old-operator",
            approved_at=datetime.now(UTC),
            approval_expires_at=datetime.now(UTC),
            approval_scope_hash="c" * 64,
            approval_reason="Old approval",
        )
        session.add_all([grant, call])
        await session.flush()
        case = await ensure_tool_recovery_case(session, call, "tool_execution_timeout")
        await session.commit()
        return str(org.id), str(agent.id), str(case.id)


def authorize_org(org_id: str) -> None:
    app.dependency_overrides[get_approval_actor] = lambda: {
        "sub": "user:recovery-operator",
        "org_ids": [org_id],
        "agent_ids": ["*"],
        "permissions": ["tool.recovery.manage"],
    }


def add_evidence(
    client: TestClient,
    org_id: str,
    case_id: str,
    *,
    result: dict | None = None,
    observed_at: datetime | None = None,
) -> dict:
    authorize_org(org_id)
    secret = "test-only-downstream-hmac-secret-with-32-bytes-minimum"
    settings.recovery_evidence_hmac_keys = json.dumps({f"{org_id}:billing-api": secret})
    observed_at = observed_at or datetime.now(UTC)
    with create_engine(settings.database_url).connect() as connection:
        identity = connection.execute(text(
            "SELECT calls.id, calls.tool_code, calls.tool_version, calls.idempotency_key, calls.input_hash "
            "FROM agent_tool_calls AS calls JOIN tool_recovery_cases AS cases "
            "ON cases.tool_call_id = calls.id WHERE cases.id = :case_id"
        ), {"case_id": case_id}).mappings().one()
    receipt_id = "request-991"
    receipt_outcome = "succeeded" if result is not None else "not_executed"
    details = (
        {"request_id": "request-991", "http_status": 200, "found": True, "result": result}
        if result is not None
        else {"request_id": "request-991", "http_status": 404, "found": False}
    )
    payload = canonical_evidence_payload(
        organization_id=UUID(org_id), case_id=UUID(case_id), episode=1,
        tool_call_id=UUID(str(identity["id"])), tool_code=identity["tool_code"],
        tool_version=identity["tool_version"], idempotency_key=identity["idempotency_key"],
        input_hash=identity["input_hash"], receipt_id=receipt_id, outcome=receipt_outcome,
        evidence_type="downstream_lookup", source="billing-api",
        reference="request-991", observed_at=observed_at,
        summary="Provider lookup confirms request was not accepted.", details=details,
    )
    signature = "sha256=" + hmac.new(secret.encode(), payload, hashlib.sha256).hexdigest()
    response = client.post(
        f"/api/v1/organizations/{org_id}/tool-recovery/cases/{case_id}/evidence",
        json={
            "evidence_type": "downstream_lookup",
            "source": "billing-api",
            "reference": "request-991",
            "observed_at": observed_at.isoformat(),
            "summary": "Provider lookup confirms request was not accepted.",
            "details": details,
            "receipt_id": receipt_id,
            "outcome": receipt_outcome,
            "signature": signature,
        },
    )
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.asyncio
async def test_confirmed_not_executed_requeues_and_invalidates_old_approval(
    client: TestClient,
) -> None:
    org_id, _, case_id = await seed_unknown_call()
    factory = get_session_factory()
    async with factory() as session:
        initial_case = await session.scalar(
            select(ToolRecoveryCase).where(ToolRecoveryCase.id == UUID(case_id))
        )
        initial_call = await session.scalar(
            select(AgentToolCall).where(AgentToolCall.id == initial_case.tool_call_id)
        )
        original_idempotency_key = initial_call.idempotency_key
    case = add_evidence(client, org_id, case_id)
    response = client.post(
        f"/api/v1/organizations/{org_id}/tool-recovery/cases/{case_id}/resolve",
        json={
            "expected_version": case["version"],
            "outcome": "confirmed_not_executed",
            "reason": "Downstream ledger confirms no operation was created.",
        },
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "resolved"
    assert body["resolution_action"] == "requeue_confirmed_not_executed"
    assert body["chain_valid"] is True
    assert [event["event_type"] for event in body["events"]] == [
        "case_opened",
        "evidence_added",
        "decision_recorded",
    ]

    async def read_call() -> tuple[str, str | None, str | None, str, str]:
        factory = get_session_factory()
        async with factory() as session:
            call = await session.scalar(
                select(AgentToolCall).where(
                    AgentToolCall.id == UUID(body["tool_call_id"])
                )
            )
            parent = await session.scalar(
                select(AgentRun).where(AgentRun.id == call.run_id)
            )
            return (
                call.status, call.approved_by, call.approval_scope_hash,
                parent.status, call.idempotency_key,
            )

    status, approved_by, approval_hash, parent_status, replay_key = await read_call()
    assert status == "awaiting_approval"
    assert approved_by is None
    assert approval_hash is None
    assert parent_status == "awaiting_tool_approval"
    assert replay_key == original_idempotency_key
    duplicate = client.post(
        f"/api/v1/organizations/{org_id}/tool-recovery/cases/{case_id}/resolve",
        json={
            "expected_version": case["version"],
            "outcome": "confirmed_not_executed",
            "reason": "Duplicate submission must not enqueue a second recovery action.",
        },
    )
    assert duplicate.status_code == 409


@pytest.mark.asyncio
async def test_confirmed_success_requires_verified_result_and_records_output_hash(
    client: TestClient,
) -> None:
    org_id, _, case_id = await seed_unknown_call()
    verified_result = {"receipt_id": "receipt-42", "status": "issued"}
    case = add_evidence(client, org_id, case_id, result=verified_result)
    response = client.post(
        f"/api/v1/organizations/{org_id}/tool-recovery/cases/{case_id}/resolve",
        json={
            "expected_version": case["version"],
            "outcome": "confirmed_succeeded",
            "reason": "Downstream receipt confirms the invoice was issued.",
            "verified_result": verified_result,
        },
    )
    assert response.status_code == 200, response.text
    assert response.json()["resolution_action"] == "accept_verified_success"
    assert response.json()["chain_valid"] is True


@pytest.mark.asyncio
async def test_duplicate_signed_receipt_is_idempotent(client: TestClient) -> None:
    org_id, _, case_id = await seed_unknown_call()
    observed_at = datetime.now(UTC)
    first = add_evidence(client, org_id, case_id, observed_at=observed_at)
    event_count = len(first["events"])
    second = add_evidence(client, org_id, case_id, observed_at=observed_at)
    assert second["version"] == first["version"]
    assert len(second["events"]) == event_count
    assert second["chain_valid"] is True


@pytest.mark.asyncio
async def test_not_executed_receipt_cannot_confirm_success(client: TestClient) -> None:
    org_id, _, case_id = await seed_unknown_call()
    case = add_evidence(client, org_id, case_id)
    response = client.post(
        f"/api/v1/organizations/{org_id}/tool-recovery/cases/{case_id}/resolve",
        json={
            "expected_version": case["version"],
            "outcome": "confirmed_succeeded",
            "reason": "A non-execution receipt must not confirm success.",
            "verified_result": {"receipt_id": "receipt-42", "status": "issued"},
        },
    )
    assert response.status_code == 409
    assert "succeeded receipt" in response.json()["detail"]


@pytest.mark.asyncio
async def test_unsigned_or_tampered_receipt_cannot_authorize_resolution(
    client: TestClient,
) -> None:
    org_id, _, case_id = await seed_unknown_call()
    authorize_org(org_id)
    response = client.post(
        f"/api/v1/organizations/{org_id}/tool-recovery/cases/{case_id}/evidence",
        json={
            "evidence_type": "downstream_lookup",
            "source": "billing-api",
            "reference": "request-unsigned",
            "observed_at": datetime.now(UTC).isoformat(),
            "summary": "Unsigned evidence must remain an assertion.",
            "details": {"found": False},
            "signature": "sha256=" + "0" * 64,
        },
    )
    assert response.status_code == 200, response.text
    event = response.json()["events"][-1]
    assert event["payload"]["verification"]["verified"] is False
    resolved = client.post(
        f"/api/v1/organizations/{org_id}/tool-recovery/cases/{case_id}/resolve",
        json={
            "expected_version": response.json()["version"],
            "outcome": "confirmed_not_executed",
            "reason": "A forged receipt must not authorize replay.",
        },
    )
    assert resolved.status_code == 409


@pytest.mark.asyncio
async def test_confirmed_success_rejects_result_outside_snapshotted_schema(
    client: TestClient,
) -> None:
    org_id, _, case_id = await seed_unknown_call()
    invalid_result = {"receipt_id": "receipt-42", "status": "failed", "unexpected": True}
    case = add_evidence(client, org_id, case_id, result=invalid_result)
    response = client.post(
        f"/api/v1/organizations/{org_id}/tool-recovery/cases/{case_id}/resolve",
        json={
            "expected_version": case["version"],
            "outcome": "confirmed_succeeded",
            "reason": "The signed receipt has an unexpected result shape.",
            "verified_result": invalid_result,
        },
    )
    assert response.status_code == 422
    assert "output schema" in response.json()["detail"].lower()


@pytest.mark.asyncio
async def test_inconclusive_decision_keeps_case_open_for_more_evidence(
    client: TestClient,
) -> None:
    org_id, _, case_id = await seed_unknown_call()
    case = add_evidence(client, org_id, case_id)
    response = client.post(
        f"/api/v1/organizations/{org_id}/tool-recovery/cases/{case_id}/resolve",
        json={
            "expected_version": case["version"],
            "outcome": "inconclusive",
            "reason": "External system has not yet returned a definitive status.",
        },
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "open"
    assert body["resolution_action"] == "hold_for_more_evidence"
    assert body["chain_valid"] is True


@pytest.mark.asyncio
async def test_resolution_requires_evidence_and_rejects_stale_case_version(
    client: TestClient,
) -> None:
    org_id, _, case_id = await seed_unknown_call()
    authorize_org(org_id)
    missing = client.post(
        f"/api/v1/organizations/{org_id}/tool-recovery/cases/{case_id}/resolve",
        json={
            "expected_version": 1,
            "outcome": "confirmed_not_executed",
            "reason": "Attempt to retry without evidence.",
        },
    )
    assert missing.status_code == 409
    case = add_evidence(client, org_id, case_id)
    stale = client.post(
        f"/api/v1/organizations/{org_id}/tool-recovery/cases/{case_id}/resolve",
        json={
            "expected_version": case["version"] - 1,
            "outcome": "confirmed_not_executed",
            "reason": "Stale decision must fail.",
        },
    )
    assert stale.status_code == 409


@pytest.mark.asyncio
async def test_evidence_rejects_secret_fields(client: TestClient) -> None:
    org_id, _, case_id = await seed_unknown_call()
    authorize_org(org_id)
    response = client.post(
        f"/api/v1/organizations/{org_id}/tool-recovery/cases/{case_id}/evidence",
        json={
            "evidence_type": "operator_note",
            "source": "operator",
            "summary": "Contains a forbidden field.",
            "details": {"api_key": "do-not-store"},
        },
    )
    assert response.status_code == 422


@pytest.mark.asyncio
async def test_hash_chain_detects_mutated_recovery_evidence(client: TestClient) -> None:
    org_id, _, case_id = await seed_unknown_call()
    add_evidence(client, org_id, case_id)

    async def tamper() -> None:
        factory = get_session_factory()
        async with factory() as session:
            event = await session.scalar(
                select(ToolRecoveryEvent).where(
                    ToolRecoveryEvent.case_id == UUID(case_id),
                    ToolRecoveryEvent.event_type == "evidence_added",
                )
            )
            event.payload = {**event.payload, "summary": "tampered after insertion"}
            await session.commit()

    await tamper()
    response = client.get(
        f"/api/v1/organizations/{org_id}/tool-recovery/cases/{case_id}"
    )
    assert response.status_code == 200, response.text
    assert response.json()["chain_valid"] is False


@pytest.mark.asyncio
@pytest.mark.skipif(
    not settings.agent_runtime_api_key or not os.getenv("ORGOS_LIVE_PROVIDER_MODEL"),
    reason=(
        "Set AGENT_RUNTIME_API_KEY and ORGOS_LIVE_PROVIDER_MODEL "
        "for the live Provider -> Tool -> Recovery E2E."
    ),
)
async def test_live_provider_tool_recovery_end_to_end(client: TestClient) -> None:
    org_id, agent_id, _ = await seed_unknown_call()
    model = os.environ["ORGOS_LIVE_PROVIDER_MODEL"]
    provider = OpenAICompatibleProvider()
    initial_messages = [
            {
                "role": "system",
                "content": (
                    "You must call the calculator function exactly once with expression 6 * 7. "
                    "Do not answer in text."
                ),
            },
            {"role": "user", "content": "Calculate 6 multiplied by 7 using the calculator tool."},
        ]
    first_turn = await provider.generate_turn(
        {"model": model},
        initial_messages,
        [ProviderTool(
            name="calculator",
            description="Evaluate bounded numeric arithmetic.",
            parameters={
                "type": "object",
                "properties": {"expression": {"type": "string"}},
                "required": ["expression"],
                "additionalProperties": False,
            },
        )],
    )
    assert len(first_turn.tool_calls) == 1
    provider_call = first_turn.tool_calls[0]
    assert provider_call.name == "calculator"
    assert provider_call.arguments == {"expression": "6 * 7"}

    factory = get_session_factory()
    async with factory() as session:
        run = await session.scalar(
            select(AgentRun).where(AgentRun.agent_id == UUID(agent_id))
        )
        run.status = "running"
        calculator = ToolDefinition(
            code="calculator", name="Calculator",
            description="Evaluate bounded numeric arithmetic.",
            version="1.0.0", risk_level="low", requires_approval=False,
            execution_mode="in_process", side_effect_mode="pure",
            input_schema={
                "type": "object", "required": ["expression"],
                "properties": {"expression": {"type": "string"}},
                "additionalProperties": False,
            },
            output_schema={
                "type": "object", "required": ["value"],
                "properties": {"value": {"type": "number"}},
                "additionalProperties": False,
            },
            replay_policy="manual_only", timeout_seconds=2, enabled=True,
        )
        session.add(calculator)
        session.add(AgentToolGrant(
            organization_id=UUID(org_id), agent_id=UUID(agent_id),
            tool_code="calculator", enabled=True, granted_by="user:test",
            revision=1, reason="Live recovery E2E test grant",
        ))
        await session.commit()
        call = await create_tool_call(
            session, UUID(org_id), run.id, "calculator",
            provider_call.arguments, f"live-e2e-{uuid4().hex}",
        )
        call.status = "running"
        await session.commit()
        executed = await execute_tool_call(session, call.id)
        assert executed.status == "completed"
        actual_result = executed.result_json
        assert actual_result == {"value": 42}

        # Model a process crash after the computation but before the completion acknowledgement.
        executed.status = "unknown_outcome"
        executed.result_json = None
        executed.output_hash = None
        executed.error_code = "simulated_lost_completion_ack"
        executed.error_message = "The worker lost its completion acknowledgement."
        case = await ensure_tool_recovery_case(session, executed, executed.error_code)
        session.add(AgentRunEvent(
            organization_id=UUID(org_id), run_id=run.id,
            event_type="tool.call_linked",
            payload={
                "tool_call_id": str(executed.id),
                "provider_call_id": provider_call.id,
            },
        ))
        run.status = "awaiting_tool_result"
        await session.commit()
        call_id = executed.id
        case_id = case.id
        run_id = run.id

    secret = "live-e2e-downstream-secret-with-at-least-32-characters"
    settings.recovery_evidence_hmac_keys = json.dumps({f"{org_id}:calculator-receipt": secret})
    observed_at = datetime.now(UTC)
    details = {"receipt_id": "calc-receipt-42", "result": actual_result}
    signed = canonical_evidence_payload(
        organization_id=UUID(org_id), case_id=case_id, episode=1,
        tool_call_id=call_id, tool_code=executed.tool_code,
        tool_version=executed.tool_version, idempotency_key=executed.idempotency_key,
        input_hash=executed.input_hash, receipt_id="calc-receipt-42", outcome="succeeded",
        evidence_type="transaction_receipt", source="calculator-receipt",
        reference="calc-receipt-42", observed_at=observed_at,
        summary="The calculator executor returned a completed result.", details=details,
    )
    signature = "sha256=" + hmac.new(secret.encode(), signed, hashlib.sha256).hexdigest()
    authorize_org(org_id)
    evidence = client.post(
        f"/api/v1/organizations/{org_id}/tool-recovery/cases/{case_id}/evidence",
        json={
            "evidence_type": "transaction_receipt",
            "source": "calculator-receipt",
            "reference": "calc-receipt-42",
            "observed_at": observed_at.isoformat(),
            "summary": "The calculator executor returned a completed result.",
            "details": details,
            "receipt_id": "calc-receipt-42",
            "outcome": "succeeded",
            "signature": signature,
        },
    )
    assert evidence.status_code == 200, evidence.text
    resolved = client.post(
        f"/api/v1/organizations/{org_id}/tool-recovery/cases/{case_id}/resolve",
        json={
            "expected_version": evidence.json()["version"],
            "outcome": "confirmed_succeeded",
            "reason": "The signed receipt confirms the exact calculator result.",
            "verified_result": actual_result,
        },
    )
    assert resolved.status_code == 200, resolved.text

    async with factory() as session:
        resumed = await resume_parent_after_tool_call(session, call_id)
        assert resumed is True
        stored_call = await session.scalar(
            select(AgentToolCall).where(AgentToolCall.id == call_id)
        )
        assert stored_call.status == "completed"
        assert stored_call.idempotency_key.startswith("live-e2e-")
        result_event = await session.scalar(
            select(AgentRunEvent).where(
                AgentRunEvent.run_id == run_id,
                AgentRunEvent.event_type == "provider.message",
                AgentRunEvent.payload["message"]["tool_call_id"].as_string() == provider_call.id,
            )
        )
        assert result_event is not None
        tool_message = result_event.payload["message"]

    final_turn = await provider.generate_turn(
        {"model": model},
        [*initial_messages, first_turn.assistant_message, tool_message],
    )
    assert final_turn.content and final_turn.content.strip()


@pytest.mark.asyncio
async def test_recovery_case_and_initial_event_roll_back_atomically(client: TestClient) -> None:
    org_id, _, case_id = await seed_unknown_call()
    factory = get_session_factory()
    async with factory() as session:
        case = await session.scalar(
            select(ToolRecoveryCase).where(ToolRecoveryCase.id == UUID(case_id))
        )
        await session.delete(case)
        await session.commit()

    async with factory() as session:
        call = await session.scalar(
            select(AgentToolCall).where(
                AgentToolCall.organization_id == UUID(org_id),
                AgentToolCall.status == "unknown_outcome",
            )
        )
        tool_call_id = call.id
        await ensure_tool_recovery_case(session, call, "simulated_precommit_crash")
        await session.rollback()

    async with factory() as session:
        missing_case = await session.scalar(
            select(ToolRecoveryCase).where(ToolRecoveryCase.tool_call_id == tool_call_id)
        )
        assert missing_case is None
        call = await session.scalar(
            select(AgentToolCall).where(AgentToolCall.id == tool_call_id)
        )
        await ensure_tool_recovery_case(session, call, "post_crash_recovery")
        await session.commit()

    authorize_org(org_id)
    response = client.get(
        f"/api/v1/organizations/{org_id}/tool-recovery/cases?status=all"
    )
    assert response.status_code == 200, response.text
    cases = response.json()
    assert len(cases) == 1
    assert cases[0]["chain_valid"] is True
    assert [event["event_type"] for event in cases[0]["events"]] == ["case_opened"]


@pytest.mark.asyncio
async def test_concurrent_recovery_case_opening_is_serialized_and_auditable(
    client: TestClient,
) -> None:
    org_id, _, case_id = await seed_unknown_call()
    factory = get_session_factory()

    async def remove_initial_case() -> None:
        async with factory() as session:
            case = await session.scalar(
                select(ToolRecoveryCase).where(ToolRecoveryCase.id == UUID(case_id))
            )
            await session.delete(case)
            await session.commit()

    await remove_initial_case()

    async def open_case() -> None:
        async with factory() as session:
            call = await session.scalar(
                select(AgentToolCall).where(
                    AgentToolCall.organization_id == UUID(org_id),
                    AgentToolCall.status == "unknown_outcome",
                )
            )
            await ensure_tool_recovery_case(session, call, "concurrent_recovery_test")
            await session.commit()

    await asyncio.gather(open_case(), open_case())
    authorize_org(org_id)
    response = client.get(
        f"/api/v1/organizations/{org_id}/tool-recovery/cases?status=all"
    )
    assert response.status_code == 200, response.text
    cases = [item for item in response.json() if item["tool_call_id"]]
    assert len(cases) == 1
    assert cases[0]["chain_valid"] is True
    assert [event["event_type"] for event in cases[0]["events"]] == ["case_opened"]


@pytest.mark.asyncio
async def test_reopened_case_requires_evidence_from_the_new_episode(
    client: TestClient,
) -> None:
    org_id, _, case_id = await seed_unknown_call()
    case = add_evidence(client, org_id, case_id)
    resolved = client.post(
        f"/api/v1/organizations/{org_id}/tool-recovery/cases/{case_id}/resolve",
        json={
            "expected_version": case["version"],
            "outcome": "confirmed_not_executed",
            "reason": "The first attempt was not accepted.",
        },
    )
    assert resolved.status_code == 200, resolved.text

    async def reopen_case() -> None:
        factory = get_session_factory()
        async with factory() as session:
            call = await session.scalar(
                select(AgentToolCall).where(
                    AgentToolCall.id == UUID(resolved.json()["tool_call_id"])
                )
            )
            call.status = "unknown_outcome"
            call.error_code = "second_attempt_timeout"
            await ensure_tool_recovery_case(session, call, "second_attempt_timeout")
            await ensure_tool_recovery_case(session, call, "duplicate_worker_recovery")
            await session.commit()

    await reopen_case()
    reopened = client.get(
        f"/api/v1/organizations/{org_id}/tool-recovery/cases/{case_id}"
    )
    assert reopened.status_code == 200, reopened.text
    body = reopened.json()
    assert body["status"] == "open"
    assert body["episode"] == 2
    assert [event["event_type"] for event in body["events"]][-1] == "case_reopened"

    stale_evidence = client.post(
        f"/api/v1/organizations/{org_id}/tool-recovery/cases/{case_id}/resolve",
        json={
            "expected_version": body["version"],
            "outcome": "confirmed_not_executed",
            "reason": "Old evidence must not authorize this retry.",
        },
    )
    assert stale_evidence.status_code == 409
