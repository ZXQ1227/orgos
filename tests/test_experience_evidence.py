from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from orgos_api.experience_extractor import _canonical_hash
from orgos_api.experience_routes import _verify_evidence_reference


def _context():
    organization_id = uuid4()
    experience_id = uuid4()
    run_id = uuid4()
    agent_id = uuid4()
    item = SimpleNamespace(id=experience_id, organization_id=organization_id)
    occurrence = SimpleNamespace(
        id=uuid4(),
        organization_id=organization_id,
        experience_id=experience_id,
        source_run_id=run_id,
        source_agent_id=agent_id,
    )
    run = SimpleNamespace(
        id=run_id,
        organization_id=organization_id,
        agent_id=agent_id,
        status="completed",
        attempt_count=2,
        action_hash="a" * 64,
    )
    return item, occurrence, run


@pytest.mark.asyncio
async def test_run_evidence_reference_verifies_current_source_hash() -> None:
    item, occurrence, run = _context()
    evidence = SimpleNamespace(
        occurrence_id=occurrence.id,
        source_type="agent_run",
        source_id=run.id,
        source_event_type=None,
        source_hash=_canonical_hash({
            "run_id": str(run.id),
            "status": run.status,
            "attempt_count": run.attempt_count,
            "action_hash": run.action_hash,
        }),
    )
    session = SimpleNamespace(
        scalar=AsyncMock(side_effect=[occurrence, run, occurrence, run])
    )

    assert await _verify_evidence_reference(session, item, evidence) is True

    run.status = "failed"
    assert await _verify_evidence_reference(session, item, evidence) is False


@pytest.mark.asyncio
async def test_event_evidence_reference_is_scoped_to_occurrence_run() -> None:
    item, occurrence, run = _context()
    event = SimpleNamespace(
        id=uuid4(),
        event_type="tool.call_completed",
        occurred_at=datetime(2026, 12, 3, tzinfo=UTC),
        payload={"tool_code": "http.fetch", "output_hash": "b" * 64},
    )
    evidence = SimpleNamespace(
        occurrence_id=occurrence.id,
        source_type="agent_run_event",
        source_id=event.id,
        source_event_type=event.event_type,
        source_hash=_canonical_hash({
            "event_type": event.event_type,
            "occurred_at": event.occurred_at.isoformat(),
            "payload": event.payload,
        }),
    )
    session = SimpleNamespace(
        scalar=AsyncMock(side_effect=[
            occurrence, run, event, occurrence, run, event
        ])
    )

    assert await _verify_evidence_reference(session, item, evidence) is True

    event.payload["output_hash"] = "c" * 64
    assert await _verify_evidence_reference(session, item, evidence) is False


@pytest.mark.asyncio
async def test_deliverable_evidence_reference_uses_occurrence_run() -> None:
    item, occurrence, run = _context()
    deliverable = SimpleNamespace(id=uuid4(), content_hash="d" * 64)
    evidence = SimpleNamespace(
        occurrence_id=occurrence.id,
        source_type="agent_run_deliverable",
        source_id=deliverable.id,
        source_event_type="deliverable.reference",
        source_hash="d" * 64,
    )
    session = SimpleNamespace(
        scalar=AsyncMock(side_effect=[
            occurrence, run, deliverable, occurrence, run, deliverable
        ])
    )

    assert await _verify_evidence_reference(session, item, evidence) is True

    deliverable.content_hash = "e" * 64
    assert await _verify_evidence_reference(session, item, evidence) is False


@pytest.mark.parametrize("field", ["organization_id", "experience_id"])
@pytest.mark.asyncio
async def test_evidence_occurrence_must_belong_to_experience_and_organization(
    field: str,
) -> None:
    item, occurrence, _ = _context()
    evidence = SimpleNamespace(
        occurrence_id=occurrence.id,
        source_type="agent_run",
        source_id=occurrence.source_run_id,
        source_event_type=None,
        source_hash="0" * 64,
    )
    setattr(occurrence, field, uuid4())
    session = SimpleNamespace(scalar=AsyncMock(return_value=occurrence))

    assert await _verify_evidence_reference(session, item, evidence) is False
    session.scalar.assert_awaited_once()


@pytest.mark.asyncio
async def test_unknown_evidence_source_type_fails_closed_without_lookup() -> None:
    item, occurrence, _ = _context()
    evidence = SimpleNamespace(
        occurrence_id=occurrence.id,
        source_type="provider_message",
        source_id=uuid4(),
        source_event_type="provider.message",
        source_hash="f" * 64,
    )
    session = SimpleNamespace(scalar=AsyncMock())

    assert await _verify_evidence_reference(session, item, evidence) is False
    session.scalar.assert_not_awaited()


@pytest.mark.asyncio
async def test_missing_occurrence_fails_closed() -> None:
    item, occurrence, _ = _context()
    evidence = SimpleNamespace(
        occurrence_id=occurrence.id,
        source_type="agent_run",
        source_id=occurrence.source_run_id,
        source_event_type=None,
        source_hash="0" * 64,
    )
    session = SimpleNamespace(scalar=AsyncMock(return_value=None))

    assert await _verify_evidence_reference(session, item, evidence) is False
    session.scalar.assert_awaited_once()


@pytest.mark.asyncio
async def test_occurrence_run_agent_mismatch_fails_closed() -> None:
    item, occurrence, _ = _context()
    evidence = SimpleNamespace(
        occurrence_id=occurrence.id,
        source_type="agent_run",
        source_id=occurrence.source_run_id,
        source_event_type=None,
        source_hash="0" * 64,
    )
    session = SimpleNamespace(
        scalar=AsyncMock(side_effect=[occurrence, None])
    )

    assert await _verify_evidence_reference(session, item, evidence) is False
    assert session.scalar.await_count == 2
