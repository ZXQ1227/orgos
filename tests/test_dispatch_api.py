import os
from collections.abc import Iterator

import pytest
from conftest import reset_test_schema
from fastapi.testclient import TestClient
from orgos_api.approval_auth import get_approval_actor
from orgos_api.config import settings
from orgos_api.main import app
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine


def act_as_test_approver(
    monkeypatch: pytest.MonkeyPatch, organization_id: str, agent_id: str
) -> None:
    """Bypass token auth with an actor holding every tool-management permission.

    The mechanics of signed approval tokens are covered in
    tests/test_approval_auth.py; these tests exercise grant and approval flows.
    """
    monkeypatch.setitem(
        app.dependency_overrides,
        get_approval_actor,
        lambda: {
            "sub": "user:test-approver",
            "org_ids": [organization_id],
            "agent_ids": [agent_id],
            "permissions": [
                "tool.grant",
                "tool.invoke",
                "tool.approve",
                "tool.approve.high",
            ],
        },
    )


@pytest.fixture(autouse=True)
def clean_database(
    test_database_url: str, monkeypatch: pytest.MonkeyPatch
) -> Iterator[None]:
    monkeypatch.setattr(
        settings, "api_access_token_secret", "orgos-test-worker-delegation-secret-at-least-32-bytes"
    )
    engine: Engine = create_engine(test_database_url)
    reset_test_schema(engine)
    # The next test performs its own drop/create reset. Do not drop the
    # schema during teardown: later PostgreSQL integration tests share this
    # migrated database and rely on the tables remaining available.
    yield
    engine.dispose()


@pytest.fixture
def client() -> Iterator[TestClient]:
    with TestClient(app) as test_client:
        yield test_client


def setup_dispatch(client: TestClient, *, verified: bool = True) -> tuple[str, str, str, str]:
    org = client.post("/api/v1/organizations", json={"name": "Dispatch Co", "slug": "dispatch-co"}).json()
    role = client.post(
        f"/api/v1/organizations/{org['id']}/roles",
        json={
            "name": "Research",
            "code": "research",
            "responsibility": "Research and synthesis",
            "risk_ceiling": "high",
        },
    ).json()
    agent = client.post(
        f"/api/v1/organizations/{org['id']}/agents",
        json={
            "role_id": role["id"],
            "display_name": "Research Agent",
            "max_concurrency": 1,
            "dispatch_enabled": True,
        },
    )
    assert agent.status_code == 201, agent.text
    capability = client.post(
        f"/api/v1/organizations/{org['id']}/agents/{agent.json()['id']}/capabilities",
        json={
            "code": "research.synthesis",
            "proficiency": 4,
            "evidence": "Reviewed evaluation fixture",
        },
    )
    assert capability.status_code == 201, capability.text
    verification_path = (
        f"/api/v1/organizations/{org['id']}/agents/{agent.json()['id']}/"
        f"capabilities/{capability.json()['id']}/verification"
    )
    verification = client.post(
        verification_path,
        json={"verified": verified, "reason": "Human reviewed evaluation fixture"},
    )
    assert verification.status_code == 200, verification.text
    task = client.post(
        f"/api/v1/organizations/{org['id']}/tasks",
        json={
            "title": "Synthesize market research",
            "description": "Produce a sourced market summary",
            "owner_role_id": role["id"],
            "acceptance_criteria": ["Summary includes cited sources"],
            "risk_level": "medium",
            "required_capabilities": [
                {"code": "research.synthesis", "min_proficiency": 3}
            ],
        },
    )
    assert task.status_code == 201, task.text
    return org["id"], role["id"], agent.json()["id"], task.json()["id"]


