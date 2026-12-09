import asyncio
from collections.abc import Iterator
from uuid import UUID, uuid4

import pytest
from conftest import reset_test_schema
from fastapi.testclient import TestClient
from orgos_api.database import get_session_factory
from orgos_api.main import app
from orgos_api.models import (
    AgentInstance,
    AgentRun,
    AgentRunDeliverable,
    AgentRunEvent,
    AgentToolCall,
    Organization,
    Role,
    Task,
    ToolDefinition,
    ToolRecoveryCase,
    ToolRecoveryEvent,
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


def create_org(client: TestClient, slug: str = "acme") -> dict:
    response = client.post(
        "/api/v1/organizations",
        json={"name": "Acme", "slug": slug, "description": "Test organization"},
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_create_org_department_role_agent_and_goal(client: TestClient) -> None:
    organization = create_org(client)
    org_id = organization["id"]

    department = client.post(
        f"/api/v1/organizations/{org_id}/departments",
        json={"name": "Product", "slug": "product"},
    )
    assert department.status_code == 201, department.text

    role = client.post(
        f"/api/v1/organizations/{org_id}/roles",
        json={
            "name": "Product Owner",
            "code": "product_owner",
            "department_id": department.json()["id"],
            "responsibility": "Own product outcomes",
            "authority_scope": ["task:create", "task:assign"],
            "risk_ceiling": "medium",
        },
    )
    assert role.status_code == 201, role.text

    agent = client.post(
        f"/api/v1/organizations/{org_id}/agents",
        json={
            "role_id": role.json()["id"],
            "display_name": "Product Agent",
            "provider": "test",
            "model": "fixture",
        },
    )
    assert agent.status_code == 201, agent.text

    goal = client.post(
        f"/api/v1/organizations/{org_id}/goals",
        json={
            "title": "Launch MVP",
            "description": "Ship the first useful product slice",
            "success_metrics": [{"name": "activation", "target": 10}],
        },
    )
    assert goal.status_code == 201, goal.text
    assert goal.json()["status"] == "draft"


def test_task_requires_owner_to_start_and_records_audit(client: TestClient) -> None:
    organization = create_org(client)
    org_id = organization["id"]
    # High-risk tasks without an eligible high-risk agent stay in needs_attention with no owner.
    task = client.post(
        f"/api/v1/organizations/{org_id}/tasks",
        json={
            "title": "High-risk production release",
            "risk_level": "high",
            "acceptance_criteria": ["Brief reviewed", "Risks listed"],
        },
    )
    assert task.status_code == 201, task.text
    assert task.json()["status"] == "needs_attention"
    assert task.json()["owner_agent_id"] is None
    task_id = task.json()["id"]

    blocked_start = client.post(
        f"/api/v1/organizations/{org_id}/tasks/{task_id}/transitions",
        json={"target_status": "running"},
    )
    assert blocked_start.status_code == 422
    assert "accountable owner" in blocked_start.text

    role = client.post(
        f"/api/v1/organizations/{org_id}/roles",
        json={
            "name": "Analyst",
            "code": "analyst",
            "responsibility": "Research",
        },
    )
    assigned = client.post(
        f"/api/v1/organizations/{org_id}/tasks",
        json={
            "title": "Research market",
            "owner_role_id": role.json()["id"],
            "acceptance_criteria": ["Evidence-backed report"],
        },
    )
    assert assigned.status_code == 201, assigned.text
    assert assigned.json()["status"] == "running"
    assert assigned.json()["owner_agent_id"] is not None

    audit = client.get(f"/api/v1/organizations/{org_id}/audit-events")
    assert audit.status_code == 200
    assert any(event["action"] == "task.auto_provisioned" for event in audit.json())


def test_cross_organization_role_assignment_is_rejected(client: TestClient) -> None:
    org_a = create_org(client, "org-a")
    org_b = create_org(client, "org-b")
    role = client.post(
        f"/api/v1/organizations/{org_a['id']}/roles",
        json={"name": "Engineer", "code": "engineer", "responsibility": "Build"},
    )
    task = client.post(
        f"/api/v1/organizations/{org_b['id']}/tasks",
        json={
            "title": "Cross-tenant attempt",
            "owner_role_id": role.json()["id"],
            "acceptance_criteria": ["Must fail"],
        },
    )
    assert task.status_code == 422


def test_task_dependency_cycle_is_rejected(client: TestClient) -> None:
    organization = create_org(client)
    org_id = organization["id"]

    def add_task(title: str) -> str:
        response = client.post(
            f"/api/v1/organizations/{org_id}/tasks",
            json={"title": title, "acceptance_criteria": ["Done"]},
        )
        assert response.status_code == 201, response.text
        return response.json()["id"]

    first, second = add_task("First"), add_task("Second")
    edge = client.post(
        f"/api/v1/organizations/{org_id}/tasks/{first}/dependencies/{second}"
    )
    assert edge.status_code == 201, edge.text

    cycle = client.post(
        f"/api/v1/organizations/{org_id}/tasks/{second}/dependencies/{first}"
    )
    assert cycle.status_code == 422
    assert "cycle" in cycle.text


def test_task_transition_rejects_stale_expected_status(client: TestClient) -> None:
    organization = create_org(client)
    org_id = organization["id"]
    task = client.post(f"/api/v1/organizations/{org_id}/tasks", json={
        "title": "Versioned task", "acceptance_criteria": ["Review evidence"]})
    assert task.status_code == 201, task.text
    task_id = task.json()["id"]
    moved = client.post(f"/api/v1/organizations/{org_id}/tasks/{task_id}/transitions", json={
        "target_status": "needs_attention", "expected_status": "running"})
    assert moved.status_code == 200, moved.text
    stale = client.post(f"/api/v1/organizations/{org_id}/tasks/{task_id}/transitions", json={
        "target_status": "cancelled", "expected_status": "running"})
    assert stale.status_code == 409
    assert "Task status changed" in stale.text


def test_task_timeline_exposes_audit_and_dispatch_evidence_without_payload_leak(client: TestClient) -> None:
    organization = create_org(client)
    org_id = organization["id"]
    task = client.post(f"/api/v1/organizations/{org_id}/tasks", json={
        "title": "Timeline task", "acceptance_criteria": ["Evidence is linked"]})
    assert task.status_code == 201, task.text
    task_id = task.json()["id"]
    proposal = client.post(f"/api/v1/organizations/{org_id}/dispatch/recommendations",
        json={"task_id": task_id})
    assert proposal.status_code == 201, proposal.text
    timeline = client.get(f"/api/v1/organizations/{org_id}/tasks/{task_id}/timeline")
    assert timeline.status_code == 200, timeline.text
    page = timeline.json()
    kinds = {item["type"] for item in page["items"]}
    assert {"audit", "dispatch"}.issubset(kinds)
    assert all("payload" not in item for item in page["items"])
    assert page["limit"] == 50 and page["offset"] == 0
    other = create_org(client, "timeline-other")
    cross_org = client.get(f"/api/v1/organizations/{other['id']}/tasks/{task_id}/timeline")
    assert cross_org.status_code == 404



def test_task_transition_rejects_illegal_and_terminal_changes(client: TestClient) -> None:
    organization = create_org(client)
    org_id = organization["id"]
    task = client.post(
        f"/api/v1/organizations/{org_id}/tasks",
        json={"title": "Illegal transition", "acceptance_criteria": ["Reviewed"]},
    )
    task_id = task.json()["id"]
    invalid = client.post(
        f"/api/v1/organizations/{org_id}/tasks/{task_id}/transitions",
        json={"target_status": "done"},
    )
    assert invalid.status_code == 422

    cancelled = client.post(
        f"/api/v1/organizations/{org_id}/tasks/{task_id}/transitions",
        json={"target_status": "cancelled", "expected_status": "running"},
    )
    assert cancelled.status_code == 200
    terminal = client.post(
        f"/api/v1/organizations/{org_id}/tasks/{task_id}/transitions",
        json={"target_status": "running", "expected_status": "cancelled"},
    )
    assert terminal.status_code == 422


def test_task_timeline_integrates_run_tool_recovery_and_deliverable_evidence(
    client: TestClient,
) -> None:
    organization = create_org(client)
    org_id = organization["id"]
    task_response = client.post(
        f"/api/v1/organizations/{org_id}/tasks",
        json={"title": "Evidence integration", "acceptance_criteria": ["Evidence linked"]},
    )
    assert task_response.status_code == 201, task_response.text
    task_id = task_response.json()["id"]

    async def seed_evidence() -> None:
        factory = get_session_factory()
        async with factory() as session:
            org = await session.get(Organization, UUID(org_id))
            task = await session.get(Task, UUID(task_id))
            assert org is not None and task is not None
            role = Role(
                organization_id=org.id,
                name="Evidence Operator",
                code=f"evidence_{uuid4().hex[:8]}",
                responsibility="Validate evidence",
            )
            session.add(role)
            await session.flush()
            agent = AgentInstance(
                organization_id=org.id,
                role_id=role.id,
                display_name="Evidence Agent",
            )
            tool = ToolDefinition(
                code=f"evidence_tool_{uuid4().hex[:8]}",
                name="Evidence Tool",
                description="Integration test tool",
                version="1.0.0",
                risk_level="low",
                requires_approval=False,
                execution_mode="local",
                side_effect_mode="idempotent",
                input_schema={"type": "object"},
                output_schema={"type": "object"},
                replay_policy="safe",
                timeout_seconds=5,
                enabled=True,
            )
            session.add_all([agent, tool])
            await session.flush()
            run = AgentRun(
                organization_id=org.id,
                task_id=task.id,
                agent_id=agent.id,
                status="failed",
                risk_level="low",
                action_hash="a" * 64,
                idempotency_key=f"timeline-run-{uuid4()}",
                attempt_count=2,
                error_code="provider_timeout",
            )
            session.add(run)
            await session.flush()
            call = AgentToolCall(
                organization_id=org.id,
                run_id=run.id,
                agent_id=agent.id,
                tool_code=tool.code,
                tool_version=tool.version,
                side_effect_mode="idempotent",
                idempotency_key=f"timeline-call-{uuid4()}",
                input_json={"secret": "must-not-appear"},
                input_hash="b" * 64,
                output_schema_snapshot={"type": "object"},
                replay_policy_snapshot="safe",
                status="failed",
                risk_level="low",
                requires_approval=False,
                result_json={"secret_result": "must-not-appear"},
                output_hash="c" * 64,
                error_code="tool_timeout",
            )
            session.add(call)
            await session.flush()
            recovery = ToolRecoveryCase(
                organization_id=org.id,
                tool_call_id=call.id,
                status="resolved",
                episode=2,
                opened_reason="tool_timeout",
                resolved_by="user:test-operator",
            )
            deliverable = AgentRunDeliverable(
                organization_id=org.id,
                run_id=run.id,
                kind="report",
                title="Evidence report",
                content="Private deliverable body",
                content_hash="d" * 64,
                metadata_json={"private": "must-not-appear"},
            )
            session.add_all([
                recovery,
                deliverable,
                AgentRunEvent(
                    organization_id=org.id,
                    run_id=run.id,
                    event_type="run.failed",
                    payload={"private": "must-not-appear", "output_hash": "e" * 64},
                ),
            ])
            await session.flush()
            session.add(
                ToolRecoveryEvent(
                    organization_id=org.id,
                    case_id=recovery.id,
                    event_type="recovery.resolved",
                    actor_id="user:test-operator",
                    payload={"private": "must-not-appear"},
                    event_hash="f" * 64,
                )
            )
            await session.commit()

    asyncio.run(seed_evidence())
    first = client.get(
        f"/api/v1/organizations/{org_id}/tasks/{task_id}/timeline?limit=2&offset=0"
    )
    assert first.status_code == 200, first.text
    first_page = first.json()
    assert len(first_page["items"]) == 2
    assert first_page["has_more"] is True

    collected = list(first_page["items"])
    offset = len(collected)
    while first_page["has_more"]:
        response = client.get(
            f"/api/v1/organizations/{org_id}/tasks/{task_id}/timeline?limit=2&offset={offset}"
        )
        assert response.status_code == 200, response.text
        first_page = response.json()
        collected.extend(first_page["items"])
        offset += len(first_page["items"])

    kinds = {item["type"] for item in collected}
    assert {
        "run", "run_event", "tool_call", "recovery", "recovery_event", "deliverable"
    }.issubset(kinds)
    assert len({(item["type"], item["id"]) for item in collected}) == len(collected)
    sort_keys = [
        (item["occurred_at"], item["type"], item["id"])
        for item in collected
    ]
    assert sort_keys == sorted(sort_keys, reverse=True)
    serialized = str(collected)
    assert "must-not-appear" not in serialized
    assert "Private deliverable body" not in serialized
    assert "Evidence report" in serialized
