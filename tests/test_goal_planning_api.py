from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.engine import Engine

from orgos_api.config import settings
from orgos_api.main import app
from orgos_api.models import Base
from orgos_api.planner import PlannerNotConfiguredError
from orgos_api.planning_schemas import PlanDraft


@pytest.fixture(autouse=True)
def clean_database() -> Iterator[None]:
    if not settings.database_url:
        pytest.skip("DATABASE_URL is required for organization integration tests")
    engine: Engine = create_engine(settings.database_url)
    with engine.begin() as connection:
        Base.metadata.drop_all(connection)
        Base.metadata.create_all(connection)
    yield
    with engine.begin() as connection:
        Base.metadata.drop_all(connection)
    engine.dispose()


@pytest.fixture
def client() -> Iterator[TestClient]:
    with TestClient(app) as test_client:
        yield test_client


def seed_goal(client: TestClient) -> tuple[str, str]:
    org = client.post("/api/v1/organizations", json={"name": "Acme", "slug": "acme"}).json()
    role_response = client.post(
        f"/api/v1/organizations/{org['id']}/roles",
        json={"name": "Product Lead", "code": "product_lead", "responsibility": "Own product outcomes"},
    )
    assert role_response.status_code == 201
    goal = client.post(
        f"/api/v1/organizations/{org['id']}/goals",
        json={
            "title": "Launch an MVP",
            "description": "Deliver a useful first version to pilot customers",
            "success_metrics": [{"name": "pilot_users", "target": 5}],
        },
    ).json()
    return org["id"], goal["id"]


def fixture_plan() -> PlanDraft:
    return PlanDraft.model_validate(
        {
            "title": "MVP launch plan",
            "goal_interpretation": "Ship a usable pilot with measurable feedback.",
            "summary": "Build, validate, and prepare the first pilot release.",
            "assumptions": ["A pilot customer can be recruited"],
            "risks": ["Scope may exceed available capacity"],
            "tasks": [
                {
                    "title": "Define pilot scope",
                    "description": "Confirm the first release boundary.",
                    "owner_role_code": "product_lead",
                    "acceptance_criteria": ["Scope is documented", "Stakeholders approve scope"],
                    "depends_on": [],
                },
                {
                    "title": "Prepare pilot release",
                    "description": "Package the agreed scope for pilot use.",
                    "owner_role_code": "product_lead",
                    "acceptance_criteria": ["Release checklist is complete"],
                    "depends_on": [0],
                },
            ],
        }
    )


def test_plan_requires_model_configuration(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    org_id, goal_id = seed_goal(client)

    async def unavailable(_: dict[str, Any]) -> tuple[PlanDraft, str, str]:
        raise PlannerNotConfiguredError("AI planner is not configured.")

    monkeypatch.setattr("orgos_api.planning_service.generate_goal_plan", unavailable)
    response = client.post(f"/api/v1/organizations/{org_id}/goals/{goal_id}/plans", json={})
    assert response.status_code == 503
    assert "not configured" in response.json()["detail"]


def test_plan_must_be_approved_before_tasks_are_created(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    org_id, goal_id = seed_goal(client)

    async def fake_planner(_: dict[str, Any]) -> tuple[PlanDraft, str, str]:
        return fixture_plan(), "test", "fixture"

    monkeypatch.setattr("orgos_api.planning_service.generate_goal_plan", fake_planner)
    generated = client.post(
        f"/api/v1/organizations/{org_id}/goals/{goal_id}/plans", json={}
    )
    assert generated.status_code == 201, generated.text
    plan = generated.json()
    assert plan["status"] == "pending_approval"
    assert client.get(f"/api/v1/organizations/{org_id}/tasks").json() == []

    stale = client.post(
        f"/api/v1/organizations/{org_id}/plans/{plan['id']}/decision",
        json={"decision": "approve", "expected_content_hash": "0" * 64},
    )
    assert stale.status_code == 409

    approved = client.post(
        f"/api/v1/organizations/{org_id}/plans/{plan['id']}/decision",
        json={"decision": "approve", "expected_content_hash": plan["content_hash"]},
    )
    assert approved.status_code == 200, approved.text
    assert approved.json()["status"] == "approved"

    applied = client.post(f"/api/v1/organizations/{org_id}/plans/{plan['id']}/apply")
    assert applied.status_code == 200, applied.text
    task_ids = applied.json()["task_ids"]
    assert len(task_ids) == 2

    tasks = client.get(f"/api/v1/organizations/{org_id}/tasks").json()
    assert len(tasks) == 2
    assert tasks[0]["status"] == "backlog"
    assert all(task["owner_role_id"] is not None for task in tasks)

    repeated = client.post(f"/api/v1/organizations/{org_id}/plans/{plan['id']}/apply")
    assert repeated.status_code == 200
    assert repeated.json()["task_ids"] == task_ids


def test_revising_plan_invalidates_previous_hash_and_validates_role(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    org_id, goal_id = seed_goal(client)

    async def fake_planner(_: dict[str, Any]) -> tuple[PlanDraft, str, str]:
        return fixture_plan(), "test", "fixture"

    monkeypatch.setattr("orgos_api.planning_service.generate_goal_plan", fake_planner)
    plan = client.post(
        f"/api/v1/organizations/{org_id}/goals/{goal_id}/plans", json={}
    ).json()
    fields = ["title", "goal_interpretation", "summary", "assumptions", "risks", "tasks"]
    revised = {key: plan[key] for key in fields}
    revised["tasks"][0]["owner_role_code"] = "not-a-real-role"
    invalid = client.post(
        f"/api/v1/organizations/{org_id}/plans/{plan['id']}/revise", json=revised
    )
    assert invalid.status_code == 422

    revised["tasks"][0]["owner_role_code"] = None
    revised_response = client.post(
        f"/api/v1/organizations/{org_id}/plans/{plan['id']}/revise", json=revised
    )
    assert revised_response.status_code == 200, revised_response.text
    assert revised_response.json()["content_hash"] != plan["content_hash"]
    stale_approval = client.post(
        f"/api/v1/organizations/{org_id}/plans/{plan['id']}/decision",
        json={"decision": "approve", "expected_content_hash": plan["content_hash"]},
    )
    assert stale_approval.status_code == 409
