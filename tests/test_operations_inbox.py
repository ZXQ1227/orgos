import asyncio
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from conftest import reset_test_schema
from fastapi.testclient import TestClient
from orgos_api.database import get_session_factory
from orgos_api.main import app
from orgos_api.models import (
    AgentInstance,
    AgentRun,
    AgentToolCall,
    AssignmentProposal,
    Goal,
    Organization,
    PlanProposal,
    Role,
    Task,
    ToolDefinition,
    ToolRecoveryCase,
)
from sqlalchemy import create_engine
from sqlalchemy.engine import Engine


@pytest.fixture(autouse=True)
def clean_database(test_database_url: str) -> Iterator[None]:
    engine: Engine = create_engine(test_database_url)
    reset_test_schema(engine)
    yield
    engine.dispose()


@pytest.fixture
def client() -> Iterator[TestClient]:
    with TestClient(app) as test_client:
        yield test_client


def create_org(client: TestClient, slug: str) -> dict:
    response = client.post(
        "/api/v1/organizations",
        json={"name": "Operations Test", "slug": slug, "description": "Inbox tests"},
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_operations_inbox_aggregates_actionable_items_and_is_org_scoped(
    client: TestClient,
) -> None:
    organization = create_org(client, "operations-inbox")
    org_id = UUID(organization["id"])

    async def seed() -> None:
        factory = get_session_factory()
        async with factory() as session:
            org = await session.get(Organization, org_id)
            assert org is not None
            role = Role(
                organization_id=org.id,
                name="Operations Agent",
                code=f"operations_{uuid4().hex[:8]}",
                responsibility="Handle operations",
            )
            goal = Goal(
                organization_id=org.id,
                title="Operations goal",
                description="Exercise attention inbox",
                success_metrics=[],
            )
            session.add_all([role, goal])
            await session.flush()
            agent = AgentInstance(
                organization_id=org.id,
                role_id=role.id,
                display_name="Operations Agent",
            )
            session.add(agent)
            await session.flush()
            blocked = Task(
                organization_id=org.id,
                title="Blocked task",
                status="blocked",
                owner_agent_id=agent.id,
                acceptance_criteria=[],
                risk_level="low",
                required_capabilities=[],
            )
            backlog = Task(
                organization_id=org.id,
                title="Dispatch proposal task",
                status="backlog",
                acceptance_criteria=[],
                risk_level="low",
                required_capabilities=[],
            )
            unassigned = Task(
                organization_id=org.id,
                title="Unassigned task",
                status="backlog",
                acceptance_criteria=[],
                risk_level="low",
                required_capabilities=[],
            )
            review = Task(
                organization_id=org.id,
                title="Review task",
                status="review",
                owner_agent_id=agent.id,
                acceptance_criteria=["Accept deliverable"],
                risk_level="low",
                required_capabilities=[],
            )
            session.add_all([blocked, backlog, unassigned, review])
            await session.flush()
            # More than one source page of backlog must not crowd out higher
            # priority blocked/review tasks from the inbox.
            session.add_all([
                Task(
                    organization_id=org.id,
                    title=f"Backlog load {index:03d}",
                    status="backlog",
                    acceptance_criteria=[],
                    risk_level="low",
                    required_capabilities=[],
                    updated_at=datetime.now(UTC) + timedelta(seconds=index),
                )
                for index in range(251)
            ])
            await session.flush()
            session.add_all([
                PlanProposal(
                    organization_id=org.id,
                    goal_id=goal.id,
                    status="pending_approval",
                    provider="test",
                    model="fixture",
                    title="Plan approval item",
                    goal_interpretation="Test",
                    summary="Awaiting review",
                    assumptions=[],
                    risks=[],
                    tasks=[],
                    content_hash="a" * 64,
                    applied_task_ids=[],
                ),
                AssignmentProposal(
                    organization_id=org.id,
                    task_id=backlog.id,
                    status="pending",
                    strategy_version="test-v1",
                    candidate_snapshot=[],
                ),
            ])
            approved_run = AgentRun(
                organization_id=org.id,
                task_id=blocked.id,
                agent_id=agent.id,
                status="awaiting_approval",
                risk_level="high",
                action_hash="b" * 64,
                idempotency_key=f"approval-{uuid4()}",
                attempt_count=0,
            )
            failed_run = AgentRun(
                organization_id=org.id,
                task_id=blocked.id,
                agent_id=agent.id,
                status="failed",
                risk_level="low",
                action_hash="c" * 64,
                idempotency_key=f"failed-{uuid4()}",
                attempt_count=2,
                error_code="provider_timeout",
                cost_status="priced",
            )
            unpriced_run = AgentRun(
                organization_id=org.id,
                task_id=blocked.id,
                agent_id=agent.id,
                status="completed",
                risk_level="low",
                action_hash="d" * 64,
                idempotency_key=f"unpriced-{uuid4()}",
                attempt_count=1,
                cost_status="unpriced",
            )
            session.add_all([approved_run, failed_run, unpriced_run])
            tool = ToolDefinition(
                code=f"operations_tool_{uuid4().hex[:8]}",
                name="Operations Tool",
                description="Inbox fixture tool",
                version="1.0.0",
                risk_level="critical",
                requires_approval=True,
                execution_mode="local",
                side_effect_mode="non_idempotent",
                input_schema={"type": "object"},
                output_schema={"type": "object"},
                replay_policy="manual_only",
                timeout_seconds=5,
                enabled=True,
            )
            session.add(tool)
            await session.flush()
            approval_call = AgentToolCall(
                organization_id=org.id,
                run_id=approved_run.id,
                agent_id=agent.id,
                tool_code=tool.code,
                tool_version=tool.version,
                side_effect_mode="non_idempotent",
                idempotency_key=f"tool-approval-{uuid4()}",
                input_json={"private": "never return"},
                input_hash="e" * 64,
                output_schema_snapshot={"type": "object"},
                replay_policy_snapshot="manual_only",
                status="awaiting_approval",
                risk_level="critical",
                requires_approval=True,
            )
            recovery_call = AgentToolCall(
                organization_id=org.id,
                run_id=failed_run.id,
                agent_id=agent.id,
                tool_code=tool.code,
                tool_version=tool.version,
                side_effect_mode="non_idempotent",
                idempotency_key=f"recovery-{uuid4()}",
                input_json={"private": "never return"},
                input_hash="f" * 64,
                output_schema_snapshot={"type": "object"},
                replay_policy_snapshot="manual_only",
                status="unknown_outcome",
                risk_level="critical",
                requires_approval=False,
            )
            session.add_all([approval_call, recovery_call])
            await session.flush()
            session.add(ToolRecoveryCase(
                organization_id=org.id,
                tool_call_id=recovery_call.id,
                status="open",
                episode=1,
                opened_reason="worker_crash",
            ))
            await session.commit()

    asyncio.run(seed())

    response = client.get(f"/api/v1/organizations/{org_id}/operations/inbox")
    assert response.status_code == 200, response.text
    payload = response.json()
    kinds = {item["kind"] for item in payload["items"]}
    assert {
        "plan_approval",
        "dispatch_approval",
        "unassigned_task",
        "blocked_task",
        "review_task",
        "execution_approval",
        "failed_run",
        "tool_approval",
        "recovery_required",
    }.issubset(kinds)
    # Low-priority cost items can be pushed past the first page by a large
    # backlog; verify them through the dedicated cost filter instead.
    cost_response = client.get(
        f"/api/v1/organizations/{org_id}/operations/inbox?category=cost"
    )
    assert cost_response.status_code == 200, cost_response.text
    assert "unpriced_usage" in {item["kind"] for item in cost_response.json()["items"]}
    assert payload["summary"]["critical"] >= 2
    assert payload["summary"]["total"] >= len(kinds)
    assert "never return" not in response.text
    assert "blocked_task" in kinds
    assert "review_task" in kinds
    assert "tasks_backlog" in payload["summary"]["truncated_sources"]

    first = client.get(
        f"/api/v1/organizations/{org_id}/operations/inbox?limit=2&offset=0"
    )
    assert first.status_code == 200, first.text
    assert len(first.json()["items"]) == 2
    assert first.json()["has_more"] is True

    filtered = client.get(
        f"/api/v1/organizations/{org_id}/operations/inbox?category=recovery"
    )
    assert filtered.status_code == 200, filtered.text
    recovery_items = filtered.json()["items"]
    assert recovery_items and all(item["category"] == "recovery" for item in recovery_items)
    assert all(
        item["href"].startswith(f"/execution?orgId={org_id}&tab=recovery&recoveryCaseId=")
        for item in recovery_items
    )

    dispatch_filtered = client.get(
        f"/api/v1/organizations/{org_id}/operations/inbox?category=dispatch"
    )
    assert dispatch_filtered.status_code == 200, dispatch_filtered.text
    dispatch_items = dispatch_filtered.json()["items"]
    assert dispatch_items and all(
        item["href"].startswith(f"/tasks?orgId={org_id}&selected=")
        for item in dispatch_items
    )

    other = create_org(client, "operations-inbox-other")
    isolated = client.get(f"/api/v1/organizations/{other['id']}/operations/inbox")
    assert isolated.status_code == 200, isolated.text
    assert isolated.json()["items"] == []
