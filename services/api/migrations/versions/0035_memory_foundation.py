"""Create explicit Experience owner bindings and scoped Memory storage.

Revision ID: 0035_memory_foundation
Revises: 0034_candidate_idempotency
"""
import sqlalchemy as sa
from alembic import op

revision = "0035_memory_foundation"
down_revision = "0034_candidate_idempotency"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "experience_owner_bindings",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("owner_issuer", sa.String(120), nullable=False),
        sa.Column("owner_subject_id", sa.String(200), nullable=False),
        sa.Column("user_agent_id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.String(24), server_default="pending", nullable=False),
        sa.Column("adopt_legacy_experiences", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("version", sa.Integer(), server_default="1", nullable=False),
        sa.Column("created_by", sa.String(200), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("status IN ('pending', 'active', 'revoked')"),
        sa.CheckConstraint("version > 0"),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["user_agent_id", "organization_id"],
            ["agent_instances.id", "agent_instances.organization_id"],
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("organization_id", "owner_issuer", "owner_subject_id"),
    )
    op.create_index(
        "ix_experience_owner_bindings_agent_status",
        "experience_owner_bindings",
        ["organization_id", "user_agent_id", "status"],
    )

    op.create_table(
        "memory_records",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("scope", sa.String(24), nullable=False),
        sa.Column("owner_agent_id", sa.Uuid(), nullable=True),
        sa.Column("owner_issuer", sa.String(120), nullable=True),
        sa.Column("owner_subject_id", sa.String(200), nullable=True),
        sa.Column("task_id", sa.Uuid(), nullable=True),
        sa.Column("memory_type", sa.String(40), nullable=False),
        sa.Column("title", sa.String(240), nullable=False),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("content_json", sa.JSON(), nullable=False),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("status", sa.String(24), server_default="active", nullable=False),
        sa.Column("version", sa.Integer(), server_default="1", nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_by_type", sa.String(24), nullable=False),
        sa.Column("created_by_id", sa.String(200), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint(
            "scope IN ('agent_private', 'user_private', 'org_shared', 'task_session')"
        ),
        sa.CheckConstraint("status IN ('active', 'revoked', 'archived', 'expired')"),
        sa.CheckConstraint("version > 0"),
        sa.CheckConstraint(
            "(scope = 'agent_private' AND owner_agent_id IS NOT NULL AND task_id IS NULL) OR "
            "(scope = 'user_private' AND owner_agent_id IS NOT NULL AND task_id IS NULL "
            "AND owner_issuer IS NOT NULL AND owner_subject_id IS NOT NULL) OR "
            "(scope = 'org_shared' AND owner_agent_id IS NOT NULL AND task_id IS NULL) OR "
            "(scope = 'task_session' AND owner_agent_id IS NOT NULL "
            "AND task_id IS NOT NULL AND expires_at IS NOT NULL)"
        ),
        sa.CheckConstraint("length(content_hash) = 64"),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["task_id"], ["tasks.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["owner_agent_id", "organization_id"],
            ["agent_instances.id", "agent_instances.organization_id"],
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("id", "organization_id", name="uq_memory_records_id_org"),
    )
    op.create_index(
        "ix_memory_records_scope_status",
        "memory_records",
        ["organization_id", "scope", "status"],
    )
    op.create_index(
        "ix_memory_records_owner_agent",
        "memory_records",
        ["organization_id", "owner_agent_id", "status"],
    )
    op.create_index("ix_memory_records_expiry", "memory_records", ["status", "expires_at"])

    op.create_table(
        "memory_evidence_refs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("memory_id", sa.Uuid(), nullable=False),
        sa.Column("source_type", sa.String(40), nullable=False),
        sa.Column("source_id", sa.String(200), nullable=False),
        sa.Column("source_hash", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("length(source_hash) = 64"),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["memory_id", "organization_id"],
            ["memory_records.id", "memory_records.organization_id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("memory_id", "source_type", "source_id"),
    )
    op.create_index(
        "ix_memory_evidence_org_source",
        "memory_evidence_refs",
        ["organization_id", "source_type", "source_id"],
    )

    op.create_table(
        "memory_access_grants",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("memory_id", sa.Uuid(), nullable=False),
        sa.Column("grantee_agent_id", sa.Uuid(), nullable=True),
        sa.Column("grantee_issuer", sa.String(120), nullable=True),
        sa.Column("grantee_subject_id", sa.String(200), nullable=True),
        sa.Column("granted_by_issuer", sa.String(120), nullable=False),
        sa.Column("granted_by_subject_id", sa.String(200), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint(
            "(grantee_agent_id IS NOT NULL AND grantee_issuer IS NULL AND grantee_subject_id IS NULL) OR "
            "(grantee_agent_id IS NULL AND grantee_issuer IS NOT NULL AND grantee_subject_id IS NOT NULL)"
        ),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["memory_id", "organization_id"],
            ["memory_records.id", "memory_records.organization_id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["grantee_agent_id", "organization_id"],
            ["agent_instances.id", "agent_instances.organization_id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_memory_grants_target",
        "memory_access_grants",
        ["organization_id", "grantee_agent_id", "revoked_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_memory_grants_target", table_name="memory_access_grants")
    op.drop_table("memory_access_grants")
    op.drop_index("ix_memory_evidence_org_source", table_name="memory_evidence_refs")
    op.drop_table("memory_evidence_refs")
    op.drop_index("ix_memory_records_expiry", table_name="memory_records")
    op.drop_index("ix_memory_records_owner_agent", table_name="memory_records")
    op.drop_index("ix_memory_records_scope_status", table_name="memory_records")
    op.drop_table("memory_records")
    op.drop_index("ix_experience_owner_bindings_agent_status", table_name="experience_owner_bindings")
    op.drop_table("experience_owner_bindings")
