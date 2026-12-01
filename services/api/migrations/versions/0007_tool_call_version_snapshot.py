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
        sa.Column("tool_version", sa.String(40), nullable=True),
    )
    op.add_column(
        "agent_tool_calls",
        sa.Column("approval_expires_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.execute(sa.text(
        "UPDATE agent_tool_calls SET tool_version = "
        "(SELECT version FROM tool_definitions "
        "WHERE tool_definitions.code = agent_tool_calls.tool_code)"
    ))
    op.alter_column("agent_tool_calls", "tool_version", nullable=False)


def downgrade() -> None:
    op.drop_column("agent_tool_calls", "approval_expires_at")
    op.drop_column("agent_tool_calls", "tool_version")
