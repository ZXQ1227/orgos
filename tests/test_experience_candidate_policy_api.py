from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from orgos_api.api_authorization import authorize_api_request
from orgos_api.main import app
from sqlalchemy import create_engine

from conftest import reset_test_schema


@pytest.fixture(autouse=True)
def clean_database(test_database_url: str) -> Iterator[None]:
    engine = create_engine(test_database_url)
    reset_test_schema(engine)
    yield
    engine.dispose()


@pytest.fixture
def client() -> Iterator[TestClient]:
    with TestClient(app) as test_client:
        yield test_client


def _principal(subject: str) -> dict:
    return {
        "iss": "orgos",
        "sub": subject,
        "actor_type": "human",
        "org_ids": ["*"],
        "agent_ids": ["*"],
        "permissions": ["*"],
    }


def _create_org(client: TestClient, slug: str) -> str:
    response = client.post(
        "/api/v1/organizations",
        json={"name": slug, "slug": slug, "description": "Policy API test"},
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


def test_candidate_policy_http_governance_lifecycle_and_tenant_isolation(
    client: TestClient,
) -> None:
    organization_id = _create_org(client, "policy-api-org")
    other_organization_id = _create_org(client, "policy-api-other-org")
    base = f"/api/v1/organizations/{organization_id}/candidate-policies"
    payload = {
        "version": "candidate-v1",
        "min_occurrences": 3,
        "min_score": 80,
        "allowed_scoring_policy_versions": ["ce1-quality-v1"],
    }

    created = client.post(base, json=payload)
    assert created.status_code == 201, created.text
    policy = created.json()
    policy_id = policy["id"]
    assert policy["status"] == "draft"
    assert policy["revision"] == 1
    assert policy["approved_by_subject_id"] is None

    listed = client.get(base)
    assert listed.status_code == 200
    assert [item["id"] for item in listed.json()] == [policy_id]
    detail = client.get(f"{base}/{policy_id}")
    assert detail.status_code == 200
    assert detail.json()["version"] == "candidate-v1"

    duplicate = client.post(base, json=payload)
    assert duplicate.status_code == 409

    wrong_tenant = client.get(
        f"/api/v1/organizations/{other_organization_id}/candidate-policies/{policy_id}"
    )
    assert wrong_tenant.status_code == 404

    author_approval = client.post(
        f"{base}/{policy_id}/approval", json={"expected_revision": 1}
    )
    assert author_approval.status_code == 403

    previous = app.dependency_overrides.get(authorize_api_request)

    async def reviewer_principal():
        from orgos_api.api_authorization import current_actor_context

        principal = _principal("user:policy-reviewer")
        current_actor_context.set(principal)
        return principal

    app.dependency_overrides[authorize_api_request] = reviewer_principal
    try:
        approved = client.post(
            f"{base}/{policy_id}/approval", json={"expected_revision": 1}
        )
        assert approved.status_code == 200, approved.text
        assert approved.json()["status"] == "approved"
        assert approved.json()["revision"] == 2
        assert approved.json()["approved_by_subject_id"] == "user:policy-reviewer"

        stale_disable = client.post(
            f"{base}/{policy_id}/disable",
            json={"expected_revision": 1, "reason": "Superseded"},
        )
        assert stale_disable.status_code == 409

        disabled = client.post(
            f"{base}/{policy_id}/disable",
            json={"expected_revision": 2, "reason": "Superseded by candidate-v2"},
        )
        assert disabled.status_code == 200, disabled.text
        assert disabled.json()["status"] == "disabled"
        assert disabled.json()["revision"] == 3

        decisions = client.get(f"{base}/{policy_id}/decisions")
        assert decisions.status_code == 200
        assert [item["decision_type"] for item in decisions.json()] == [
            "disabled",
            "approved",
        ]
        assert decisions.json()[0]["reason"] == "Superseded by candidate-v2"

        audit = client.get(f"/api/v1/organizations/{organization_id}/audit-events")
        assert audit.status_code == 200
        actions = {event["action"] for event in audit.json()}
        assert {
            "skill_candidate_policy.created",
            "skill_candidate_policy.approved",
            "skill_candidate_policy.disabled",
        } <= actions
    finally:
        if previous is None:
            app.dependency_overrides.pop(authorize_api_request, None)
        else:
            app.dependency_overrides[authorize_api_request] = previous
