from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from fastapi import HTTPException
from orgos_api import experience_assessment_service as service


@pytest.mark.asyncio
async def test_assessment_persistence_uses_internal_score_and_system_provenance(monkeypatch):
    organization_id, experience_id = uuid4(), uuid4()
    experience = SimpleNamespace(
        id=experience_id, organization_id=organization_id,
        version=3, content_hash="a" * 64,
    )
    persisted = SimpleNamespace(id=uuid4(), score=80)
    snapshot = {
        "experience_version": 3, "content_hash": "a" * 64,
        "expected_outcome": "completed", "occurrences": [], "evidence": [],
    }
    result = {
        "experience_version": 3, "content_hash": "a" * 64,
        "occurrence_set_hash": "b" * 64, "assessment_schema_version": 1,
        "scoring_policy_version": "ce1-quality-v1", "assessment_type": "deterministic",
        "assessment_hash": "c" * 64, "score": 80,
        "dimension_scores_json": {"consistency": 100}, "signals_json": {},
        "evidence_snapshot_json": {}, "integrity_status": "verified",
    }
    monkeypatch.setattr(service, "load_assessment_snapshot", AsyncMock(return_value=snapshot))
    monkeypatch.setattr(service, "evaluate_experience_quality", lambda **kwargs: result)
    session = SimpleNamespace(
        scalar=AsyncMock(side_effect=[experience, persisted]),
        execute=AsyncMock(), commit=AsyncMock(),
    )
    actual = await service.create_or_get_experience_assessment(
        session, organization_id, experience
    )
    assert actual is persisted
    session.execute.assert_awaited_once()
    session.commit.assert_awaited_once()
    statement = session.execute.await_args.args[0]
    inserted_values = {
        column.name: bind.value for column, bind in statement._values.items()
    }
    assert inserted_values["assessed_by_id"] == "ce1-quality-engine"
    assert inserted_values["assessed_by_type"] == "system"
    assert inserted_values["score"] == 80


@pytest.mark.asyncio
async def test_assessment_rejects_stale_experience_version(monkeypatch):
    organization_id, experience_id = uuid4(), uuid4()
    stale = SimpleNamespace(
        id=experience_id, organization_id=organization_id,
        version=2, content_hash="a" * 64,
    )
    current = SimpleNamespace(version=3, content_hash="a" * 64)
    session = SimpleNamespace(scalar=AsyncMock(return_value=current), commit=AsyncMock())
    with pytest.raises(HTTPException) as exc:
        await service.create_or_get_experience_assessment(session, organization_id, stale)
    assert getattr(exc.value, "status_code", None) == 409
    lock_statement = session.scalar.await_args.args[0]
    assert lock_statement.get_execution_options().get("populate_existing") is True
    session.commit.assert_not_awaited()
