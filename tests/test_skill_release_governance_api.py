import pytest
from pydantic import ValidationError

from orgos_api.main import app
from orgos_api.skill_release_governance_models import (
    SkillReleaseChannel,
    SkillReleaseGovernanceGrant,
    SkillReleaseLifecycleEvent,
    SkillReleasePublicationApproval,
)
from orgos_api.skill_release_schemas import (
    SkillReleaseApprovalCreate,
    SkillReleaseApprovalRead,
    SkillReleaseGrantCreate,
    SkillReleaseLifecycleCommand,
    SkillReleasePublish,
)


def test_governed_release_routes_are_registered_without_skill_execution_routes():
    paths = {route.path for route in app.routes}
    assert (
        "/api/v1/organizations/{organization_id}/skill-releases/{release_id}/governance/grants"
        in paths
    )
    assert (
        "/api/v1/organizations/{organization_id}/skill-releases/{release_id}/publication-approvals"
        in paths
    )
    assert "/api/v1/organizations/{organization_id}/skill-releases/{release_id}/publish" in paths
    assert "/api/v1/organizations/{organization_id}/skill-releases/{release_id}/deprecate" in paths
    assert "/api/v1/organizations/{organization_id}/skill-releases/{release_id}/revoke" in paths
    assert "/api/v1/organizations/{organization_id}/skill-releases/{release_id}/lifecycle" in paths
    assert not any("/skill-releases/{release_id}/execute" in path for path in paths)


def test_grant_contract_requires_named_human_and_idempotency_key():
    grant = SkillReleaseGrantCreate(
        permission="publish_skill_release",
        grantee_issuer="orgos",
        grantee_subject_id="user:publisher",
        idempotency_key="grant-publish-001",
    )
    assert grant.permission == "publish_skill_release"
    with pytest.raises(ValidationError):
        SkillReleaseGrantCreate(
            permission="publish_skill_release",
            grantee_issuer="orgos",
            grantee_subject_id=" ",
            idempotency_key="grant-publish-001",
        )


def test_publication_approval_is_channel_version_and_ttl_bounded():
    approval = SkillReleaseApprovalCreate(
        expected_channel_version=0,
        expires_in_seconds=600,
        idempotency_key="approve-publish-001",
    )
    assert approval.channel == "stable"
    with pytest.raises(ValidationError):
        SkillReleaseApprovalCreate(
            expected_channel_version=0,
            expires_in_seconds=10,
            idempotency_key="approve-publish-002",
        )


def test_publish_command_requires_explicit_single_use_approval_reference():
    command = SkillReleasePublish(
        approval_id="00000000-0000-0000-0000-000000000001",
        expected_channel_version=0,
        idempotency_key="publish-release-001",
    )
    assert command.expected_channel_version == 0


def test_governance_aggregates_have_required_idempotency_and_channel_constraints():
    grant_columns = SkillReleaseGovernanceGrant.__table__.columns
    approval_columns = SkillReleasePublicationApproval.__table__.columns
    assert not grant_columns["idempotency_key"].nullable
    assert not approval_columns["request_hash"].nullable
    assert "uq_skill_release_channels_scope" in {
        item.name for item in SkillReleaseChannel.__table__.constraints
    }
    assert "uq_skill_release_lifecycle_events_idempotency" in {
        item.name for item in SkillReleaseLifecycleEvent.__table__.constraints
    }



def test_lifecycle_command_requires_expected_state_reason_and_idempotency():
    command = SkillReleaseLifecycleCommand(
        expected_state="published",
        reason="A successor Release replaces this version.",
        idempotency_key="deprecate-release-001",
    )
    assert command.expected_state == "published"
    with pytest.raises(ValidationError):
        SkillReleaseLifecycleCommand(
            expected_state="revoked",
            reason=" ",
            idempotency_key="revoke-release-001",
        )


def test_approval_schema_exposes_one_way_invalidation_evidence():
    fields = SkillReleaseApprovalRead.model_fields
    assert "invalidated_at" in fields
    assert "invalidated_by_issuer" in fields
    assert "invalidated_by_subject_id" in fields
    assert "invalidation_reason" in fields


def test_approval_model_has_mutually_exclusive_consumption_and_invalidation_guard():
    approval_constraints = {
        item.name for item in SkillReleasePublicationApproval.__table__.constraints
    }
    assert "ck_skill_release_approvals_consumption_or_invalidation" in approval_constraints
    approval_columns = SkillReleasePublicationApproval.__table__.columns
    assert approval_columns["invalidated_at"].nullable



def test_release_and_channel_read_contracts_expose_effective_lifecycle_state():
    from orgos_api.skill_release_schemas import SkillReleaseChannelRead, SkillReleaseRead

    assert SkillReleaseRead.model_fields["lifecycle_state"].default == "prepared"
    assert SkillReleaseChannelRead.model_fields["current_release_lifecycle_state"].default is None


@pytest.mark.asyncio
async def test_effective_release_state_is_derived_from_lifecycle_events():
    from types import SimpleNamespace

    from orgos_api.skill_release_governance_service import get_release_lifecycle_state

    class ScalarRows:
        def first(self):
            return SimpleNamespace(to_state="deprecated")

    class Session:
        async def scalars(self, statement):
            return ScalarRows()

    assert await get_release_lifecycle_state(Session(), __import__("uuid").uuid4(), __import__("uuid").uuid4()) == "deprecated"
