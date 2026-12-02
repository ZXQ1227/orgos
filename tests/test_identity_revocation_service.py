import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest
from fastapi import HTTPException
from orgos_api.identity_revocation import (
    assert_identity_active,
    identifier_digest,
    lock_identity_subject,
    revoke_identity,
)
from orgos_api.models import IdentitySubjectLock, Organization
from sqlalchemy import create_engine


@pytest.mark.asyncio
async def test_active_identity_passes_when_no_revocation_exists():
    session = Mock()
    session.get_bind = Mock(return_value=SimpleNamespace(dialect=SimpleNamespace(name="sqlite")))
    session.execute = AsyncMock()
    session.scalar = AsyncMock(side_effect=[object(), None])
    actor = {
        "iss": "orgos",
        "sub": "user-1",
        "actor_type": "human",
        "sid": "session-1",
        "jti": "token-1",
    }
    await assert_identity_active(actor, session, uuid4())
    assert session.scalar.await_count == 2


@pytest.mark.asyncio
async def test_revoked_identity_is_rejected():
    session = Mock()
    session.get_bind = Mock(return_value=SimpleNamespace(dialect=SimpleNamespace(name="sqlite")))
    session.execute = AsyncMock()
    session.scalar = AsyncMock(side_effect=[object(), uuid4()])
    actor = {"iss": "orgos", "sub": "user-1", "actor_type": "human"}
    with pytest.raises(HTTPException) as exc:
        await assert_identity_active(actor, session)
    assert exc.value.status_code == 401


@pytest.mark.asyncio
async def test_service_principal_revocation_is_checked():
    session = Mock()
    session.get_bind = Mock(return_value=SimpleNamespace(dialect=SimpleNamespace(name="sqlite")))
    session.execute = AsyncMock()
    session.scalar = AsyncMock(side_effect=[object(), uuid4()])
    actor = {"iss": "orgos", "sub": "sp-1", "actor_type": "service"}
    with pytest.raises(HTTPException):
        await assert_identity_active(actor, session)


@pytest.mark.asyncio
async def test_revocation_request_creates_hashed_identifier():
    session = Mock()
    session.get_bind = Mock(return_value=SimpleNamespace(dialect=SimpleNamespace(name="sqlite")))
    session.execute = AsyncMock()
    lock_row = SimpleNamespace(generation=0)
    session.scalar = AsyncMock(side_effect=[lock_row, None])
    session.add = Mock()
    session.flush = AsyncMock()
    organization_id = uuid4()
    record = await revoke_identity(
        session,
        revocation_type="token",
        issuer="orgos",
        subject_id="user-1",
        identifier="jti-123",
        organization_id=organization_id,
        request_key="revoke-request-123",
        actor_type="human",
        actor_id="admin-1",
        reason="Credential compromised",
    )
    session.add.assert_called_once_with(record)
    session.flush.assert_awaited_once()
    assert record.identifier_hash == identifier_digest("jti-123")
    assert len(record.identifier_hash) == 64
    assert record.organization_id == organization_id
    assert lock_row.generation == 1


def test_identifier_digest_is_deterministic_sha256():
    digest = identifier_digest("opaque-id")
    assert digest == identifier_digest("opaque-id")
    assert len(digest) == 64



@pytest.mark.asyncio
async def test_subject_lock_blocks_revocation_until_authorized_work_commits(
    test_database_url: str,
):
    engine = create_engine(test_database_url)
    IdentitySubjectLock.__table__.create(engine, checkfirst=True)
    engine.dispose()

    from orgos_api.database import get_session_factory

    factory = get_session_factory()
    subject_id = f"lock-test-{uuid4()}"
    first = factory()
    second = factory()
    acquired = asyncio.Event()
    started = asyncio.Event()

    async def exclusive_lock():
        started.set()
        await lock_identity_subject(
            second, "orgos", subject_id, exclusive=True
        )
        acquired.set()

    try:
        await lock_identity_subject(first, "orgos", subject_id, exclusive=False)
        task = asyncio.create_task(exclusive_lock())
        await started.wait()
        with pytest.raises(TimeoutError):
            await asyncio.wait_for(acquired.wait(), timeout=0.1)
        await first.commit()
        await asyncio.wait_for(acquired.wait(), timeout=2)
        await task
    finally:
        await first.rollback()
        await second.rollback()
        await first.close()
        await second.close()



