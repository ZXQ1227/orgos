"""Close same-organization and same-Skill Release reference constraints.

Revision ID: 0043_skill_release_reference_closure
Revises: 0042_skill_release_governance
"""
import sqlalchemy as sa
from alembic import op

revision = "0043_skill_release_reference_closure"
down_revision = "0042_skill_release_governance"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Subsequent Release migration IDs exceed Alembic's default VARCHAR(32) version column.
    op.execute("ALTER TABLE alembic_version ALTER COLUMN version_num TYPE VARCHAR(64)")

    op.create_unique_constraint(
        "uq_skill_releases_id_org_skill",
        "skill_releases",
        ["id", "organization_id", "skill_id"],
    )
    op.create_unique_constraint(
        "uq_skill_release_approvals_id_org",
        "skill_release_publication_approvals",
        ["id", "organization_id"],
    )

    op.drop_constraint(
        "fk_skill_release_channels_current_release",
        "skill_release_channels",
        type_="foreignkey",
    )
    op.create_foreign_key(
        "fk_skill_release_channels_current_release",
        "skill_release_channels",
        "skill_releases",
        ["current_release_id", "organization_id", "skill_id"],
        ["id", "organization_id", "skill_id"],
        ondelete="RESTRICT",
    )

    op.create_foreign_key(
        "fk_skill_release_lifecycle_events_skill",
        "skill_release_lifecycle_events",
        "skills",
        ["skill_id", "organization_id"],
        ["id", "organization_id"],
        ondelete="RESTRICT",
    )
    op.drop_constraint(
        "fk_skill_release_lifecycle_events_release",
        "skill_release_lifecycle_events",
        type_="foreignkey",
    )
    op.create_foreign_key(
        "fk_skill_release_lifecycle_events_release",
        "skill_release_lifecycle_events",
        "skill_releases",
        ["release_id", "organization_id", "skill_id"],
        ["id", "organization_id", "skill_id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        "fk_skill_release_lifecycle_events_previous_release",
        "skill_release_lifecycle_events",
        "skill_releases",
        ["previous_release_id", "organization_id", "skill_id"],
        ["id", "organization_id", "skill_id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        "fk_skill_release_lifecycle_events_replacement_release",
        "skill_release_lifecycle_events",
        "skill_releases",
        ["replacement_release_id", "organization_id", "skill_id"],
        ["id", "organization_id", "skill_id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        "fk_skill_release_approvals_target_release",
        "skill_release_publication_approvals",
        "skill_releases",
        ["target_release_id", "organization_id"],
        ["id", "organization_id"],
        ondelete="RESTRICT",
    )

    op.create_foreign_key(
        "fk_skill_release_lifecycle_events_approval",
        "skill_release_lifecycle_events",
        "skill_release_publication_approvals",
        ["approval_id", "organization_id"],
        ["id", "organization_id"],
        ondelete="RESTRICT",
    )


def downgrade() -> None:
    bind = op.get_bind()
    has_history = bind.execute(
        sa.text(
            "SELECT EXISTS (SELECT 1 FROM skill_release_lifecycle_events) "
            "OR EXISTS (SELECT 1 FROM skill_release_channels) "
            "OR EXISTS (SELECT 1 FROM skill_release_publication_approvals)"
        )
    ).scalar_one()
    if has_history:
        raise RuntimeError(
            "Cannot downgrade Release reference closure while governance records exist."
        )

    op.drop_constraint(
        "fk_skill_release_approvals_target_release",
        "skill_release_publication_approvals",
        type_="foreignkey",
    )
    op.drop_constraint(
        "fk_skill_release_lifecycle_events_approval",
        "skill_release_lifecycle_events",
        type_="foreignkey",
    )
    op.drop_constraint(
        "fk_skill_release_lifecycle_events_replacement_release",
        "skill_release_lifecycle_events",
        type_="foreignkey",
    )
    op.drop_constraint(
        "fk_skill_release_lifecycle_events_previous_release",
        "skill_release_lifecycle_events",
        type_="foreignkey",
    )
    op.drop_constraint(
        "fk_skill_release_lifecycle_events_release",
        "skill_release_lifecycle_events",
        type_="foreignkey",
    )
    op.drop_constraint(
        "fk_skill_release_lifecycle_events_skill",
        "skill_release_lifecycle_events",
        type_="foreignkey",
    )
    op.drop_constraint(
        "fk_skill_release_channels_current_release",
        "skill_release_channels",
        type_="foreignkey",
    )
    op.create_foreign_key(
        "fk_skill_release_channels_current_release",
        "skill_release_channels",
        "skill_releases",
        ["current_release_id", "organization_id"],
        ["id", "organization_id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        "fk_skill_release_lifecycle_events_release",
        "skill_release_lifecycle_events",
        "skill_releases",
        ["release_id", "organization_id"],
        ["id", "organization_id"],
        ondelete="RESTRICT",
    )
    op.drop_constraint(
        "uq_skill_release_approvals_id_org",
        "skill_release_publication_approvals",
        type_="unique",
    )
    op.drop_constraint(
        "uq_skill_releases_id_org_skill",
        "skill_releases",
        type_="unique",
    )
