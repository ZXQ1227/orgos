from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from fastapi import HTTPException

from orgos_api.api_authorization import current_actor_context
from orgos_api.skill_release_service import prepare_skill_release, verify_skill_release_integrity


def test_release_integrity_verifier_rejects_modified_package_bytes():
    release = SimpleNamespace(
        package_bytes=b"not-a-zip",
        package_hash="0" * 64,
        manifest_json={},
        manifest_hash="0" * 64,
    )
    with pytest.raises(HTTPException) as error:
        verify_skill_release_integrity(release)
    assert error.value.status_code == 503


@pytest.mark.asyncio
async def test_release_preparation_rejects_agent_principal_before_database_access():
    actor_token = current_actor_context.set({
        "iss": "orgos",
        "sub": "agent:publisher",
        "actor_type": "agent",
    })
    session = SimpleNamespace(scalar=AsyncMock())
    try:
        with pytest.raises(HTTPException) as error:
            await prepare_skill_release(
                session,
                uuid4(),
                uuid4(),
                uuid4(),
                SimpleNamespace(
                    expected_revision=1,
                    expected_report_hash="a" * 64,
                    idempotency_key="release-prepare-1",
                ),
            )
        assert error.value.status_code == 403
        session.scalar.assert_not_awaited()
    finally:
        current_actor_context.reset(actor_token)
