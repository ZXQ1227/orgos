from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from orgos_api.experience_extractor import _canonical_hash
from orgos_api.experience_routes import _verify_evidence_reference


@pytest.mark.asyncio
async def test_run_evidence_reference_verifies_current_source_hash() -> None:
    run_id = uuid4()
    item = SimpleNamespace(
        source_run_id=run_id,
        organization_id=uuid4(),
        source_agent_id=uuid4(),
    )
    source = SimpleNamespace(
        id=run_id,
        status="completed",
        attempt_count=2,
        action_hash="a" * 64,
    )
    evidence = SimpleNamespace(
        source_type="agent_run",
        source_id=run_id,
        source_event_type=None,
        source_hash=_canonical_hash({
            "run_id": str(run_id),
            "status": source.status,
            "attempt_count": source.attempt_count,
            "action_hash": source.action_hash,
        }),
    )
    session = SimpleNamespace(scalar=AsyncMock(return_value=source))

    assert await _verify_evidence_reference(session, item, evidence) is True

    source.status = "failed"
    assert await _verify_evidence_reference(session, item, evidence) is False


@pytest.mark.asyncio
async def test_event_evidence_reference_verifies_hash_and_event_type() -> None:
    run_id, event_id = uuid4(), uuid4()
    item = SimpleNamespace(source_run_id=run_id, organization_id=uuid4())
    source = SimpleNamespace(
        id=event_id,
        event_type="tool.call_completed",
        occurred_at=datetime(2026, 12, 3, tzinfo=UTC),
        payload={"tool_code": "http.fetch", "output_hash": "b" * 64},
    )
    evidence = SimpleNamespace(
        source_type="agent_run_event",
        source_id=event_id,
        source_event_type=source.event_type,
        source_hash=_canonical_hash({
            "event_type": source.event_type,
            "occurred_at": source.occurred_at.isoformat(),
            "payload": source.payload,
        }),
    )
    session = SimpleNamespace(scalar=AsyncMock(return_value=source))

    assert await _verify_evidence_reference(session, item, evidence) is True

    source.payload["output_hash"] = "c" * 64
    assert await _verify_evidence_reference(session, item, evidence) is False


@pytest.mark.asyncio
async def test_deliverable_evidence_reference_verifies_content_hash() -> None:
    run_id, deliverable_id = uuid4(), uuid4()
    item = SimpleNamespace(source_run_id=run_id, organization_id=uuid4())
    source = SimpleNamespace(id=deliverable_id, content_hash="d" * 64)
    evidence = SimpleNamespace(
        source_type="agent_run_deliverable",
        source_id=deliverable_id,
        source_event_type="deliverable.reference",
        source_hash="d" * 64,
    )
    session = SimpleNamespace(scalar=AsyncMock(return_value=source))

    assert await _verify_evidence_reference(session, item, evidence) is True

    source.content_hash = "e" * 64
    assert await _verify_evidence_reference(session, item, evidence) is False


@pytest.mark.asyncio
async def test_unknown_evidence_source_type_fails_closed() -> None:
    item = SimpleNamespace(source_run_id=uuid4(), organization_id=uuid4())
    evidence = SimpleNamespace(
        source_type="provider_message",
        source_id=uuid4(),
        source_event_type="provider.message",
        source_hash="f" * 64,
    )
    session = SimpleNamespace(scalar=AsyncMock())

    assert await _verify_evidence_reference(session, item, evidence) is False
    session.scalar.assert_not_awaited()


@pytest.mark.asyncio
async def test_missing_evidence_source_fails_closed() -> None:
    run_id = uuid4()
    item = SimpleNamespace(
        source_run_id=run_id,
        organization_id=uuid4(),
        source_agent_id=uuid4(),
    )
    evidence = SimpleNamespace(
        source_type="agent_run",
        source_id=run_id,
        source_event_type=None,
        source_hash="0" * 64,
    )
    session = SimpleNamespace(scalar=AsyncMock(return_value=None))

    assert await _verify_evidence_reference(session, item, evidence) is False
