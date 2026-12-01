"""Persist execution delegation revocation state.

Revision ID: 0018_worker_delegation_revocation
Revises: 0017_worker_identity
"""
import sqlalchemy as sa
from alembic import op

revision = "0018_worker_delegation_revocation"
down_revision = "0017_worker_identity"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "agent_runs",
        sa.Column("delegation_revoked_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "agent_runs",
        sa.Column("delegation_revoked_by", sa.String(length=160), nullable=True),
    )
    op.add_column(
        "agent_runs",
        sa.Column("delegation_revocation_reason", sa.Text(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("agent_runs", "delegation_revocation_reason")
    op.drop_column("agent_runs", "delegation_revoked_by")
    op.drop_column("agent_runs", "delegation_revoked_at")
