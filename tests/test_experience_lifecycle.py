from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

from fastapi import HTTPException
import pytest

from orgos_api import HTTPException

from orgos_api.api_authorization import current_actor_context
from orgos_api.experience_service import archive_experience
from orgos_api.models import AuditEvent


def _experience(status="accepted", version=2):
    return SimpleNamespace(
        id=uuid4(),
        organization_id=uuid4(),
        owner_issuer="orgos",
        owner_subject_id="user:alice",
        source_agent_id=uuid4(),
        status=status,
        version=version,
        updated_at=None,
    )


def _session(item):
    session = Mock()
    session.scalar = AsyncMock(return_value=item)
    session.add = Mock()
    session.commit = AsyncMock()
    session.refresh = AsyncMock()
    return session


@pytest.mark.asyncio
async def test_archive_reviewed_experience_is_versioned_and_audited() -> None:
    item = _experience(status="accepted", version=2)
    session = _session(item)
    token = current_actor_context.set({
        "iss": "orgos",
        "sub": "user:alice",
        "actor_type": "human",
        "agent_ids": ["*"],
    })
    try:
        archived = await archive_experience(
            session, item.organization_id, item.id, "No longer relevant", 2
        )
    finally:
        current_actor_context.reset(token)

    assert archived.status == "archived"
    assert archived.version == 3
    assert archived.updated_at is not None
    session.commit.assert_awaited_once()
    audit = [
        call.args[0] for call in session.add.call_args_list
        if isinstance(call.args[0], AuditEvent)
    ]
    assert len(audit) == 1
    assert audit[0].action == "experience.archived"
    assert audit[0].payload == {
        "reason": "No longer relevant",
        "previous_status": "accepted",
        "version": 3,
    }


@pytest.mark.asyncio
async def test_archive_rejects_pending_review_experience() -> None:
    item = _experience(status="pending_review", version=1)
    session = _session(item)
    token = current_actor_context.set({
        "iss": "orgos",
        "sub": "user:alice",
        "actor_type": "human",
        "agent_ids": ["*"],
    })
    try:
        with pytest.raises(HTTPException) as error:
            await archive_experience(
                session, item.organization_id, item.id, "Skip review", 1
            )
        assert error.value.status_code == 409
    finally:
        current_actor_context.reset(token)

    session.commit.assert_not_awaited()
    session.add.assert_not_called()


@pytest.mark.asyncio
async def test_archive_rejects_stale_version() -> None:
    item = _experience(status="rejected", version=4)
    session = _session(item)
    token = current_actor_context.set({
        "iss": "orgos",
        "sub": "user:alice",
        "actor_type": "human",
        "agent_ids": ["*"],
    })
    try:
        with pytest.raises(HTTPException) as error:
            await archive_experience(
                session, item.organization_id, item.id, "Archive", 3
            )
        assert error.value.status_code == 409
    finally:
        current_actor_context.reset(token)

    session.commit.assert_not_awaited()
    session.add.assert_not_called()


@pytest.mark.asyncio
async def test_archive_rejects_blank_reason() -> None:
    item = _experience()
    session = _session(item)
    token = current_actor_context.set({
        "iss": "orgos",
        "sub": "user:alice",
        "actor_type": "human",
        "agent_ids": ["*"],
    })
    try:
        with pytest.raises(HTTPException) as error:
            await archive_experience(
                session, item.organization_id, item.id, "   ", 2
            )
        assert error.value.status_code == 422
    finally:
        current_actor_context.reset(token)

    session.scalar.assert_not_awaited()
    session.commit.assert_not_awaited()
