import pytest

from orgos_api.main import app
from orgos_api.skill_release_governance_models import (
    SkillReleaseChannel,
    SkillReleaseGovernanceGrant,
    SkillReleasePublicationApproval,
    SkillReleaseLifecycleEvent,
)
from orgos_api.skill_release_schemas import (
    SkillReleaseApprovalCreate,
    SkillReleaseGrantCreate,
    SkillReleasePublish,
)

from pydantic import ValidationError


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