def test_recommendation_requires_verified_skill_and_confirmation_assigns_agent(
    client: TestClient,
) -> None:
    org_id, _, agent_id, task_id = setup_dispatch(client)
    recommendation = client.post(
        f"/api/v1/organizations/{org_id}/dispatch/recommendations",
        json={"task_id": task_id},
    )
    assert recommendation.status_code == 201, recommendation.text
    proposal = recommendation.json()
    assert proposal["status"] == "pending"
    assert proposal["candidate_snapshot"][0]["agent_id"] == agent_id
    assert proposal["candidate_snapshot"][0]["eligible"] is True

    confirmed = client.post(
        f"/api/v1/organizations/{org_id}/dispatch/recommendations/{proposal['id']}/confirm",
        json={"agent_id": agent_id},
    )
    assert confirmed.status_code == 200, confirmed.text
    assert confirmed.json()["status"] == "assigned"

    task = client.get(f"/api/v1/organizations/{org_id}/tasks").json()[0]
    assert task["owner_agent_id"] == agent_id
    assert task["status"] == "ready"


def test_unverified_skill_is_not_dispatchable(client: TestClient) -> None:
    org_id, _, _, task_id = setup_dispatch(client, verified=False)
    recommendation = client.post(
        f"/api/v1/organizations/{org_id}/dispatch/recommendations",
        json={"task_id": task_id},
    )
    assert recommendation.status_code == 201, recommendation.text
    proposal = recommendation.json()
    assert proposal["status"] == "no_candidate"
    assert proposal["candidate_snapshot"][0]["eligible"] is False
    assert any(
        reason.startswith("missing_verified_capability")
        for reason in proposal["candidate_snapshot"][0]["reasons"]
    )


def test_full_capacity_excludes_agent_from_next_recommendation(client: TestClient) -> None:
    org_id, role_id, _, first_task_id = setup_dispatch(client)
    first = client.post(
        f"/api/v1/organizations/{org_id}/dispatch/recommendations",
        json={"task_id": first_task_id},
    ).json()
    confirmed = client.post(
        f"/api/v1/organizations/{org_id}/dispatch/recommendations/{first['id']}/confirm",
        json={"agent_id": first["candidate_snapshot"][0]["agent_id"]},
    )
    assert confirmed.status_code == 200

    second_task = client.post(
        f"/api/v1/organizations/{org_id}/tasks",
        json={
            "title": "Second research task",
            "acceptance_criteria": ["Second report exists"],
            "owner_role_id": role_id,
            "risk_level": "low",
            "required_capabilities": [
                {"code": "research.synthesis", "min_proficiency": 3}
            ],
        },
    )
    assert second_task.status_code == 201, second_task.text
    second = client.post(
        f"/api/v1/organizations/{org_id}/dispatch/recommendations",
        json={"task_id": second_task.json()["id"]},
    )
    assert second.status_code == 201, second.text
    assert second.json()["status"] == "no_candidate"
    assert "capacity_exhausted" in second.json()["candidate_snapshot"][0]["reasons"]


