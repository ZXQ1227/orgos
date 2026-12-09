"""Integration tests for background capability evolution pipeline and one-click skill enablement."""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from uuid import UUID

import pytest
from conftest import reset_test_schema
from fastapi.testclient import TestClient
from orgos_api.auto_qa_service import claim_next_auto_qa_task, process_task_auto_qa
from orgos_api.candidate_evaluation_service import (
    claim_candidate_evaluation,
    run_candidate_evaluation,
)
from orgos_api.candidate_evaluation_suite import (
    evaluate_candidate_payload,
)
from orgos_api.config import settings
from orgos_api.database import get_session_factory
from orgos_api.evolution_autopilot import (
    advance_ready_experiences_tick,
    auto_materialize_evaluation_report,
)
from orgos_api.execution_service import claim_next_run, execute_run
from orgos_api.experience_service import claim_extraction_job, process_extraction_job
from orgos_api.main import app
from sqlalchemy import create_engine
from sqlalchemy.engine import Engine


@pytest.fixture(autouse=True)
def clean_database(test_database_url: str, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setattr(
        settings,
        "api_access_token_secret",
        "orgos-test-evolution-autopilot-secret-32-bytes-minimum",
    )
    monkeypatch.setattr(settings, "llm_api_key", None)
    monkeypatch.setattr(settings, "llm_model", None)
    engine: Engine = create_engine(test_database_url)
    reset_test_schema(engine)
    yield
    engine.dispose()


def _fake_sandbox_passed(evaluation_context, payload: dict) -> dict:
    return evaluate_candidate_payload(payload)


def test_background_evolution_pipeline_and_one_click_enable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Done task -> auto extract -> auto assess -> auto candidate -> eval -> auto report -> 1-click enable."""
    from orgos_api import candidate_evaluation_service

    async def fake_eval(ctx, payload):
        return _fake_sandbox_passed(ctx, payload)

    monkeypatch.setattr(candidate_evaluation_service, "evaluate_in_sandbox", fake_eval)

    with TestClient(app) as client:
        # 1. Create org and create a low-risk task (default Candidate Policy bootstraps lazily on evolution)
        org_id = client.post("/api/v1/organizations", json={"name": "Evo Co"}).json()["id"]

        # 2. Create and auto-complete a low-risk task
        task_resp = client.post(
            f"/api/v1/organizations/{org_id}/tasks",
            json={
                "title": "梳理季度复盘模板",
                "description": "提炼可复用的季度复盘结构",
                "acceptance_criteria": ["包含复盘结构与核心指标"],
            },
        )
        assert task_resp.status_code == 201, task_resp.text

        async def run_pipeline() -> UUID | None:
            factory = get_session_factory()
            async with factory() as session:
                run = await claim_next_run(session, "w1")
            assert run is not None
            async with factory() as session:
                await execute_run(session, run.id, "w1")
            async with factory() as session:
                qa_target = await claim_next_auto_qa_task(session)
            assert qa_target is not None
            async with factory() as session:
                qa_res = await process_task_auto_qa(session, qa_target[0], qa_target[1])
            assert qa_res is not None and qa_res["outcome"] == "passed"

            # Experience worker extracts & advances to queued evaluation
            async with factory() as session:
                claim = await claim_extraction_job(session, "exp-w1")
            assert claim is not None
            async with factory() as session:
                await process_extraction_job(session, claim[0], "exp-w1", claim[1])
            async with factory() as session:
                advanced = await advance_ready_experiences_tick(session, limit=5)
            assert advanced >= 1

            # Evaluation worker runs sandbox eval & auto-materializes immutable report
            async with factory() as session:
                eval_claim = await claim_candidate_evaluation(session, "eval-w1")
            assert eval_claim is not None
            eval_id, gen = eval_claim
            await run_candidate_evaluation(factory, eval_id, "eval-w1", gen)
            async with factory() as session:
                report = await auto_materialize_evaluation_report(session, eval_id)
            assert report is not None
            return eval_id

        eval_id = asyncio.run(run_pipeline())
        assert eval_id is not None

        # 3. Verify summary and Operations Inbox surface the ready-to-enable skill
        summary = client.get(f"/api/v1/organizations/{org_id}/capabilities/summary").json()
        assert summary["counts"]["ready_to_enable"] == 1
        assert summary["counts"]["published_skills"] == 0
        cand_id = summary["ready_to_enable"][0]["candidate_id"]

        inbox = client.get(f"/api/v1/organizations/{org_id}/operations/inbox").json()
        assert any(
            item["kind"] == "skill_ready_to_enable" and item["reference_id"] == cand_id
            for item in inbox["items"]
        )

        # 4. Human clicks 1-click enable -> review + prepare + approve + publish completed
        enabled = client.post(
            f"/api/v1/organizations/{org_id}/skill-candidates/{cand_id}/one-click-enable",
            json={"channel": "stable"},
        )
        assert enabled.status_code == 200, enabled.text
        en_body = enabled.json()
        assert en_body["status"] == "published"
        assert en_body["channel"] == "stable"

        # 5. Summary now shows published skill, and Inbox item disappears
        summary_after = client.get(f"/api/v1/organizations/{org_id}/capabilities/summary").json()
        assert summary_after["counts"]["published_skills"] == 1
        assert summary_after["counts"]["ready_to_enable"] == 0

        inbox_after = client.get(f"/api/v1/organizations/{org_id}/operations/inbox").json()
        assert not any(item["kind"] == "skill_ready_to_enable" for item in inbox_after["items"])
