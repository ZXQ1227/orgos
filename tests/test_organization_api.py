from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.engine import Engine

from orgos_api.config import settings
from orgos_api.main import app
from orgos_api.models import Base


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
    task = client.post(
        f"/api/v1/organizations/{org_id}/tasks",
        json={
            "title": "Write product brief",
            "acceptance_criteria": ["Brief reviewed", "Risks listed"],
        },
    )
    assert task.status_code == 201, task.text
    task_id = task.json()["id"]

    ready = client.post(
        f"/api/v1/organizations/{org_id}/tasks/{task_id}/transitions",
        json={"target_status": "ready"},
    )
    assert ready.status_code == 200, ready.text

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

    audit = client.get(f"/api/v1/organizations/{org_id}/audit-events")
    assert audit.status_code == 200
    assert any(event["action"] == "task.status_changed" for event in audit.json())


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
