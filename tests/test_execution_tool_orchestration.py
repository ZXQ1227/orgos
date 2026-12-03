import json
from collections.abc import Iterator
from uuid import UUID

import httpx
import pytest
from fastapi.testclient import TestClient
from orgos_api.approval_auth import get_approval_actor
from orgos_api.config import settings
from orgos_api.database import get_session_factory
from orgos_api.execution_provider import OpenAICompatibleProvider
from orgos_api.execution_service import claim_next_run, execute_run
from orgos_api.main import app
from orgos_api.models import (
    AgentRun,
    AgentRunDeliverable,
    AgentToolCall,
    AuditEvent,
    Base,
    Task,
    ToolDefinition,
)
from orgos_api.tool_runtime import (
    claim_tool_call,
    execute_tool_call,
    resume_parent_after_tool_call,
)
from orgos_api.worker_identity import verify_worker_delegation
from sqlalchemy import create_engine, select
from sqlalchemy.engine import Engine


@pytest.fixture(autouse=True)
def clean_database(
    test_database_url: str, monkeypatch: pytest.MonkeyPatch
) -> Iterator[None]:
    monkeypatch.setattr(
        settings, "api_access_token_secret", "orgos-test-worker-delegation-secret-at-least-32-bytes"
    )
    engine: Engine = create_engine(test_database_url)
    with engine.begin() as connection:
        Base.metadata.drop_all(connection)
        Base.metadata.create_all(connection)
    # The next test performs its own drop/create reset. Do not drop the
    # schema during teardown: later PostgreSQL integration tests share this
    # migrated database and rely on the tables remaining available.
    yield
    engine.dispose()


@pytest.fixture
def client() -> Iterator[TestClient]:
    with TestClient(app) as test_client:
        yield test_client


