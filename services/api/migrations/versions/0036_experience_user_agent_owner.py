"""Make user_agent the default owner for newly extracted Experiences.

Revision ID: 0036_experience_user_agent_owner
Revises: 0035_memory_foundation
"""
import sqlalchemy as sa
from alembic import op

revision = "0036_experience_user_agent_owner"
down_revision = "0035_memory_foundation"
branch_labels = None
depends_on = None


def upgrade() -> None:
    for table in ("experience_extraction_jobs", "experiences"):
        op.add_column(
            table,
            sa.Column("owner_model", sa.String(24), server_default="legacy_human", nullable=False),
        )
        op.add_column(table, sa.Column("owner_agent_id", sa.Uuid(), nullable=True))
        op.create_check_constraint(
            f"ck_{table}_owner_model",
            table,
            "owner_model IN ('legacy_human', 'user_agent')",
        )
        op.create_check_constraint(
            f"ck_{table}_owner_model_agent",
            table,
            "(owner_model = 'legacy_human' AND owner_agent_id IS NULL) OR "
            "(owner_model = 'user_agent' AND owner_agent_id IS NOT NULL)",
        )
        op.create_foreign_key(
            f"fk_{table}_owner_agent_org",
            table,
            "agent_instances",
            ["owner_agent_id", "organization_id"],
            ["id", "organization_id"],
            ondelete="RESTRICT",
        )
    op.drop_index("uq_experiences_canonical_identity_v2", table_name="experiences")
    op.create_index(
        "uq_experiences_canonical_identity_v2",
        "experiences",
        [
            "organization_id", "owner_model", "owner_agent_id", "owner_issuer",
            "owner_subject_id", "owner_actor_type", "source_agent_id",
            "experience_type", "fingerprint_version", "fingerprint",
        ],
        unique=True,
        postgresql_where=sa.text("fingerprint_version = 2"),
    )
    op.create_index(
        "ix_experiences_owner_agent_created",
        "experiences",
        ["organization_id", "owner_model", "owner_agent_id", "created_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_experiences_owner_agent_created", table_name="experiences")
    op.drop_index("uq_experiences_canonical_identity_v2", table_name="experiences")
    op.create_index(
        "uq_experiences_canonical_identity_v2",
        "experiences",
        [
            "organization_id", "owner_issuer", "owner_subject_id",
            "owner_actor_type", "source_agent_id", "experience_type",
            "fingerprint_version", "fingerprint",
        ],
        unique=True,
        postgresql_where=sa.text("fingerprint_version = 2"),
    )
    for table in ("experiences", "experience_extraction_jobs"):
        op.drop_constraint(f"fk_{table}_owner_agent_org", table, type_="foreignkey")
        op.drop_constraint(f"ck_{table}_owner_model_agent", table, type_="check")
        op.drop_constraint(f"ck_{table}_owner_model", table, type_="check")
        op.drop_column(table, "owner_agent_id")
        op.drop_column(table, "owner_model")
