"""Add governed Skill Release lifecycle event log and channel projection.

Revision ID: 0042_skill_release_governance
Revises: 0041_skill_release_registry
"""
# ruff: noqa: E501
import sqlalchemy as sa
from alembic import op

revision = "0042_skill_release_governance"
down_revision = "0041_skill_release_registry"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "skill_release_governance_grants",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("release_id", sa.Uuid(), nullable=False),
        sa.Column("permission", sa.String(48), nullable=False),
        sa.Column("grantee_issuer", sa.String(120), nullable=False),
        sa.Column("grantee_subject_id", sa.String(200), nullable=False),
        sa.Column("granted_by_issuer", sa.String(120), nullable=False),
        sa.Column("granted_by_subject_id", sa.String(200), nullable=False),
        sa.Column("status", sa.String(16), server_default="active", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True)),
        sa.Column("revoked_by_issuer", sa.String(120)),
        sa.Column("revoked_by_subject_id", sa.String(200)),
        sa.CheckConstraint("permission IN ('publish_skill_release', 'manage_skill_release_lifecycle', 'revoke_skill_release')", name="ck_skill_release_governance_grants_permission"),
        sa.CheckConstraint("(status = 'active' AND revoked_at IS NULL AND revoked_by_issuer IS NULL AND revoked_by_subject_id IS NULL) OR (status = 'revoked' AND revoked_at IS NOT NULL AND revoked_by_issuer IS NOT NULL AND revoked_by_subject_id IS NOT NULL)", name="ck_skill_release_governance_grants_revocation"),
        sa.CheckConstraint("length(trim(granted_by_issuer)) > 0 AND length(trim(granted_by_subject_id)) > 0 AND length(trim(grantee_issuer)) > 0 AND length(trim(grantee_subject_id)) > 0 AND (granted_by_issuer <> grantee_issuer OR granted_by_subject_id <> grantee_subject_id)", name="ck_skill_release_governance_grants_distinct_humans"),
        sa.ForeignKeyConstraint(["release_id", "organization_id"], ["skill_releases.id", "skill_releases.organization_id"], ondelete="CASCADE", name="fk_skill_release_governance_grants_release"),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE", name="fk_skill_release_governance_grants_org"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_skill_release_governance_grants_active", "skill_release_governance_grants", ["organization_id", "release_id", "permission", "grantee_issuer", "grantee_subject_id", "status"])

    op.create_table(
        "skill_release_channels",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("skill_id", sa.Uuid(), nullable=False),
        sa.Column("channel", sa.String(40), server_default="stable", nullable=False),
        sa.Column("current_release_id", sa.Uuid()),
        sa.Column("version", sa.Integer(), server_default="0", nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("length(trim(channel)) BETWEEN 1 AND 40 AND version >= 0", name="ck_skill_release_channels_name_version"),
        sa.ForeignKeyConstraint(["skill_id", "organization_id"], ["skills.id", "skills.organization_id"], ondelete="CASCADE", name="fk_skill_release_channels_skill"),
        sa.ForeignKeyConstraint(["current_release_id", "organization_id"], ["skill_releases.id", "skill_releases.organization_id"], ondelete="RESTRICT", name="fk_skill_release_channels_current_release"),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE", name="fk_skill_release_channels_org"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("organization_id", "skill_id", "channel", name="uq_skill_release_channels_scope"),
        sa.UniqueConstraint("id", "organization_id", name="uq_skill_release_channels_id_org"),
    )

    op.create_table(
        "skill_release_publication_approvals",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("release_id", sa.Uuid(), nullable=False),
        sa.Column("release_hash", sa.String(64), nullable=False),
        sa.Column("action", sa.String(16), nullable=False),
        sa.Column("channel", sa.String(40), server_default="stable", nullable=False),
        sa.Column("expected_channel_version", sa.Integer(), nullable=False),
        sa.Column("target_release_id", sa.Uuid()),
        sa.Column("reason", sa.Text()),
        sa.Column("approver_issuer", sa.String(120), nullable=False),
        sa.Column("approver_subject_id", sa.String(200), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("consumed_at", sa.DateTime(timezone=True)),
        sa.Column("consumed_by_issuer", sa.String(120)),
        sa.Column("consumed_by_subject_id", sa.String(200)),
        sa.Column("idempotency_key", sa.String(160), nullable=False),
        sa.CheckConstraint("action IN ('publish', 'rollback')", name="ck_skill_release_approvals_action"),
        sa.CheckConstraint("length(release_hash) = 64 AND length(idempotency_key) BETWEEN 8 AND 160", name="ck_skill_release_approvals_hash_key"),
        sa.ForeignKeyConstraint(["release_id", "organization_id"], ["skill_releases.id", "skill_releases.organization_id"], ondelete="RESTRICT", name="fk_skill_release_approvals_release"),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE", name="fk_skill_release_approvals_org"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("organization_id", "idempotency_key", name="uq_skill_release_approvals_idempotency"),
    )
    op.create_index("ix_skill_release_approvals_scope", "skill_release_publication_approvals", ["organization_id", "release_id", "action", "consumed_at"])

    op.create_table(
        "skill_release_lifecycle_events",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("skill_id", sa.Uuid(), nullable=False),
        sa.Column("release_id", sa.Uuid(), nullable=False),
        sa.Column("event_type", sa.String(32), nullable=False),
        sa.Column("from_state", sa.String(24)),
        sa.Column("to_state", sa.String(24), nullable=False),
        sa.Column("release_hash", sa.String(64), nullable=False),
        sa.Column("previous_release_id", sa.Uuid()),
        sa.Column("replacement_release_id", sa.Uuid()),
        sa.Column("channel", sa.String(40), server_default="stable", nullable=False),
        sa.Column("expected_channel_version", sa.Integer(), nullable=False),
        sa.Column("resulting_channel_version", sa.Integer(), nullable=False),
        sa.Column("actor_issuer", sa.String(120), nullable=False),
        sa.Column("actor_subject_hash", sa.String(64), nullable=False),
        sa.Column("reason", sa.Text()),
        sa.Column("approval_id", sa.Uuid()),
        sa.Column("idempotency_key", sa.String(160), nullable=False),
        sa.Column("request_hash", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("event_type IN ('publication_approved', 'published', 'deprecated', 'revoked', 'rollback')", name="ck_skill_release_lifecycle_events_type"),
        sa.CheckConstraint("resulting_channel_version >= expected_channel_version", name="ck_skill_release_lifecycle_events_channel_version"),
        sa.ForeignKeyConstraint(["release_id", "organization_id"], ["skill_releases.id", "skill_releases.organization_id"], ondelete="RESTRICT", name="fk_skill_release_lifecycle_events_release"),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE", name="fk_skill_release_lifecycle_events_org"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("organization_id", "idempotency_key", name="uq_skill_release_lifecycle_events_idempotency"),
    )
    op.create_index("ix_skill_release_lifecycle_events_history", "skill_release_lifecycle_events", ["organization_id", "release_id", "created_at"])

    op.execute("""
        CREATE FUNCTION prevent_skill_release_lifecycle_event_mutation()
        RETURNS trigger AS $skill_release_event$
        BEGIN
            RAISE EXCEPTION 'Skill Release lifecycle events are append-only';
        END;
        $skill_release_event$ LANGUAGE plpgsql
    """)
    op.execute("""
        CREATE TRIGGER trg_skill_release_lifecycle_events_append_only
        BEFORE UPDATE OR DELETE ON skill_release_lifecycle_events
        FOR EACH ROW EXECUTE FUNCTION prevent_skill_release_lifecycle_event_mutation()
    """)
    op.execute("""
        CREATE FUNCTION prevent_skill_release_approval_mutation()
        RETURNS trigger AS $skill_release_approval$
        BEGIN
            IF TG_OP = 'UPDATE'
                AND OLD.consumed_at IS NULL
                AND NEW.consumed_at IS NOT NULL
                AND ROW(OLD.id, OLD.organization_id, OLD.release_id, OLD.release_hash, OLD.action,
                        OLD.channel, OLD.expected_channel_version, OLD.target_release_id, OLD.reason,
                        OLD.approver_issuer, OLD.approver_subject_id, OLD.created_at, OLD.expires_at,
                        OLD.idempotency_key)
                    IS NOT DISTINCT FROM
                    ROW(NEW.id, NEW.organization_id, NEW.release_id, NEW.release_hash, NEW.action,
                        NEW.channel, NEW.expected_channel_version, NEW.target_release_id, NEW.reason,
                        NEW.approver_issuer, NEW.approver_subject_id, NEW.created_at, NEW.expires_at,
                        NEW.idempotency_key)
            THEN RETURN NEW; END IF;
            RAISE EXCEPTION 'Skill Release approvals are immutable except single-use consumption';
        END;
        $skill_release_approval$ LANGUAGE plpgsql
    """)
    op.execute("""
        CREATE TRIGGER trg_skill_release_approvals_immutable
        BEFORE UPDATE OR DELETE ON skill_release_publication_approvals
        FOR EACH ROW EXECUTE FUNCTION prevent_skill_release_approval_mutation()
    """)


def downgrade() -> None:
    bind = op.get_bind()
    has_history = bind.execute(sa.text(
        "SELECT EXISTS (SELECT 1 FROM skill_release_lifecycle_events) "
        "OR EXISTS (SELECT 1 FROM skill_release_publication_approvals) "
        "OR EXISTS (SELECT 1 FROM skill_release_channels) "
        "OR EXISTS (SELECT 1 FROM skill_release_governance_grants)"
    )).scalar_one()
    if has_history:
        raise RuntimeError("Cannot downgrade while Skill Release governance history exists.")
    op.execute("DROP TRIGGER IF EXISTS trg_skill_release_approvals_immutable ON skill_release_publication_approvals")
    op.execute("DROP FUNCTION IF EXISTS prevent_skill_release_approval_mutation()")
    op.execute("DROP TRIGGER IF EXISTS trg_skill_release_lifecycle_events_append_only ON skill_release_lifecycle_events")
    op.execute("DROP FUNCTION IF EXISTS prevent_skill_release_lifecycle_event_mutation()")
    op.drop_index("ix_skill_release_lifecycle_events_history", table_name="skill_release_lifecycle_events")
    op.drop_table("skill_release_lifecycle_events")
    op.drop_index("ix_skill_release_approvals_scope", table_name="skill_release_publication_approvals")
    op.drop_table("skill_release_publication_approvals")
    op.drop_table("skill_release_channels")
    op.drop_index("ix_skill_release_governance_grants_active", table_name="skill_release_governance_grants")
    op.drop_table("skill_release_governance_grants")
