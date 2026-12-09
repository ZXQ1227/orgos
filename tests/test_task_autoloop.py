"""Tests for the converged 4-state Task lifecycle and auto-dispatch / auto-provision / acceptance loop."""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from uuid import UUID

import pytest
from orgos_domain.tasks import ALLOWED_TRANSITIONS, Task as DomainTask, TaskStatus, transition


def test_converged_task_status_set_has_five_states() -> None:
    assert {status.value for status in TaskStatus} == {
        "running",
        "needs_attention",
        "review",
        "done",
        "cancelled",
    }
    task = DomainTask("task-auto-1", "Auto-started task")
    assert task.status is TaskStatus.RUNNING


def test_converged_task_transition_graph_rules() -> None:
    # Review can be accepted (-> done) or rejected back to execution (-> running).
    review_task = DomainTask("t-r", "Deliverable review", TaskStatus.REVIEW)
    assert transition(review_task, TaskStatus.DONE).status is TaskStatus.DONE
    assert transition(review_task, TaskStatus.RUNNING).status is TaskStatus.RUNNING
    assert transition(review_task, TaskStatus.CANCELLED).status is TaskStatus.CANCELLED
    with pytest.raises(ValueError, match="Invalid task transition"):
        transition(review_task, TaskStatus.NEEDS_ATTENTION)

    # Running can transition to review, needs_attention, or cancelled, never directly done.
    running_task = DomainTask("t-run", "Active task", TaskStatus.RUNNING)
    assert transition(running_task, TaskStatus.REVIEW).status is TaskStatus.REVIEW
    assert transition(running_task, TaskStatus.NEEDS_ATTENTION).status is TaskStatus.NEEDS_ATTENTION
    with pytest.raises(ValueError, match="Invalid task transition"):
        transition(running_task, TaskStatus.DONE)

    # Needs attention can resume running or cancel, never jump to review/done.
    attn_task = DomainTask("t-attn", "Paused task", TaskStatus.NEEDS_ATTENTION)
    assert transition(attn_task, TaskStatus.RUNNING).status is TaskStatus.RUNNING
    assert transition(attn_task, TaskStatus.CANCELLED).status is TaskStatus.CANCELLED
    with pytest.raises(ValueError, match="Invalid task transition"):
        transition(attn_task, TaskStatus.REVIEW)
    with pytest.raises(ValueError, match="Invalid task transition"):
        transition(attn_task, TaskStatus.DONE)

    # Terminal states cannot transition anywhere.
    for terminal in (TaskStatus.DONE, TaskStatus.CANCELLED):
        assert ALLOWED_TRANSITIONS[terminal] == set()


def test_auto_dispatch_auto_provision_and_acceptance_api_loop(
    test_database_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """End-to-end API test covering auto-provision, high-risk gate, reject rerun, and accept calibration."""
    from conftest import reset_test_schema
    from fastapi.testclient import TestClient
    from orgos_api.config import settings
    from orgos_api.database import get_session_factory
    from orgos_api.main import app
    from orgos_api.models import AgentToolGrant, Task
    from sqlalchemy import create_engine, select

    monkeypatch.setattr(
        settings,
        "api_access_token_secret",
        "orgos-test-autoloop-delegation-secret-at-least-32-bytes",
    )
    engine = create_engine(test_database_url)
    reset_test_schema(engine)

    try:
        with TestClient(app) as client:
            org = client.post(
                "/api/v1/organizations",
                json={"name": "AutoLoop Studio", "slug": "autoloop-studio"},
            )
            assert org.status_code == 201, org.text
            org_id = org.json()["id"]

            # 1. Low-risk task with no pre-existing Agent auto-provisions a least-privilege Agent + draft skill.
            low_task = client.post(
                f"/api/v1/organizations/{org_id}/tasks",
                json={
                    "title": "Summarize customer feedback",
                    "description": "Synthesize top themes",
                    "risk_level": "low",
                    "required_capabilities": [{"code": "research.feedback", "min_proficiency": 3}],
                    "acceptance_criteria": ["Top 3 themes listed with evidence"],
                },
            )
            assert low_task.status_code == 201, low_task.text
            low_payload = low_task.json()
            assert low_payload["status"] == "running"
            assert low_payload["auto_provisioned_agent"] is True
            assert low_payload["owner_agent_id"] is not None
            assert low_payload["draft_skill_json"]["executable"] is False
            assert low_payload["draft_skill_json"]["revision"] == 1

            # Verify zero tool grants were created for the auto-provisioned agent.
            async def count_grants(agent_id: str) -> int:
                factory = get_session_factory()
                async with factory() as session:
                    rows = await session.scalars(
                        select(AgentToolGrant).where(AgentToolGrant.agent_id == UUID(agent_id))
                    )
                    return len(list(rows.all()))

            assert asyncio.run(count_grants(low_payload["owner_agent_id"])) == 0

            # 2. High-risk task with no eligible high-risk Agent is blocked in needs_attention.
            high_task = client.post(
                f"/api/v1/organizations/{org_id}/tasks",
                json={
                    "title": "Rotate production keys",
                    "risk_level": "high",
                    "acceptance_criteria": ["Rotation verified"],
                },
            )
            assert high_task.status_code == 201, high_task.text
            high_payload = high_task.json()
            assert high_payload["status"] == "needs_attention"
            assert high_payload["attention_reason"] == "high_risk_no_eligible_agent"
            assert high_payload["owner_agent_id"] is None

            # 3. Move low task to review, inspect review-context, reject with feedback -> bumps draft_skill v2 & reruns.
            moved = client.post(
                f"/api/v1/organizations/{org_id}/tasks/{low_payload['id']}/transitions",
                json={"target_status": "review", "expected_status": "running"},
            )
            assert moved.status_code == 200, moved.text

            ctx = client.get(
                f"/api/v1/organizations/{org_id}/tasks/{low_payload['id']}/review-context"
            )
            assert ctx.status_code == 200, ctx.text
            assert ctx.json()["status"] == "review"

            rejected = client.post(
                f"/api/v1/organizations/{org_id}/tasks/{low_payload['id']}/reject",
                json={"expected_status": "review", "feedback": "Add direct customer quotes for each theme."},
            )
            assert rejected.status_code == 200, rejected.text
            rej_payload = rejected.json()
            assert rej_payload["task"]["status"] == "running"
            assert rej_payload["draft_skill_revision"] == 2
            assert rej_payload["task"]["last_review_feedback"] == "Add direct customer quotes for each theme."

            # 4. Move back to review and accept -> task done + agent capability verified & calibrated.
            moved2 = client.post(
                f"/api/v1/organizations/{org_id}/tasks/{low_payload['id']}/transitions",
                json={"target_status": "review", "expected_status": "running"},
            )
            assert moved2.status_code == 200, moved2.text

            accepted = client.post(
                f"/api/v1/organizations/{org_id}/tasks/{low_payload['id']}/accept",
                json={
                    "expected_status": "review",
                    "comment": "Quotes added and verified.",
                    "verify_agent_capabilities": True,
                    "promote_to_skill_candidate": True,
                },
            )
            assert accepted.status_code == 200, accepted.text
            acc_payload = accepted.json()
            assert acc_payload["task"]["status"] == "done"
            assert any(
                cap["code"] == "research.feedback" and cap["verified"] is True
                for cap in acc_payload["calibrated_capabilities"]
            )
    finally:
        engine.dispose()
