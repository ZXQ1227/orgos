from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest
from orgos_api.experience_extractor import (
    ALLOWED_EVENTS,
    TERMINAL_RUN_OUTCOMES,
    _canonical_hash,
    sanitize_event_payload,
)


def test_extractor_allowlist_matches_persisted_run_event_names() -> None:
    assert {
        "run.created",
        "run.approved",
        "run.rejected",
        "run.cancelled",
        "run.cancel_requested",
        "run.delegation_revoked",
        "run.claimed",
        "run.completed",
        "run.failed",
        "run.retry_scheduled",
        "run.governance_deferred",
        "run.capacity_deferred",
        "run.waiting_for_tool",
        "run.resumed_after_tool",
        "tool.call_created",
        "tool.call_linked",
        "tool.call_approved",
        "tool.call_rejected",
        "tool.call_cancelled",
        "tool.call_completed",
        "tool.call_failed",
        "tool.call_unknown_outcome",
        "tool.call_requeued",
    }.issubset(ALLOWED_EVENTS)
    assert TERMINAL_RUN_OUTCOMES == {"completed", "failed", "cancelled", "rejected"}
    assert "provider.message" not in ALLOWED_EVENTS
    assert "provider.started" not in ALLOWED_EVENTS
    assert "provider.turn" not in ALLOWED_EVENTS
    assert "provider.tool_result" not in ALLOWED_EVENTS


def test_sanitizer_keeps_only_short_scalar_metadata() -> None:
    sanitized = sanitize_event_payload({
        "tool_code": "http.fetch",
        "input_hash": "a" * 64,
        "error_code": "timeout",
        "requires_approval": True,
        "approval_required": True,
        "tool_version": "v1",
        "attempt": 2,
        "provider_message": "private prompt and response",
        "tool_input": {"secret": "must not persist"},
        "oversized": "x" * 201,
        "nested": ["not", "allowed"],
        "non_finite": float("nan"),
    })

    assert sanitized == {
        "tool_code": "http.fetch",
        "input_hash": "a" * 64,
        "error_code": "timeout",
        "requires_approval": True,
        "approval_required": True,
        "tool_version": "v1",
        "attempt": 2,
    }


def test_canonical_hash_is_stable_and_rejects_non_finite_numbers() -> None:
    assert _canonical_hash({"b": 2, "a": 1}) == _canonical_hash({"a": 1, "b": 2})
    try:
        _canonical_hash({"confidence": float("nan")})
    except ValueError:
        pass
    else:
        raise AssertionError("non-finite numbers must not enter evidence hashes")


def test_sanitizer_handles_non_object_payload() -> None:
    assert sanitize_event_payload(None) == {}
    assert sanitize_event_payload(["unexpected"]) == {}


@pytest.mark.asyncio
@pytest.mark.parametrize("outcome", sorted(TERMINAL_RUN_OUTCOMES))
async def test_extractor_builds_experience_for_each_terminal_run_outcome(outcome: str) -> None:
    from orgos_api.experience_extractor import extract_experiences

    event = SimpleNamespace(
        id=uuid4(),
        event_type="tool.call_unknown_outcome",
        occurred_at=None,
        payload={
            "tool_code": "http.fetch",
            "output_hash": "b" * 64,
            "provider_message": "must never enter experience details",
        },
    )
    session = Mock()
    session.scalars = AsyncMock(side_effect=[
        Mock(all=Mock(return_value=[event])),
        Mock(all=Mock(return_value=[])),
    ])
    run = SimpleNamespace(
        id=uuid4(),
        organization_id=uuid4(),
        status=outcome,
        attempt_count=1,
        action_hash="c" * 64,
    )
    job = SimpleNamespace(
        organization_id=run.organization_id,
        owner_issuer="orgos",
        owner_subject_id="user:test",
        source_agent_id=uuid4(),
    )

    records = await extract_experiences(session, run, job)

    assert records[0]["details_json"]["outcome"] == outcome
    assert "provider_message" not in records[0]["details_json"]
    assert records[0]["evidence"][1]["source_hash"]
    if outcome == "cancelled":
        assert records[0]["title"] == "Execution Pattern: cancelled"


@pytest.mark.asyncio
async def test_v2_fingerprint_ignores_run_specific_observation_counters_and_event_sequence() -> None:
    from orgos_api.experience_extractor import extract_experiences

    async def extract(attempt_count: int, events: list[object]) -> list[dict]:
        session = Mock()
        session.scalars = AsyncMock(side_effect=[
            Mock(all=Mock(return_value=events)),
            Mock(all=Mock(return_value=[])),
        ])
        run = SimpleNamespace(
            id=uuid4(),
            organization_id=uuid4(),
            status="completed",
            attempt_count=attempt_count,
            action_hash="c" * 64,
        )
        job = SimpleNamespace(
            organization_id=run.organization_id,
            owner_issuer="orgos",
            owner_subject_id="user:test",
            source_agent_id=uuid4(),
        )
        return await extract_experiences(session, run, job)

    common_event = SimpleNamespace(
        id=uuid4(),
        event_type="tool.call_completed",
        occurred_at=None,
        payload={"tool_code": "http.fetch", "output_hash": "d" * 64},
    )
    retry_event = SimpleNamespace(
        id=uuid4(),
        event_type="run.retry_scheduled",
        occurred_at=None,
        payload={"attempt": 2, "delay_seconds": 5},
    )

    first = await extract(1, [common_event])
    second = await extract(3, [common_event, retry_event])

    assert first[0]["fingerprint_version"] == 2
    assert first[0]["fingerprint"] == second[0]["fingerprint"]
    assert first[0]["pattern_json"] == second[0]["pattern_json"]
    assert first[0]["details_json"] != second[0]["details_json"]
    assert first[0]["content_hash"] == second[0]["content_hash"]
