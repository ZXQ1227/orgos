from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from orgos_api.skill_release_governance_models import SkillReleaseLifecycleEvent
from orgos_api.skill_release_governance_service import (
    create_release_grant,
    deprecate_skill_release,
    revoke_skill_release,
)
from orgos_api.skill_release_schemas import SkillReleaseGrantCreate, SkillReleaseLifecycleCommand


class ScalarRows:
    def __init__(self, rows):
        self.rows = rows

    def all(self):
        return self.rows

    def first(self):
        return self.rows[0] if self.rows else None


def _release_fixture():
    return SimpleNamespace(
        id=uuid4(),
        skill_id=uuid4(),
        package_hash="a" * 64,
        prepared_by_issuer="orgos",
        prepared_by_subject_id="release-preparer",
        review_id=uuid4(),
    )


def _approval_fixture():
    return SimpleNamespace(
        consumed_at=None,
        consumed_by_issuer=None,
        consumed_by_subject_id=None,
        invalidated_at=None,
        invalidated_by_issuer=None,
        invalidated_by_subject_id=None,
        invalidation_reason=None,
        id=uuid4(),
    )


def _grant_fixture(permission):
    return SimpleNamespace(
        id=uuid4(),
        permission=permission,
        status="active",
        revoked_at=None,
        revoked_by_issuer=None,
        revoked_by_subject_id=None,
    )


@pytest.mark.asyncio
async def test_deprecation_invalidates_pending_approvals_and_withdraws_publish_grants(
    monkeypatch,
):
    import orgos_api.skill_release_governance_service as service

    organization_id = uuid4()
    release = _release_fixture()
    approval = _approval_fixture()
    publish_grant = _grant_fixture("publish_skill_release")
    lifecycle_grant = _grant_fixture("manage_skill_release_lifecycle")
    session = SimpleNamespace(
        scalar=AsyncMock(return_value=None),
        scalars=AsyncMock(
            side_effect=[ScalarRows([approval]), ScalarRows([publish_grant])]
        ),
        add=MagicMock(),
        commit=AsyncMock(),
        refresh=AsyncMock(),
    )
    monkeypatch.setattr(service, "_human", lambda: ("orgos", "operator"))
    monkeypatch.setattr(service, "_require_release", AsyncMock(return_value=release))
    monkeypatch.setattr(service, "get_release_lifecycle_state", AsyncMock(return_value="published"))
    monkeypatch.setattr(service, "_require_grant", AsyncMock(return_value=lifecycle_grant))
    monkeypatch.setattr(service, "_require_independent_lifecycle_actor", AsyncMock())

    event, channels = await deprecate_skill_release(
        session,
        organization_id,
        release.id,
        SkillReleaseLifecycleCommand(
            expected_state="published",
            reason="A successor release replaces this version.",
            idempotency_key="deprecate-release-001",
        ),
    )

    assert event.event_type == "deprecated"
    assert event.to_state == "deprecated"
    assert channels == []
    assert approval.invalidated_at is not None
    assert approval.invalidated_by_issuer == "orgos"
    assert approval.invalidated_by_subject_id == "operator"
    assert "deprecated" in approval.invalidation_reason
    assert publish_grant.status == "revoked"
    assert publish_grant.revoked_by_subject_id == "operator"
    assert session.commit.await_count == 1
    assert any(
        isinstance(call.args[0], SkillReleaseLifecycleEvent)
        and call.args[0].event_type == "deprecated"
        for call in session.add.call_args_list
    )


@pytest.mark.asyncio
async def test_revocation_invalidates_approvals_revokes_all_grants_and_withdraws_channels(
    monkeypatch,
):
    import orgos_api.skill_release_governance_service as service

    organization_id = uuid4()
    release = _release_fixture()
    approval = _approval_fixture()
    publish_grant = _grant_fixture("publish_skill_release")
    lifecycle_grant = _grant_fixture("manage_skill_release_lifecycle")
    revoke_grant = _grant_fixture("revoke_skill_release")
    stable = SimpleNamespace(
        channel="stable", version=3, current_release_id=release.id, updated_at=None
    )
    beta = SimpleNamespace(
        channel="beta", version=7, current_release_id=release.id, updated_at=None
    )
    session = SimpleNamespace(
        scalar=AsyncMock(return_value=None),
        scalars=AsyncMock(
            side_effect=[
                ScalarRows([approval]),
                ScalarRows([publish_grant, lifecycle_grant, revoke_grant]),
                ScalarRows([stable, beta]),
            ]
        ),
        add=MagicMock(),
        flush=AsyncMock(),
        commit=AsyncMock(),
        refresh=AsyncMock(),
    )
    monkeypatch.setattr(service, "_human", lambda: ("orgos", "emergency-operator"))
    monkeypatch.setattr(service, "_require_release", AsyncMock(return_value=release))
    monkeypatch.setattr(service, "get_release_lifecycle_state", AsyncMock(return_value="deprecated"))
    monkeypatch.setattr(service, "_require_grant", AsyncMock(return_value=revoke_grant))
    monkeypatch.setattr(service, "_require_independent_lifecycle_actor", AsyncMock())

    event, channels = await revoke_skill_release(
        session,
        organization_id,
        release.id,
        SkillReleaseLifecycleCommand(
            expected_state="deprecated",
            reason="Integrity evidence requires immediate withdrawal.",
            idempotency_key="revoke-release-001",
        ),
    )

    assert event.event_type == "revoked"
    assert event.to_state == "revoked"
    assert channels == ["stable", "beta"]
    assert stable.current_release_id is None
    assert beta.current_release_id is None
    assert stable.version == 4
    assert beta.version == 8
    assert approval.invalidated_at is not None
    assert all(
        grant.status == "revoked"
        and grant.revoked_by_subject_id == "emergency-operator"
        for grant in (publish_grant, lifecycle_grant, revoke_grant)
    )
    assert session.flush.await_count == 1
    assert session.commit.await_count == 1
    channel_events = [
        call.args[0]
        for call in session.add.call_args_list
        if isinstance(call.args[0], SkillReleaseLifecycleEvent)
        and call.args[0].event_type == "revoked"
        and call.args[0].channel != "all"
    ]
    assert {item.channel for item in channel_events} == {"stable", "beta"}
    assert {item.resulting_channel_version for item in channel_events} == {4, 8}



@pytest.mark.asyncio
async def test_deprecated_release_can_still_receive_emergency_revocation_grant(monkeypatch):
    import orgos_api.skill_release_governance_service as service

    organization_id = uuid4()
    release = _release_fixture()
    session = SimpleNamespace(
        scalar=AsyncMock(side_effect=[None, None]),
        add=MagicMock(),
        commit=AsyncMock(),
        refresh=AsyncMock(),
    )
    monkeypatch.setattr(service, "_human", lambda: ("orgos", "governance-operator"))
    monkeypatch.setattr(service, "_require_release", AsyncMock(return_value=release))
    monkeypatch.setattr(service, "get_release_lifecycle_state", AsyncMock(return_value="deprecated"))

    grant = await create_release_grant(
        session,
        organization_id,
        release.id,
        SkillReleaseGrantCreate(
            permission="revoke_skill_release",
            grantee_subject_id="emergency-revoker",
            idempotency_key="grant-emergency-revoke-001",
        ),
    )

    assert grant.permission == "revoke_skill_release"
    assert grant.status == "active"
    assert session.commit.await_count == 1
