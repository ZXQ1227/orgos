from orgos_api.skill_release_governance_models import (
    SkillReleaseChannel,
    SkillReleaseGovernanceGrant,
    SkillReleaseLifecycleEvent,
    SkillReleasePublicationApproval,
)
from orgos_api.skill_release_models import SkillRelease


def _foreign_key_targets(model, name: str) -> set[str]:
    constraint = next(
        item for item in model.__table__.foreign_key_constraints if item.name == name
    )
    return {element.target_fullname for element in constraint.elements}


def test_governance_aggregates_are_registered_in_metadata():
    assert SkillReleaseGovernanceGrant.__tablename__ in SkillRelease.metadata.tables
    assert SkillReleaseChannel.__tablename__ in SkillRelease.metadata.tables
    assert SkillReleasePublicationApproval.__tablename__ in SkillRelease.metadata.tables
    assert SkillReleaseLifecycleEvent.__tablename__ in SkillRelease.metadata.tables


def test_channel_current_release_is_bound_to_same_skill_and_organization():
    assert _foreign_key_targets(
        SkillReleaseChannel, "fk_skill_release_channels_current_release"
    ) == {
        "skill_releases.id",
        "skill_releases.organization_id",
        "skill_releases.skill_id",
    }


def test_lifecycle_event_references_are_tenant_and_skill_scoped():
    assert _foreign_key_targets(
        SkillReleaseLifecycleEvent, "fk_skill_release_lifecycle_events_release"
    ) == {
        "skill_releases.id",
        "skill_releases.organization_id",
        "skill_releases.skill_id",
    }
    assert _foreign_key_targets(
        SkillReleaseLifecycleEvent, "fk_skill_release_lifecycle_events_previous_release"
    ) == {
        "skill_releases.id",
        "skill_releases.organization_id",
        "skill_releases.skill_id",
    }
    assert _foreign_key_targets(
        SkillReleaseLifecycleEvent, "fk_skill_release_lifecycle_events_replacement_release"
    ) == {
        "skill_releases.id",
        "skill_releases.organization_id",
        "skill_releases.skill_id",
    }


def test_approval_and_audit_references_are_organization_scoped():
    assert _foreign_key_targets(
        SkillReleasePublicationApproval, "fk_skill_release_approvals_target_release"
    ) == {"skill_releases.id", "skill_releases.organization_id"}
    assert _foreign_key_targets(
        SkillReleaseLifecycleEvent, "fk_skill_release_lifecycle_events_approval"
    ) == {
        "skill_release_publication_approvals.id",
        "skill_release_publication_approvals.organization_id",
    }
