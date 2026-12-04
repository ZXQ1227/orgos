from datetime import UTC, datetime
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
async def test_loader_marks_missing_source_as_incomplete_evidence():
    item, occurrence, _, evidence = _context()
    session = SimpleNamespace(scalars=AsyncMock(side_effect=[
        _Rows([occurrence]), _Rows([evidence]), _Rows([]),
    ]))
    snapshot = await load_assessment_snapshot(session, item)
    assert snapshot["evidence"][0]["verification_status"] == "missing"


@pytest.mark.asyncio
async def test_loader_rejects_empty_occurrence_set():
    item, _, _, _ = _context()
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


@pytest.mark.asyncio
async def test_loader_verifies_run_event_evidence_in_batch():
    item, occurrence, run, evidence = _context()
    event = SimpleNamespace(
        id=uuid4(), organization_id=item.organization_id, run_id=run.id,
        event_type="run.completed", occurred_at=datetime(2026, 12, 3, tzinfo=UTC),
        payload={"status": "completed"},
    )
    evidence.source_type = "agent_run_event"
    evidence.source_id = event.id
    evidence.source_event_type = event.event_type
    evidence.source_hash = _canonical_hash({
        "event_type": event.event_type,
        "occurred_at": event.occurred_at.isoformat(),
        "payload": event.payload,
    })
    session = SimpleNamespace(scalars=AsyncMock(side_effect=[
        _Rows([occurrence]), _Rows([evidence]), _Rows([run]), _Rows([event]),
    ]))
    snapshot = await load_assessment_snapshot(session, item)
    assert snapshot["evidence"][0]["verification_status"] == "verified"


@pytest.mark.asyncio
async def test_loader_detects_changed_run_event_payload():
    item, occurrence, run, evidence = _context()
    event = SimpleNamespace(
        id=uuid4(), organization_id=item.organization_id, run_id=run.id,
        event_type="run.completed", occurred_at=datetime(2026, 12, 3, tzinfo=UTC),
        payload={"status": "failed"},
    )
    evidence.source_type = "agent_run_event"
    evidence.source_id = event.id
    evidence.source_event_type = event.event_type
    evidence.source_hash = _canonical_hash({
        "event_type": event.event_type,
        "occurred_at": event.occurred_at.isoformat(),
        "payload": {"status": "completed"},
    })
    session = SimpleNamespace(scalars=AsyncMock(side_effect=[
        _Rows([occurrence]), _Rows([evidence]), _Rows([run]), _Rows([event]),
    ]))
    snapshot = await load_assessment_snapshot(session, item)
    assert snapshot["evidence"][0]["verification_status"] == "mismatch"


@pytest.mark.asyncio
async def test_loader_verifies_deliverable_content_hash():
    item, occurrence, run, evidence = _context()
    deliverable = SimpleNamespace(
        id=uuid4(), organization_id=item.organization_id,
        run_id=run.id, content_hash="d" * 64,
    )
    evidence.source_type = "agent_run_deliverable"
    evidence.source_id = deliverable.id
    evidence.source_event_type = "deliverable.reference"
    evidence.source_hash = deliverable.content_hash
    session = SimpleNamespace(scalars=AsyncMock(side_effect=[
        _Rows([occurrence]), _Rows([evidence]), _Rows([run]), _Rows([deliverable]),
    ]))
    snapshot = await load_assessment_snapshot(session, item)
    assert snapshot["evidence"][0]["verification_status"] == "verified"


@pytest.mark.asyncio
async def test_loader_rejects_occurrence_limit_plus_one():
    item, occurrence, _, _ = _context()
    session = SimpleNamespace(scalars=AsyncMock(return_value=_Rows([occurrence] * 501)))
    with pytest.raises(ValueError, match="exceeds the supported bound"):
        await load_assessment_snapshot(session, item)


@pytest.mark.asyncio
async def test_loader_rejects_evidence_limit_plus_one():
    item, occurrence, _, evidence = _context()
    session = SimpleNamespace(scalars=AsyncMock(side_effect=[
        _Rows([occurrence]), _Rows([evidence] * 2001),
    ]))
    with pytest.raises(ValueError, match="evidence count exceeds"):
        await load_assessment_snapshot(session, item)


@pytest.mark.asyncio
async def test_loader_marks_missing_run_event_as_missing_not_hash_mismatch():
    item, occurrence, run, evidence = _context()
    evidence.source_type = "agent_run_event"
    evidence.source_event_type = "run.completed"
    evidence.source_id = uuid4()
    session = SimpleNamespace(scalars=AsyncMock(side_effect=[
        _Rows([occurrence]), _Rows([evidence]), _Rows([run]), _Rows([]),
    ]))
    snapshot = await load_assessment_snapshot(session, item)
    assert snapshot["evidence"][0]["verification_status"] == "missing"