@pytest.mark.asyncio
async def test_agent_run_completes_provider_tool_provider_round_trip(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    organization = client.post(
        "/api/v1/organizations",
        json={"name": "Tool Loop Co", "slug": "tool-loop-co"},
    )
    assert organization.status_code == 201, organization.text
    organization_id = organization.json()["id"]

    role = client.post(
        f"/api/v1/organizations/{organization_id}/roles",
        json={
            "name": "Analyst",
            "code": "analyst",
            "responsibility": "Analyze and calculate",
            "risk_ceiling": "low",
        },
    )
    assert role.status_code == 201, role.text

    agent = client.post(
        f"/api/v1/organizations/{organization_id}/agents",
        json={
            "role_id": role.json()["id"],
            "display_name": "Calculator Agent",
            "provider": "openai-compatible",
            "model": "fixture-model",
            "max_concurrency": 1,
        },
    )
    assert agent.status_code == 201, agent.text
    agent_id = agent.json()["id"]
    monkeypatch.setitem(
        app.dependency_overrides,
        get_approval_actor,
        lambda: {
            "sub": "user:integration-test",
            "org_ids": [organization_id],
            "agent_ids": [agent_id],
            "permissions": ["tool.grant"],
        },
    )

    capability = client.post(
        f"/api/v1/organizations/{organization_id}/agents/{agent_id}/capabilities",
        json={
            "code": "calculation.basic",
            "proficiency": 4,
            "evidence": "Verified arithmetic execution fixture",
        },
    )
    assert capability.status_code == 201, capability.text
    verified = client.post(
        f"/api/v1/organizations/{organization_id}/agents/{agent_id}/capabilities/"
        f"{capability.json()['id']}/verification",
        json={"verified": True, "reason": "Reviewed deterministic calculator fixture"},
    )
    assert verified.status_code == 200, verified.text

    task = client.post(
        f"/api/v1/organizations/{organization_id}/tasks",
        json={
            "title": "Calculate 6 times 7",
            "description": "Use the calculator tool and report the result.",
            "owner_role_id": role.json()["id"],
            "risk_level": "low",
            "acceptance_criteria": ["The result is correct"],
            "required_capabilities": [
                {"code": "calculation.basic", "min_proficiency": 3}
            ],
        },
    )
    assert task.status_code == 201, task.text
    task_id = task.json()["id"]

    recommendation = client.post(
        f"/api/v1/organizations/{organization_id}/dispatch/recommendations",
        json={"task_id": task_id},
    )
    assert recommendation.status_code == 201, recommendation.text
    assignment = client.post(
        f"/api/v1/organizations/{organization_id}/dispatch/recommendations/"
        f"{recommendation.json()['id']}/confirm",
        json={"agent_id": agent_id},
    )
    assert assignment.status_code == 200, assignment.text

    factory = get_session_factory()
    async with factory() as session:
        session.add(ToolDefinition(
            code="calculator",
            name="Calculator",
            description="Evaluate bounded numeric arithmetic.",
            version="1.0.0",
            risk_level="low",
            requires_approval=False,
            execution_mode="in_process",
            input_schema={
                "type": "object",
                "required": ["expression"],
                "properties": {"expression": {"type": "string", "maxLength": 500}},
                "additionalProperties": False,
            },
            output_schema={
                "type": "object",
                "required": ["value"],
                "properties": {"value": {"type": "number"}},
                "additionalProperties": False,
            },
            timeout_seconds=2,
            enabled=True,
        ))
        await session.commit()

    grant = client.post(
        f"/api/v1/organizations/{organization_id}/agents/{agent_id}/tool-grants",
        json={
            "tool_code": "calculator",
            "enabled": True,
            "reason": "Allow bounded arithmetic for assigned analysis tasks",
        },
    )
    assert grant.status_code == 201, grant.text

    run_response = client.post(
        f"/api/v1/organizations/{organization_id}/tasks/{task_id}/execution-runs",
        json={"idempotency_key": "calculator-round-trip-0001"},
    )
    assert run_response.status_code == 201, run_response.text
    run_id = UUID(run_response.json()["id"])
    async with get_session_factory()() as session:
        persisted_run = await session.get(AgentRun, run_id)
        assert persisted_run is not None
        delegated_actor = verify_worker_delegation(persisted_run)
        assert delegated_actor["sub"] == "user:test-suite"
        assert delegated_actor["org_ids"] == [organization_id]
        assert delegated_actor["agent_ids"] == [agent_id]

    provider_requests: list[dict] = []

    def provider_handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST"
        assert request.url.path.endswith("/chat/completions")
        assert request.headers["authorization"] == "Bearer integration-test-key"
        payload = json.loads(request.content)
        provider_requests.append(payload)
        if len(provider_requests) == 1:
            assert any(item["function"]["name"] == "calculator" for item in payload["tools"])
            response = {
                "choices": [{
                    "message": {
                        "role": "assistant",
                        "content": None,
                        "tool_calls": [{
                            "id": "call_calculator_001",
                            "type": "function",
                            "function": {
                                "name": "calculator",
                                "arguments": '{"expression":"6 * 7"}',
                            },
                        }],
                    },
                    "finish_reason": "tool_calls",
                }],
                "usage": {"prompt_tokens": 20, "completion_tokens": 8},
            }
        else:
            assert len(provider_requests) == 2

            assert payload["messages"][-1]["role"] == "tool"
            assert payload["messages"][-1]["tool_call_id"] == "call_calculator_001"
            assert payload["messages"][-1]["content"] == '{"value":42}'
            response = {
                "choices": [{
                    "message": {
                        "role": "assistant",
                        "content": "The calculation result is 42.",
                    },
                    "finish_reason": "stop",
                }],
                "usage": {"prompt_tokens": 30, "completion_tokens": 10},
            }
        return httpx.Response(200, json=response)

    monkeypatch.setattr(settings, "agent_runtime_api_key", "integration-test-key")
    monkeypatch.setattr(settings, "agent_runtime_api_base_url", "https://provider.test/v1")
    provider = OpenAICompatibleProvider(transport=httpx.MockTransport(provider_handler))
    monkeypatch.setattr("orgos_api.execution_service.provider_for", lambda _: provider)

    async with factory() as session:
        claimed = await claim_next_run(session, "orchestration-test-worker")
        assert claimed is not None
        first = await execute_run(
            session, run_id, "orchestration-test-worker"
        )
        assert first.status == "awaiting_tool_result"
        assert first.attempt_count == 1

    async with factory() as session:
        tool_call = await claim_tool_call(session, "orchestration-test-tool-worker")
        assert tool_call is not None
        assert tool_call.tool_code == "calculator"
        completed = await execute_tool_call(
            session, tool_call.id, "orchestration-test-tool-worker", tool_call.lease_generation
        )
        assert completed.status == "completed"
        assert completed.result_json == {"value": 42}
        assert await resume_parent_after_tool_call(session, completed.id) is True

    async with factory() as session:
        resumed = await session.get(AgentRun, run_id)
        assert resumed is not None
        assert resumed.status == "queued"
        assert resumed.attempt_count == 1
        claimed_again = await claim_next_run(
            session, "orchestration-test-worker"
        )
        assert claimed_again is not None
        assert claimed_again.attempt_count == 1
        final = await execute_run(
            session, run_id, "orchestration-test-worker"
        )
        assert final.status == "completed"
        assert final.attempt_count == 1

    async with factory() as session:
        deliverable = await session.scalar(
            select(AgentRunDeliverable).where(AgentRunDeliverable.run_id == run_id)
        )
        assert deliverable is not None
        assert deliverable.content == "The calculation result is 42."
        calls = (
            await session.scalars(
                select(AgentToolCall).where(AgentToolCall.run_id == run_id)
            )
        ).all()
        assert len(calls) == 1
        tool_call = calls[0]
        assert tool_call.input_hash
        assert tool_call.output_hash
        completion_audit = await session.scalar(
            select(AuditEvent).where(
                AuditEvent.aggregate_id == run_id,
                AuditEvent.action == "tool_call.completed",
            )
        )
        assert completion_audit is not None
        assert completion_audit.actor_type == "human"
        assert completion_audit.actor_id == "user:test-suite"

    timeline = client.get(
        f"/api/v1/organizations/{organization_id}/tasks/{task_id}/execution-runs/{run_id}/events"
    )
    assert timeline.status_code == 200, timeline.text
    event_types = [item["event_type"] for item in timeline.json()]
    assert event_types.count("provider.turn") == 2
    assert "tool.call_created" in event_types

    tool_calls_response = client.get(
        f"/api/v1/organizations/{organization_id}/execution-runs/{run_id}/tool-calls"
    )
    assert tool_calls_response.status_code == 200, tool_calls_response.text
    tool_call_payload = tool_calls_response.json()[0]
    assert tool_call_payload["input_json"] == {"expression": "6 * 7"}
    assert tool_call_payload["input_hash"]
    assert tool_call_payload["output_hash"]

    audit_response = client.get(
        f"/api/v1/organizations/{organization_id}/execution-runs/{run_id}/tool-calls/"
        f"{tool_call_payload['id']}/audit-events"
    )
    assert audit_response.status_code == 200, audit_response.text
    audit_actions = [item["action"] for item in audit_response.json()]
    assert "tool_call.created" in audit_actions
    assert "tool_call.completed" in audit_actions
    assert len(provider_requests) == 2


    # A subsequent queued run is revoked before a worker can claim it.
    async with factory() as session:
        task_record = await session.get(Task, UUID(task_id))
        assert task_record is not None
        task_record.status = "ready"
        await session.commit()

    queued_run = client.post(
        f"/api/v1/organizations/{organization_id}/tasks/{task_id}/execution-runs",
        json={"idempotency_key": "calculator-revocation-0001"},
    )
    assert queued_run.status_code == 201, queued_run.text
    revoked_run_id = UUID(queued_run.json()["id"])
    revoked_response = client.post(
        f"/api/v1/organizations/{organization_id}/tasks/{task_id}/execution-runs/"
        f"{revoked_run_id}/delegation/revoke",
        json={"reason": "Operator revoked this queued execution."},
    )
    assert revoked_response.status_code == 200, revoked_response.text
    assert revoked_response.json()["status"] == "cancelled"
    retry_response = client.post(
        f"/api/v1/organizations/{organization_id}/execution-runs/{revoked_run_id}/retry",
        json={"reason": "Attempt to retry a revoked run."},
    )
    assert retry_response.status_code == 409, retry_response.text

    async with factory() as session:
        revoked_run = await session.get(AgentRun, revoked_run_id)
        assert revoked_run is not None
        assert revoked_run.delegation_revoked_at is not None
        assert revoked_run.delegation_revoked_by == "user:test-suite"
        assert revoked_run.cancel_requested_at is not None
        assert await claim_next_run(session, "revocation-test-worker") is None

