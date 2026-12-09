"""End-to-end tests for Goal-level confirmation, Auto-QA rework, DAG progression, and Goal synthesis."""

from __future__ import annotations

import asyncio
from collections.abc import Iterator

import pytest
from conftest import reset_test_schema
from fastapi.testclient import TestClient
from orgos_api.auto_qa_service import claim_next_auto_qa_task, process_task_auto_qa
from orgos_api.config import settings
from orgos_api.database import get_session_factory
from orgos_api.execution_provider import ProviderTurnResult
from orgos_api.execution_service import claim_next_run, execute_run
from orgos_api.main import app
from sqlalchemy import create_engine
from sqlalchemy.engine import Engine


@pytest.fixture(autouse=True)
def clean_database(test_database_url: str, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setattr(
        settings,
        "api_access_token_secret",
        "orgos-test-autopilot-secret-key-at-least-32-bytes",
    )
    monkeypatch.setattr(settings, "llm_api_key", None)
    monkeypatch.setattr(settings, "llm_model", None)
    monkeypatch.setattr(settings, "planner_api_key", None)
    monkeypatch.setattr(settings, "planner_model", None)
    engine: Engine = create_engine(test_database_url)
    reset_test_schema(engine)
    yield
    engine.dispose()


async def _drain_one_run(worker_id: str = "test-worker") -> bool:
    factory = get_session_factory()
    async with factory() as session:
        run = await claim_next_run(session, worker_id)
    if run is None:
        return False
    async with factory() as session:
        await execute_run(session, run.id, worker_id)
    return True


async def _drain_one_qa() -> dict | None:
    factory = get_session_factory()
    async with factory() as session:
        target = await claim_next_auto_qa_task(session)
    if target is None:
        return None
    org_id, task_id = target
    async with factory() as session:
        return await process_task_auto_qa(session, org_id, task_id)


def test_goal_launch_approve_auto_qa_dag_and_synthesis() -> None:
    """Full autopilot pipeline: auto-slug -> launch -> atomic approve+apply -> 3-step DAG -> synthesis."""
    with TestClient(app) as client:
        # 1. Create org with Chinese name and NO manual slug
        org_resp = client.post("/api/v1/organizations", json={"name": "星海智能"})
        assert org_resp.status_code == 201, org_resp.text
        org = org_resp.json()
        org_id = org["id"]
        assert org["slug"].startswith("org-")

        # 2. Launch goal in one click (no description or manual plan step)
        launch_resp = client.post(
            f"/api/v1/organizations/{org_id}/goals/launch",
            json={"title": "制定 Q3 产品增长方案"},
        )
        assert launch_resp.status_code == 201, launch_resp.text
        launched = launch_resp.json()
        goal = launched["goal"]
        proposal = launched["proposal"]
        assert goal["status"] == "pending_approval"
        assert proposal is not None
        assert proposal["status"] == "pending_approval"
        assert len(proposal["tasks"]) == 3

        # 3. Single-click atomic approve-and-apply
        applied_resp = client.post(
            f"/api/v1/organizations/{org_id}/plans/{proposal['id']}/approve-and-apply",
            json={"expected_content_hash": proposal["content_hash"]},
        )
        assert applied_resp.status_code == 200, applied_resp.text
        applied = applied_resp.json()
        assert applied["proposal"]["status"] == "applied"
        assert applied["goal"]["status"] == "in_progress"
        assert len(applied["tasks"]) == 3

        # 4. Drain worker + Auto-QA across all 3 dependent tasks with ZERO human clicks
        steps = 0
        while steps < 12:
            ran = asyncio.run(_drain_one_run())
            qa = asyncio.run(_drain_one_qa())
            if not ran and qa is None:
                break
            steps += 1

        workspace = client.get(f"/api/v1/organizations/{org_id}/goals/workspace")
        assert workspace.status_code == 200, workspace.text
        ws = workspace.json()
        assert len(ws["goals"]) == 1
        final_goal = ws["goals"][0]
        assert final_goal["status"] == "completed"
        assert final_goal["final_summary_markdown"]
        assert "制定 Q3 产品增长方案" in final_goal["final_summary_markdown"]
        assert all(t["status"] == "done" for t in ws["tasks"])
        assert all((t["auto_qa_report_json"] or {}).get("passed") is True for t in ws["tasks"])

        # 5. CEO submits 1-sentence feedback -> revision task starts automatically and re-completes goal
        fb_resp = client.post(
            f"/api/v1/organizations/{org_id}/goals/{goal['id']}/feedback",
            json={"feedback": "补充渠道预算占比建议"},
        )
        assert fb_resp.status_code == 201, fb_resp.text
        assert fb_resp.json()["goal"]["status"] == "in_progress"

        assert asyncio.run(_drain_one_run()) is True
        qa_res = asyncio.run(_drain_one_qa())
        assert qa_res is not None and qa_res["outcome"] == "passed"
        assert qa_res["goal_completed"] is True


def test_auto_qa_rework_and_max_retry_escalation(monkeypatch: pytest.MonkeyPatch) -> None:
    """Auto-QA retries up to 2 times on failure, then escalates to needs_attention."""
    from orgos_api import execution_provider

    attempts = {"count": 0}

    async def always_failing_turn(self, agent: dict, messages: list[dict], tools=()) -> ProviderTurnResult:
        attempts["count"] += 1
        content = f"[QA_FAIL] Incomplete draft #{attempts['count']} for review"
        return ProviderTurnResult(
            content=content,
            tool_calls=(),
            finish_reason="stop",
            assistant_message={"role": "assistant", "content": content},
        )

    monkeypatch.setattr(execution_provider.MockProvider, "generate_turn", always_failing_turn)

    with TestClient(app) as client:
        org_id = client.post("/api/v1/organizations", json={"name": "QA Test Co"}).json()["id"]
        task_resp = client.post(
            f"/api/v1/organizations/{org_id}/tasks",
            json={"title": "起草合规说明"},
        )
        assert task_resp.status_code == 201, task_resp.text
        task = task_resp.json()
        assert task["acceptance_criteria"]  # auto-populated default criteria

        # Attempt 1 -> rework
        assert asyncio.run(_drain_one_run()) is True
        qa1 = asyncio.run(_drain_one_qa())
        assert qa1 is not None and qa1["outcome"] == "rework"
        assert qa1["attempt"] == 1

        # Attempt 2 -> rework
        assert asyncio.run(_drain_one_run()) is True
        qa2 = asyncio.run(_drain_one_qa())
        assert qa2 is not None and qa2["outcome"] == "rework"
        assert qa2["attempt"] == 2

        # Attempt 3 -> escalated to needs_attention (does not loop forever)
        assert asyncio.run(_drain_one_run()) is True
        qa3 = asyncio.run(_drain_one_qa())
        assert qa3 is not None and qa3["outcome"] == "escalated"

        tasks = client.get(f"/api/v1/organizations/{org_id}/tasks").json()
        assert tasks[0]["status"] == "needs_attention"
        assert tasks[0]["attention_reason"] == "auto_qa_failed_max_retries"


def test_human_review_flag_blocks_auto_qa() -> None:
    """Tasks flagged requires_human_review=True stay in `review` for human acceptance."""
    with TestClient(app) as client:
        org_id = client.post("/api/v1/organizations", json={"name": "Human Gate Co"}).json()["id"]
        task_resp = client.post(
            f"/api/v1/organizations/{org_id}/tasks",
            json={
                "title": "发布对外公告",
                "risk_level": "medium",
                "requires_human_review": True,
                "acceptance_criteria": ["法务口径核对完成"],
            },
        )
        assert task_resp.status_code == 201, task_resp.text
        task_id = task_resp.json()["id"]

        assert asyncio.run(_drain_one_run()) is True
        assert asyncio.run(_drain_one_qa()) is None

        # Verify task stayed in review and deliverable is readable in review-context
        ctx = client.get(f"/api/v1/organizations/{org_id}/tasks/{task_id}/review-context")
        assert ctx.status_code == 200, ctx.text
        assert ctx.json()["status"] == "review"
        assert len(ctx.json()["deliverables"]) == 1
        assert ctx.json()["deliverables"][0]["content_markdown"]


def test_plan_regenerate_supersedes_old_proposal() -> None:
    """Natural-language plan regeneration replaces the pending proposal cleanly."""
    with TestClient(app) as client:
        org_id = client.post("/api/v1/organizations", json={"name": "Regen Co"}).json()["id"]
        launched = client.post(
            f"/api/v1/organizations/{org_id}/goals/launch",
            json={"title": "搭建客户反馈体系"},
        ).json()
        old_id = launched["proposal"]["id"]

        regen = client.post(
            f"/api/v1/organizations/{org_id}/plans/{old_id}/regenerate",
            json={"feedback": "把调研步骤再细化一点"},
        )
        assert regen.status_code == 201, regen.text
        new_plan = regen.json()
        assert new_plan["id"] != old_id
        assert new_plan["status"] == "pending_approval"

        plans = client.get(f"/api/v1/organizations/{org_id}/plans").json()
        old_row = next(p for p in plans if p["id"] == old_id)
        assert old_row["status"] == "rejected"
