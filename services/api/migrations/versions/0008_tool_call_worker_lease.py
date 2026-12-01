"""Add explicit tool worker leases.

Revision ID: 0008_tool_call_worker_lease
Revises: 0007_tool_call_version_snapshot
"""
import sqlalchemy as sa
from alembic import op

revision = "0008_tool_call_worker_lease"
down_revision = "0007_tool_call_version_snapshot"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("agent_tool_calls", sa.Column("lease_owner", sa.String(200), nullable=True))
    op.add_column(
        "agent_tool_calls",
        sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index(
        "ix_agent_tool_calls_lease",
        "agent_tool_calls",
        ["status", "lease_expires_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_agent_tool_calls_lease", table_name="agent_tool_calls")
    op.drop_column("agent_tool_calls", "lease_expires_at")
    op.drop_column("agent_tool_calls", "lease_owner")
