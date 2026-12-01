"""Add fenced tool lease heartbeat metadata.

Revision ID: 0009_tool_lease_fencing
Revises: 0008_tool_call_worker_lease
"""
import sqlalchemy as sa
from alembic import op

revision = "0009_tool_lease_fencing"
down_revision = "0008_tool_call_worker_lease"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "agent_tool_calls",
        sa.Column("lease_generation", sa.Integer(), nullable=False, server_default="0"),
    )
    op.alter_column("agent_tool_calls", "lease_generation", server_default=None)
    op.add_column(
        "agent_tool_calls",
        sa.Column("lease_heartbeat_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("agent_tool_calls", "lease_heartbeat_at")
    op.drop_column("agent_tool_calls", "lease_generation")
