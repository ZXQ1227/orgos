"""Snapshot tool version and bound tool-call approvals.

Revision ID: 0007_tool_call_version_snapshot
Revises: 0006_agent_tool_runtime
"""
import sqlalchemy as sa
from alembic import op

revision = "0007_tool_call_version_snapshot"
down_revision = "0006_agent_tool_runtime"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "agent_tool_calls",
        sa.Column("tool_version", sa.String(40), nullable=False, server_default="1.0.0"),
    )
    op.add_column(
        "agent_tool_calls",
        sa.Column("approval_expires_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.alter_column("agent_tool_calls", "tool_version", server_default=None)


def downgrade() -> None:
    op.drop_column("agent_tool_calls", "approval_expires_at")
    op.drop_column("agent_tool_calls", "tool_version")
