from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

from fastapi import HTTPException
import pytest

from orgos_api.identity_revocation import (
    assert_identity_active,
    identifier_digest,
    revoke_identity,
)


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
    session.scalar.assert_awaited_once()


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
    session.scalar = AsyncMock(side_effect=[object(), None])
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


def test_identifier_digest_is_deterministic_sha256():
    digest = identifier_digest("opaque-id")
    assert digest == identifier_digest("opaque-id")
    assert len(digest) == 64
