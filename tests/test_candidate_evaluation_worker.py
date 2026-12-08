from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest


class FakeSession:
    def __init__(self, value):
        self.value = value
        self.scalar = AsyncMock(return_value=value)
        self.commit = AsyncMock()
        self.rollback = AsyncMock()
        self.add = lambda item: None


class FakeFactory:
    def __init__(self, session):
        self.session = session

    def __call__(self):
        return self

    async def __aenter__(self):
        return self.session

    async def __aexit__(self, exc_type, exc, tb):
        return False


def _expired_evaluation(attempt_count=1, max_attempts=3):
    return SimpleNamespace(
        id=__import__("uuid").uuid4(),
        organization_id=__import__("uuid").uuid4(),
        candidate_id=__import__("uuid").uuid4(),
        candidate_revision=1,
        candidate_content_hash="a" * 64,
        suite_version="candidate-contract-v1",
        suite_hash="b" * 64,
        status="running",
        attempt_count=attempt_count,
        max_attempts=max_attempts,
        lease_owner="worker-old",
        lease_generation=7,
        lease_expires_at=datetime.now(UTC) - timedelta(seconds=2),
        next_attempt_at=None,
        started_at=datetime.now(UTC) - timedelta(seconds=10),
        created_at=datetime.now(UTC) - timedelta(seconds=10),
        result_json=None,
        result_hash=None,
        completed_at=None,
    )


@pytest.mark.asyncio
async def test_expired_evaluation_lease_is_reclaimed_with_new_fencing_generation():
    from orgos_api.candidate_evaluation_service import claim_candidate_evaluation

    evaluation = _expired_evaluation()
    session = FakeSession(evaluation)
    claimed = await claim_candidate_evaluation(session, "worker-new")

    assert claimed == (evaluation.id, 8)
    assert evaluation.status == "running"
    assert evaluation.lease_owner == "worker-new"
    assert evaluation.lease_generation == 8
    assert evaluation.attempt_count == 2
    assert evaluation.lease_expires_at > datetime.now(UTC)
    session.commit.assert_awaited_once()


@pytest.mark.asyncio
async def test_stale_worker_generation_is_fenced_out_before_result_commit():
    from orgos_api.candidate_evaluation_service import _lease_owned

    session = FakeSession(None)
    result = await _lease_owned(
        session,
        __import__("uuid").uuid4(),
        "worker-old",
        7,
    )
    assert result is None
    session.scalar.assert_awaited_once()
    session.commit.assert_not_awaited()


@pytest.mark.asyncio
async def test_exhausted_crash_recovery_becomes_inconclusive_with_audit():
    from orgos_api.candidate_evaluation_service import claim_candidate_evaluation
    from orgos_api.models import AuditEvent

    evaluation = _expired_evaluation(attempt_count=3, max_attempts=3)
    added = []
    session = FakeSession(evaluation)
    session.add = added.append

    claimed = await claim_candidate_evaluation(session, "worker-recovery")

    assert claimed is None
    assert evaluation.status == "inconclusive"
    assert evaluation.result_json["reason_code"] == "attempt_limit_exhausted"
    assert evaluation.result_hash
    assert evaluation.completed_at is not None
    assert evaluation.lease_owner is None
    assert evaluation.lease_expires_at is None
    assert any(
        isinstance(item, AuditEvent)
        and item.action == "skill_candidate.evaluation_inconclusive"
        for item in added
    )
    session.commit.assert_awaited_once()


@pytest.mark.asyncio
async def test_sandbox_failure_schedules_bounded_retry():
    from orgos_api.candidate_evaluation_service import _retry_or_finish

    evaluation = _expired_evaluation(attempt_count=2, max_attempts=3)
    evaluation.lease_expires_at = datetime.now(UTC) + timedelta(seconds=30)
    session = FakeSession(evaluation)
    factory = FakeFactory(session)

    await _retry_or_finish(
        factory,
        evaluation.id,
        "worker-new",
        evaluation.lease_generation,
        "sandbox_unavailable",
    )

    assert evaluation.status == "retry_wait"
    assert evaluation.lease_owner is None
    assert evaluation.lease_expires_at is None
    assert evaluation.next_attempt_at > datetime.now(UTC)
    session.commit.assert_awaited_once()


@pytest.mark.asyncio
async def test_sandbox_failure_after_final_attempt_is_inconclusive():
    from orgos_api.candidate_evaluation_service import _retry_or_finish
    from orgos_api.models import AuditEvent

    evaluation = _expired_evaluation(attempt_count=3, max_attempts=3)
    evaluation.lease_expires_at = datetime.now(UTC) + timedelta(seconds=30)
    added = []
    session = FakeSession(evaluation)
    session.add = added.append

    await _retry_or_finish(
        FakeFactory(session),
        evaluation.id,
        "worker-final",
        evaluation.lease_generation,
        "sandbox_unavailable",
    )

    assert evaluation.status == "inconclusive"
    assert evaluation.result_json["reason_code"] == "sandbox_unavailable"
    assert evaluation.result_hash
    assert evaluation.completed_at is not None
    assert evaluation.lease_owner is None
    assert any(
        isinstance(item, AuditEvent)
        and item.action == "skill_candidate.evaluation_inconclusive"
        for item in added
    )
    session.commit.assert_awaited_once()
