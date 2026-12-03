"""Unit-level lease and fencing tests for the dedicated Experience worker."""
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

from sqlalchemy.dialects import postgresql

from orgos_api.experience_service import claim_extraction_job, process_extraction_job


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
    session.add = Mock()
    return session


async def test_claim_sets_owner_generation_and_expiring_lease() -> None:
    job = _job()
    session = _session(job)

    claim = await claim_extraction_job(session, "worker-a", lease_seconds=45)

    assert claim == (job.id, 1)
    assert job.status == "running"
    assert job.attempt_count == 1
    assert job.lease_owner == "worker-a"
    assert job.lease_generation == 1
    assert job.lease_expires_at > datetime.now(UTC)
    statement = session.scalar.await_args.args[0]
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

    claim = await claim_extraction_job(session, "worker-new")

    assert claim == (job.id, 8)
    assert job.lease_owner == "worker-new"
    assert job.attempt_count == 2


async def test_claim_marks_exhausted_job_failed_without_reissuing_lease() -> None:
    job = _job(attempt_count=3, lease_owner="worker-old", lease_generation=3)
    session = _session(job)

    claim = await claim_extraction_job(session, "worker-new")

    assert claim is None
    assert job.status == "failed"
    assert job.error_code == "max_attempts_exceeded"
    assert job.lease_owner is None
    assert job.lease_expires_at is None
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