@pytest.mark.asyncio
async def test_postgres_revocation_serializes_with_inflight_authorization(
    test_database_url: str,
) -> None:
    engine = create_engine(test_database_url)
    Organization.__table__.create(engine, checkfirst=True)
    IdentitySubjectLock.__table__.create(engine, checkfirst=True)
    from orgos_api.models import IdentityRevocation

    IdentityRevocation.__table__.create(engine, checkfirst=True)
    engine.dispose()

    from orgos_api.database import get_session_factory

    factory = get_session_factory()
    subject = f"revocation-race-{uuid4()}"
    reader = factory()
    revoker = factory()
    started = asyncio.Event()
    acquired = asyncio.Event()

    async def revoke() -> None:
        started.set()
        await revoke_identity(
            revoker,
            revocation_type="subject",
            issuer="orgos",
            subject_id=subject,
            identifier=None,
            organization_id=None,
            request_key=f"race-revoke-{uuid4()}",
            actor_type="human",
            actor_id="security-test",
            reason="PostgreSQL serialization test",
        )
        acquired.set()

    try:
        # This shared row lock represents an authorization check at the execution
        # boundary. Revocation must not commit ahead of already-authorized work.
        await lock_identity_subject(reader, "orgos", subject, exclusive=False)
        task = asyncio.create_task(revoke())
        await started.wait()
        with pytest.raises(TimeoutError):
            await asyncio.wait_for(acquired.wait(), timeout=0.15)

        await reader.commit()
        await asyncio.wait_for(acquired.wait(), timeout=2)
        await revoker.commit()
        await task

        async with factory() as verifier:
            with pytest.raises(HTTPException) as exc:
                await assert_identity_active(
                    {
                        "iss": "orgos",
                        "sub": subject,
                        "actor_type": "human",
                    },
                    verifier,
                )
            assert exc.value.status_code == 401
    finally:
        await reader.rollback()
        await revoker.rollback()
        await reader.close()
        await revoker.close()


@pytest.mark.asyncio
async def test_postgres_authorization_waiting_behind_revocation_fails_closed(
    test_database_url: str,
) -> None:
    engine = create_engine(test_database_url)
    IdentitySubjectLock.__table__.create(engine, checkfirst=True)
    from orgos_api.models import IdentityRevocation

    IdentityRevocation.__table__.create(engine, checkfirst=True)
    engine.dispose()

    from orgos_api.database import get_session_factory

    factory = get_session_factory()
    subject = f"revocation-first-{uuid4()}"
    revoker = factory()
    reader = factory()
    started = asyncio.Event()
    completed = asyncio.Event()
    outcomes: list[str] = []

    async def authorize() -> None:
        started.set()
        try:
            await assert_identity_active(
                {
                    "iss": "orgos",
                    "sub": subject,
                    "actor_type": "human",
                },
                reader,
            )
            outcomes.append("authorized")
        except HTTPException as exc:
            outcomes.append(f"denied:{exc.status_code}")
        finally:
            completed.set()

    try:
        await revoke_identity(
            revoker,
            revocation_type="subject",
            issuer="orgos",
            subject_id=subject,
            identifier=None,
            organization_id=None,
            request_key=f"race-revoke-{uuid4()}",
            actor_type="human",
            actor_id="security-test",
            reason="PostgreSQL serialization test",
        )
        task = asyncio.create_task(authorize())
        await started.wait()
        with pytest.raises(TimeoutError):
            await asyncio.wait_for(completed.wait(), timeout=0.15)

        await revoker.commit()
        await asyncio.wait_for(completed.wait(), timeout=2)
        await task
        assert outcomes == ["denied:401"]
    finally:
        await reader.rollback()
        await revoker.rollback()
        await reader.close()
        await revoker.close()
