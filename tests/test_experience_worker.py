"""Unit-level lease and fencing tests for the dedicated Experience worker."""
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

from orgos_api.models import AuditEvent\nfrom orgos_api.experience_service import (
    _finalize_job_failure_with_fencing,
    _finalize_job_with_fencing,
    claim_extraction_job,
    process_extraction_job,
)
from sqlalchemy.dialects import postgresql


def _job(**overrides):
    values = {
        "id": uuid4(),
        "organization_id": uuid4(),
        "source_run_id": uuid4(),
        "source_agent_id": uuid4(),
        "status": "queued",
        "attempt_count": 0,
        "max_attempts": 3,
        "lease_owner": None,
        "lease_generation": 0,
        "lease_expires_at": None,
        "next_attempt_at": datetime.now(UTC) - timedelta(seconds=1),
        "started_at": None,
        "completed_at": None,
        "error_code": None,
        "error_message": None,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def _session(job):
    session = Mock()
    session.scalar = AsyncMock(return_value=job)
    session.commit = AsyncMock()
    session.execute = AsyncMock()
    session.add = Mock()
    return session


async def test_claim_sets_owner_generation_and_expiring_lease() -> None:
    job = _job()
    session = _session(job)
    session.scalar = AsyncMock(side_effect=[job, datetime.now(UTC)])

    claim = await claim_extraction_job(session, "worker-a", lease_seconds=45)

    assert claim == (job.id, 1)
    assert job.status == "running"
    assert job.attempt_count == 1
    assert job.lease_owner == "worker-a"
    assert job.lease_generation == 1
    assert job.lease_expires_at > datetime.now(UTC)
    statement = session.scalar.await_args_list[0].args[0]
    sql = str(statement.compile(dialect=postgresql.dialect()))
    assert "FOR UPDATE SKIP LOCKED" in sql
    session.commit.assert_awaited_once()


async def test_expired_running_job_is_reclaimed_with_new_fencing_generation() -> None:
    job = _job(
        status="running",
        attempt_count=1,
        lease_owner="worker-old",
        lease_generation=7,
        lease_expires_at=datetime.now(UTC) - timedelta(seconds=1),
    )
    session = _session(job)
    session.scalar = AsyncMock(side_effect=[job, datetime.now(UTC)])

    claim = await claim_extraction_job(session, "worker-new")

    assert claim == (job.id, 8)
    assert job.lease_owner == "worker-new"
    assert job.attempt_count == 2


async def test_claim_marks_exhausted_job_failed_without_reissuing_lease() -> None:
    job = _job(attempt_count=3, lease_owner="worker-old", lease_generation=3)
    session = _session(job)
    session.scalar = AsyncMock(side_effect=[job, datetime.now(UTC)])
    result = Mock()
    result.scalar_one_or_none.return_value = job.id
    session.execute = AsyncMock(return_value=result)

    claim = await claim_extraction_job(session, "worker-new")

    assert claim is None
    statement = session.execute.await_args.args[0]
    sql = str(statement.compile(dialect=postgresql.dialect()))
    assert "attempt_count" in sql
    assert "max_attempts" in sql
    assert "clock_timestamp()" in sql.lower()
    assert "status" in sql
    audit_events = [
        call.args[0] for call in session.add.call_args_list
        if isinstance(call.args[0], AuditEvent)
    ]
    assert len(audit_events) == 1
    assert audit_events[0].action == "experience.extraction.failed"
    assert audit_events[0].payload["error_code"] == "max_attempts_exceeded"
    assert audit_events[0].payload["max_attempts"] == 3
    session.commit.assert_awaited_once()


async def test_stale_worker_cannot_process_reclaimed_job() -> None:
    job = _job(
        status="running",
        lease_owner="worker-new",
        lease_generation=9,
        lease_expires_at=datetime.now(UTC) + timedelta(seconds=30),
    )
    session = _session(job)

    processed = await process_extraction_job(session, job.id, "worker-old", 8)

    assert processed is False
    session.commit.assert_not_awaited()


async def test_finalize_uses_database_time_and_all_fencing_predicates() -> None:
    job = _job(status="running", lease_owner="worker-a", lease_generation=12)
    session = _session(job)
    result = Mock()
    result.scalar_one_or_none.return_value = job.id
    session.execute.return_value = result

    finalized = await _finalize_job_with_fencing(
        session, job, "worker-a", 12
    )

    assert finalized is True
    statement = session.execute.await_args.args[0]
    sql = str(statement.compile(dialect=postgresql.dialect()))
    assert "lease_owner" in sql
    assert "lease_generation" in sql
    assert "lease_expires_at" in sql
    assert "clock_timestamp()" in sql.lower()
    assert "lease_expires_at > now()" not in sql.lower()
    assert "status" in sql
    result.scalar_one_or_none.assert_called_once_with()


async def test_finalize_rejects_worker_when_fencing_update_matches_no_row() -> None:
    job = _job(status="running", lease_owner="worker-new", lease_generation=13)
    session = _session(job)
    result = Mock()
    result.scalar_one_or_none.return_value = None
    session.execute.return_value = result

    finalized = await _finalize_job_with_fencing(
        session, job, "worker-old", 12
    )

    assert finalized is False
    result.scalar_one_or_none.assert_called_once_with()


async def test_failure_transition_uses_same_live_lease_fencing() -> None:
    job = _job(status="running", lease_owner="worker-a", lease_generation=12)
    session = _session(job)
    result = Mock()
    result.scalar_one_or_none.return_value = job.id
    session.execute.return_value = result

    finalized = await _finalize_job_failure_with_fencing(
        session,
        job,
        "worker-a",
        12,
        status="queued",
        error_code="transient",
        error_message="TimeoutError",
        next_attempt_at=datetime.now(UTC) + timedelta(seconds=10),
    )

    assert finalized is True
    statement = session.execute.await_args.args[0]
    sql = str(statement.compile(dialect=postgresql.dialect()))
    assert "lease_owner" in sql
    assert "lease_generation" in sql
    assert "clock_timestamp()" in sql.lower()
    assert "status" in sql


async def test_stale_worker_cannot_fail_or_reschedule_reclaimed_job() -> None:
    job = _job(status="running", lease_owner="worker-new", lease_generation=13)
    session = _session(job)
    result = Mock()
    result.scalar_one_or_none.return_value = None
    session.execute.return_value = result

    finalized = await _finalize_job_failure_with_fencing(
        session,
        job,
        "worker-old",
        12,
        status="failed",
        error_code="stale",
        error_message="StaleWorker",
    )

    assert finalized is False
    result.scalar_one_or_none.assert_called_once_with()


async def test_exhausted_claim_does_not_emit_event_when_transition_loses_race() -> None:
    job = _job(attempt_count=3, lease_owner="worker-old", lease_generation=3)
    session = _session(job)
    session.scalar = AsyncMock(side_effect=[job, datetime.now(UTC)])
    session.rollback = AsyncMock()
    result = Mock()
    result.scalar_one_or_none.return_value = None
    session.execute.return_value = result

    claim = await claim_extraction_job(session, "worker-new")

    assert claim is None
    session.add.assert_not_called()
    session.commit.assert_not_awaited()
    session.rollback.assert_awaited_once()
