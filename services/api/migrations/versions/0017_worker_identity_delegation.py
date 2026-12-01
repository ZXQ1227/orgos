"""Persist signed, run-scoped worker identity delegation.

Revision ID: 0017_worker_identity
Revises: 0016_recovery_verification
"""
import sqlalchemy as sa
from alembic import op

revision = "0017_worker_identity"
down_revision = "0016_recovery_verification"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("agent_runs", sa.Column("delegation_payload", sa.JSON(), nullable=True))
    op.add_column(
        "agent_runs",
        sa.Column("delegation_signature", sa.String(length=64), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("agent_runs", "delegation_signature")
    op.drop_column("agent_runs", "delegation_payload")
