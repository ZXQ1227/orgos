"""Add stable subject rows for revocation serialization.

Revision ID: 0020_identity_subject_locks
Revises: 0019_identity_revocations
"""
import sqlalchemy as sa
from alembic import op

revision = "0020_identity_subject_locks"
down_revision = "0019_identity_revocations"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "identity_subject_locks",
        sa.Column("issuer", sa.String(length=160), nullable=False),
        sa.Column("subject_id", sa.String(length=200), nullable=False),
        sa.Column("generation", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.PrimaryKeyConstraint("issuer", "subject_id", name="pk_identity_subject_locks"),
    )


def downgrade() -> None:
    op.drop_table("identity_subject_locks")