def test_capability_can_be_maintained_and_candidate_snapshot_is_explainable(
    client: TestClient,
) -> None:
    org_id, _, agent_id, task_id = setup_dispatch(client)
    capability = client.get(
        f"/api/v1/organizations/{org_id}/agents/{agent_id}/capabilities"
    ).json()[0]
    updated = client.patch(
        f"/api/v1/organizations/{org_id}/agents/{agent_id}/capabilities/{capability['id']}",
        json={
            "proficiency": 5,
            "status": "active",
            "evidence": "Updated evaluation evidence",
        },
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["proficiency"] == 5
    assert updated.json()["verified"] is False
    verified = client.post(
        f"/api/v1/organizations/{org_id}/agents/{agent_id}/capabilities/{capability['id']}/verification",
        json={"verified": True, "reason": "Re-reviewed updated evidence"},
    )
    assert verified.status_code == 200, verified.text

    proposal = client.post(
        f"/api/v1/organizations/{org_id}/dispatch/recommendations",
        json={"task_id": task_id},
    )
    assert proposal.status_code == 201, proposal.text
    candidate = proposal.json()["candidate_snapshot"][0]
    assert candidate["display_name"] == "Research Agent"
    assert candidate["role_name"] == "Research"
    assert candidate["active_load"] == 0
    assert candidate["max_concurrency"] == 1
    assert candidate["remaining_capacity"] == 1
    assert candidate["capabilities"][0]["proficiency"] == 5
    assert candidate["capabilities"][0]["verified"] is True

    assigned = client.post(
        f"/api/v1/organizations/{org_id}/dispatch/recommendations/{proposal.json()['id']}/confirm",
        json={"agent_id": agent_id},
    )
    assert assigned.status_code == 200, assigned.text
    changed = client.patch(
        f"/api/v1/organizations/{org_id}/agents/{agent_id}/capabilities/{capability['id']}",
        json={
            "proficiency": 4,
            "status": "active",
            "evidence": "Evidence changed after assignment",
        },
    )
    assert changed.status_code == 200, changed.text
    run = client.post(
        f"/api/v1/organizations/{org_id}/tasks/{task_id}/execution-runs",
        json={"idempotency_key": "runtime-capability-recheck-001"},
    )
    assert run.status_code == 409


def test_execution_run_is_idempotent_and_starts_queued(client: TestClient) -> None:
    org_id, _, agent_id, task_id = setup_dispatch(client)
    proposal = client.post(
        f"/api/v1/organizations/{org_id}/dispatch/recommendations",
        json={"task_id": task_id},
    ).json()
    assigned = client.post(
        f"/api/v1/organizations/{org_id}/dispatch/recommendations/{proposal['id']}/confirm",
        json={"agent_id": agent_id},
    )
    assert assigned.status_code == 200, assigned.text

    path = f"/api/v1/organizations/{org_id}/tasks/{task_id}/execution-runs"
    first = client.post(path, json={"idempotency_key": "runtime-idempotency-001"})
    assert first.status_code == 201, first.text
    assert first.json()["status"] == "queued"
    second = client.post(path, json={"idempotency_key": "runtime-idempotency-001"})
    assert second.status_code == 201, second.text
    assert second.json()["id"] == first.json()["id"]


def test_high_risk_execution_waits_for_explicit_approval(client: TestClient) -> None:
    org_id, role_id, agent_id, _ = setup_dispatch(client)
    task = client.post(
        f"/api/v1/organizations/{org_id}/tasks",
        json={
            "title": "High risk research action",
            "acceptance_criteria": ["A reviewable report exists"],
            "owner_role_id": role_id,
            "risk_level": "high",
            "required_capabilities": [
                {"code": "research.synthesis", "min_proficiency": 3}
            ],
        },
    )
    assert task.status_code == 201, task.text
    task_id = task.json()["id"]
    proposal = client.post(
        f"/api/v1/organizations/{org_id}/dispatch/recommendations",
        json={"task_id": task_id},
    ).json()
    assigned = client.post(
        f"/api/v1/organizations/{org_id}/dispatch/recommendations/{proposal['id']}/confirm",
        json={"agent_id": agent_id},
    )
    assert assigned.status_code == 200, assigned.text

    run = client.post(
        f"/api/v1/organizations/{org_id}/tasks/{task_id}/execution-runs",
        json={"idempotency_key": "high-risk-run-approval-001"},
    )
    assert run.status_code == 201, run.text
    assert run.json()["status"] == "awaiting_approval"

    approval = client.post(
        f"/api/v1/organizations/{org_id}/tasks/{task_id}/execution-runs/{run.json()['id']}/approval",
        json={"approved": True, "reason": "Human reviewed the exact task scope"},
    )
    assert approval.status_code == 200, approval.text
    assert approval.json()["status"] == "queued"


def test_runtime_policy_pause_blocks_execution_creation(client: TestClient) -> None:
    org_id, _, agent_id, task_id = setup_dispatch(client)
    proposal = client.post(
        f"/api/v1/organizations/{org_id}/dispatch/recommendations",
        json={"task_id": task_id},
    ).json()
    assigned = client.post(
        f"/api/v1/organizations/{org_id}/dispatch/recommendations/{proposal['id']}/confirm",
        json={"agent_id": agent_id},
    )
    assert assigned.status_code == 200

    policy = client.put(
        f"/api/v1/organizations/{org_id}/runtime-policy",
        json={
            "monthly_budget_micros": None,
            "max_run_cost_micros": None,
            "max_active_runs": 5,
            "paused": True,
            "pause_reason": "Operator incident response",
        },
    )
    assert policy.status_code == 200, policy.text
    assert policy.json()["paused"] is True

    run = client.post(
        f"/api/v1/organizations/{org_id}/tasks/{task_id}/execution-runs",
        json={"idempotency_key": "runtime-paused-run-001"},
    )
    assert run.status_code == 429
    assert "paused" in run.json()["detail"].lower()


def test_runtime_budget_requires_model_pricing(client: TestClient) -> None:
    org_id, _, agent_id, task_id = setup_dispatch(client)
    proposal = client.post(
        f"/api/v1/organizations/{org_id}/dispatch/recommendations",
        json={"task_id": task_id},
    ).json()
    assigned = client.post(
        f"/api/v1/organizations/{org_id}/dispatch/recommendations/{proposal['id']}/confirm",
        json={"agent_id": agent_id},
    )
    assert assigned.status_code == 200

    policy = client.put(
        f"/api/v1/organizations/{org_id}/runtime-policy",
        json={
            "monthly_budget_micros": 100_000_000,
            "max_run_cost_micros": 10_000_000,
            "max_active_runs": 5,
            "paused": False,
        },
    )
    assert policy.status_code == 200, policy.text

    run = client.post(
        f"/api/v1/organizations/{org_id}/tasks/{task_id}/execution-runs",
        json={"idempotency_key": "runtime-unpriced-budget-001"},
    )
    assert run.status_code == 409
    assert "token prices" in run.json()["detail"].lower()


def test_queued_run_can_be_cancelled_and_manually_retried(client: TestClient) -> None:
    org_id, _, agent_id, task_id = setup_dispatch(client)
    proposal = client.post(
        f"/api/v1/organizations/{org_id}/dispatch/recommendations",
        json={"task_id": task_id},
    ).json()
    assigned = client.post(
        f"/api/v1/organizations/{org_id}/dispatch/recommendations/{proposal['id']}/confirm",
        json={"agent_id": agent_id},
    )
    assert assigned.status_code == 200

    run = client.post(
        f"/api/v1/organizations/{org_id}/tasks/{task_id}/execution-runs",
        json={"idempotency_key": "runtime-cancel-retry-001"},
    )
    assert run.status_code == 201
    run_id = run.json()["id"]
    cancelled = client.post(
        f"/api/v1/organizations/{org_id}/execution-runs/{run_id}/cancel",
        json={"reason": "Operator requested cancellation"},
    )
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "cancelled"

    retried = client.post(
        f"/api/v1/organizations/{org_id}/execution-runs/{run_id}/retry",
        json={"reason": "Retry after reviewing the task"},
    )
    assert retried.status_code == 200, retried.text
    assert retried.json()["status"] == "queued"
    assert retried.json()["attempt_count"] == 0


def test_runtime_usage_summary_and_org_run_list(client: TestClient) -> None:
    org_id, _, agent_id, task_id = setup_dispatch(client)
    proposal = client.post(
        f"/api/v1/organizations/{org_id}/dispatch/recommendations",
        json={"task_id": task_id},
    ).json()
    assigned = client.post(
        f"/api/v1/organizations/{org_id}/dispatch/recommendations/{proposal['id']}/confirm",
        json={"agent_id": agent_id},
    )
    assert assigned.status_code == 200
    run = client.post(
        f"/api/v1/organizations/{org_id}/tasks/{task_id}/execution-runs",
        json={"idempotency_key": "runtime-org-list-001"},
    )
    assert run.status_code == 201

    runs = client.get(f"/api/v1/organizations/{org_id}/execution-runs")
    assert runs.status_code == 200
    assert len(runs.json()) == 1
    usage = client.get(f"/api/v1/organizations/{org_id}/runtime-usage")
    assert usage.status_code == 200
    assert usage.json()["active_runs"] == 1
    assert usage.json()["currency"] == "USD"


def test_agent_tool_requires_explicit_grant_and_is_idempotent(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    org_id, _, agent_id, task_id = setup_dispatch(client)
    act_as_test_approver(monkeypatch, org_id, agent_id)
    proposal = client.post(
        f"/api/v1/organizations/{org_id}/dispatch/recommendations",
        json={"task_id": task_id},
    ).json()
    assigned = client.post(
        f"/api/v1/organizations/{org_id}/dispatch/recommendations/{proposal['id']}/confirm",
        json={"agent_id": agent_id},
    )
    assert assigned.status_code == 200
    run = client.post(
        f"/api/v1/organizations/{org_id}/tasks/{task_id}/execution-runs",
        json={"idempotency_key": "tool-run-created-0001"},
    )
    assert run.status_code == 201
    run_id = run.json()["id"]

    engine = create_engine(os.environ["ORGOS_TEST_DATABASE_URL"])
    with engine.begin() as connection:
        connection.execute(
            text("UPDATE agent_runs SET status = 'running' WHERE id = :run_id"),
            {"run_id": run_id},
        )
        connection.execute(
            text(
                "INSERT INTO tool_definitions "
                "(code,name,description,version,risk_level,requires_approval,execution_mode,"
                "side_effect_mode,input_schema,output_schema,replay_policy,timeout_seconds,enabled) "
                "VALUES ('calculator','Calculator','Bounded arithmetic','1.0.0','low',false,"
                "'in_process','pure', CAST(:schema AS json), "
                "CAST(:output_schema AS json), 'manual_only', 2, true)"
            ),
            {
                "schema": '{"type":"object","required":["expression"]}',
                "output_schema": (
                    '{"type":"object","required":["value"],'
                    '"properties":{"value":{"type":"number"}}}'
                ),
            },
        )
    engine.dispose()

    base = f"/api/v1/organizations/{org_id}"
    denied = client.post(
        f"{base}/execution-runs/{run_id}/tool-calls",
        json={
            "tool_code": "calculator",
            "input": {"expression": "2+2"},
            "idempotency_key": "tool-call-no-grant-0001",
        },
    )
    assert denied.status_code == 403

    grant = client.post(
        f"{base}/agents/{agent_id}/tool-grants",
        json={
            "tool_code": "calculator",
            "enabled": True,
            "reason": "Allow deterministic arithmetic for task estimates",
        },
    )
    assert grant.status_code == 201, grant.text

    payload = {
        "tool_code": "calculator",
        "input": {"expression": "2+2"},
        "idempotency_key": "tool-call-idempotent-001",
    }
    first = client.post(f"{base}/execution-runs/{run_id}/tool-calls", json=payload)
    assert first.status_code == 201, first.text
    assert first.json()["status"] == "queued"
    again = client.post(f"{base}/execution-runs/{run_id}/tool-calls", json=payload)
    assert again.status_code == 201
    assert again.json()["id"] == first.json()["id"]

    changed = {**payload, "input": {"expression": "9+9"}}
    conflict = client.post(f"{base}/execution-runs/{run_id}/tool-calls", json=changed)
    assert conflict.status_code == 409


def test_high_risk_tool_call_waits_for_human_approval(
    client: TestClient, monkeypatch
) -> None:
    org_id, _, agent_id, task_id = setup_dispatch(client)
    act_as_test_approver(monkeypatch, org_id, agent_id)
    proposal = client.post(
        f"/api/v1/organizations/{org_id}/dispatch/recommendations",
        json={"task_id": task_id},
    ).json()
    assigned = client.post(
        f"/api/v1/organizations/{org_id}/dispatch/recommendations/{proposal['id']}/confirm",
        json={"agent_id": agent_id},
    )
    assert assigned.status_code == 200
    run = client.post(
        f"/api/v1/organizations/{org_id}/tasks/{task_id}/execution-runs",
        json={"idempotency_key": "tool-run-approval-0001"},
    )
    assert run.status_code == 201
    run_id = run.json()["id"]

    engine = create_engine(os.environ["ORGOS_TEST_DATABASE_URL"])
    with engine.begin() as connection:
        connection.execute(
            text("UPDATE agent_runs SET status = 'running' WHERE id = :run_id"),
            {"run_id": run_id},
        )
        connection.execute(
            text(
                "INSERT INTO tool_definitions "
                "(code,name,description,version,risk_level,requires_approval,execution_mode,"
                "side_effect_mode,input_schema,output_schema,replay_policy,timeout_seconds,enabled) "
                "VALUES ('python_sandbox','Python Sandbox','Isolated Python','1.0.0','high',true,"
                "'isolated_container','non_idempotent', CAST(:schema AS json), "
                "CAST(:output_schema AS json), 'manual_only', 5, true)"
            ),
            {
                "schema": '{"type":"object","required":["code"]}',
                "output_schema": (
                    '{"type":"object","required":["stdout","stderr","exit_code"],'
                    '"properties":{"stdout":{"type":"string"},"stderr":{"type":"string"},'
                    '"exit_code":{"type":"integer"}}}'
                ),
            },
        )
    engine.dispose()
    monkeypatch.setattr(settings, "sandbox_python_enabled", True)

    base = f"/api/v1/organizations/{org_id}"
    grant = client.post(
        f"{base}/agents/{agent_id}/tool-grants",
        json={
            "tool_code": "python_sandbox",
            "enabled": True,
            "reason": "Temporary reviewed test grant",
        },
    )
    assert grant.status_code == 201, grant.text
    call = client.post(
        f"{base}/execution-runs/{run_id}/tool-calls",
        json={
            "tool_code": "python_sandbox",
            "input": {"code": "print('hello')"},
            "idempotency_key": "tool-call-approval-0001",
        },
    )
    assert call.status_code == 201, call.text
    assert call.json()["status"] == "awaiting_approval"

    approval = client.post(
        f"{base}/tool-calls/{call.json()['id']}/approval",
        json={"approved": True, "reason": "Reviewed sandbox request"},
    )
    assert approval.status_code == 200, approval.text
    assert approval.json()["status"] == "queued"


def test_latest_task_recommendation_returns_saved_proposal_and_is_org_scoped(
    client: TestClient,
) -> None:
    org_id, _, _, task_id = setup_dispatch(client)
    path = f"/api/v1/organizations/{org_id}/dispatch/tasks/{task_id}/recommendation"
    missing = client.get(path)
    assert missing.status_code == 200
    assert missing.json() is None

    created = client.post(
        f"/api/v1/organizations/{org_id}/dispatch/recommendations",
        json={"task_id": task_id},
    )
    assert created.status_code == 201, created.text
    fetched = client.get(path)
    assert fetched.status_code == 200
    assert fetched.json()["id"] == created.json()["id"]
    assert fetched.json()["task_id"] == task_id

    other_org = client.post(
        "/api/v1/organizations", json={"name": "Other Dispatch Co", "slug": "other-dispatch-co"}
    ).json()
    cross_org = client.get(
        f"/api/v1/organizations/{other_org['id']}/dispatch/tasks/{task_id}/recommendation"
    )
    assert cross_org.status_code == 404
