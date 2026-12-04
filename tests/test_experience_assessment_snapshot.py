from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from orgos_api.experience_assessment_snapshot import load_assessment_snapshot
from orgos_api.experience_extractor import _canonical_hash
from orgos_api.experience_fingerprint import occurrence_observation_hash


def _context():
    org_id, exp_id, agent_id, run_id = uuid4(), uuid4(), uuid4(), uuid4()
    observation = {
        "outcome": "completed", "attempt_count": 1, "retry_event_count": 0,
        "failed_tool_event_count": 0, "tool_codes": ["search"], "tool_code_count": 1,
        "tool_codes_truncated": False, "event_types": ["run.completed"],
        "event_type_count": 1, "event_types_truncated": False,
    }
    occurrence = SimpleNamespace(
        id=uuid4(), organization_id=org_id, experience_id=exp_id,
        source_agent_id=agent_id, source_run_id=run_id, fingerprint_version=2,
        observation_schema_version=1, observation_json=observation,
        observation_hash=occurrence_observation_hash(observation, schema_version=1),
    )
    run = SimpleNamespace(
        id=run_id, organization_id=org_id, agent_id=agent_id,
        status="completed", attempt_count=1, action_hash="a" * 64,
    )
    evidence = SimpleNamespace(
        id=uuid4(), organization_id=org_id, experience_id=exp_id,
        occurrence_id=occurrence.id, source_type="agent_run", source_id=run_id,
        source_event_type=None,
        source_hash=_canonical_hash({
            "run_id": str(run_id), "status": run.status,
            "attempt_count": run.attempt_count, "action_hash": run.action_hash,
        }),
    )
    item = SimpleNamespace(
        id=exp_id, organization_id=org_id, source_agent_id=agent_id,
        version=4, content_hash="b" * 64, details_json={"outcome": "completed"},
    )
    return item, occurrence, run, evidence


class _Rows:
    def __init__(self, rows):
        self.rows = rows

    def all(self):
        return list(self.rows)


@pytest.mark.asyncio
async def test_loader_verifies_source_rows_and_returns_trusted_status():
    item, occurrence, run, evidence = _context()
    session = SimpleNamespace(scalars=AsyncMock(side_effect=[
        _Rows([occurrence]), _Rows([evidence]), _Rows([run]),
    ]))
    snapshot = await load_assessment_snapshot(session, item)
    assert snapshot["experience_version"] == 4
    assert snapshot["expected_outcome"] == "completed"
    assert snapshot["occurrences"][0]["id"] == str(occurrence.id)
    assert snapshot["evidence"][0]["verification_status"] == "verified"
    assert session.scalars.await_count == 3


@pytest.mark.asyncio
async def test_loader_marks_missing_source_as_mismatch():
    item, occurrence, run, evidence = _context()
    session = SimpleNamespace(scalars=AsyncMock(side_effect=[
        _Rows([occurrence]), _Rows([evidence]), _Rows([]),
    ]))
    snapshot = await load_assessment_snapshot(session, item)
    assert snapshot["evidence"][0]["verification_status"] == "mismatch"


@pytest.mark.asyncio
async def test_loader_rejects_empty_occurrence_set():
    item, occurrence, run, evidence = _context()
    session = SimpleNamespace(scalars=AsyncMock(return_value=_Rows([])))
    with pytest.raises(ValueError, match="empty or exceeds"):
        await load_assessment_snapshot(session, item)


@pytest.mark.asyncio
async def test_loader_rejects_legacy_occurrence_without_hash():
    item, occurrence, run, evidence = _context()
    occurrence.observation_schema_version = 0
    occurrence.observation_hash = None
    session = SimpleNamespace(scalars=AsyncMock(side_effect=[
        _Rows([occurrence]), _Rows([evidence]), _Rows([run]),
    ]))
    with pytest.raises(ValueError, match="Legacy occurrence"):
        await load_assessment_snapshot(session, item)


@pytest.mark.asyncio
async def test_loader_fails_closed_for_unsupported_tool_call_reference():
    item, occurrence, run, evidence = _context()
    evidence.source_type = "agent_tool_call"
    session = SimpleNamespace(scalars=AsyncMock(side_effect=[
        _Rows([occurrence]), _Rows([evidence]), _Rows([run]),
    ]))
    snapshot = await load_assessment_snapshot(session, item)
    assert snapshot["evidence"][0]["verification_status"] == "mismatch"


@pytest.mark.asyncio
async def test_loader_uses_bounded_queries_for_occurrences_and_evidence():
    item, occurrence, run, evidence = _context()
    session = SimpleNamespace(scalars=AsyncMock(side_effect=[
        _Rows([occurrence]), _Rows([evidence]), _Rows([run]),
    ]))
    await load_assessment_snapshot(session, item)
    statements = [call.args[0] for call in session.scalars.await_args_list]
    assert len(statements) == 3
    assert "LIMIT" in str(statements[0]).upper()
    assert "LIMIT" in str(statements[1]).upper()
