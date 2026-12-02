"""Create durable global identity revocation records.

Revision ID: 0019_identity_revocations
Revises: 0018_delegation_revoke
"""
import sqlalchemy as sa
from alembic import op

revision = "0019_identity_revocations"
down_revision = "0018_delegation_revoke"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "identity_revocations",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("revocation_type", sa.String(length=32), nullable=False),
        sa.Column("issuer", sa.String(length=160), nullable=False, server_default="orgos"),
        sa.Column("subject_id", sa.String(length=200), nullable=False),
        sa.Column("identifier_hash", sa.String(length=64), nullable=True),
        sa.Column("organization_id", sa.Uuid(), nullable=True),
        sa.Column("request_key", sa.String(length=160), nullable=False),
        sa.Column("revoked_by_type", sa.String(length=24), nullable=False),
        sa.Column("revoked_by", sa.String(length=200), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("request_key", name="uq_identity_revocations_request_key"),
        sa.CheckConstraint(
            "revocation_type IN ('subject', 'session', 'token', 'service_principal')",
            name="ck_identity_revocations_type",
        ),
    )
    op.create_index(
        "ix_identity_revocations_lookup",
        "identity_revocations",
        ["revocation_type", "issuer", "subject_id", "identifier_hash"],
    )
    op.create_index(
        "ix_identity_revocations_org",
        "identity_revocations",
        ["organization_id", "revoked_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_identity_revocations_org", table_name="identity_revocations")
    op.drop_index("ix_identity_revocations_lookup", table_name="identity_revocations")
    op.drop_table("identity_revocations")
