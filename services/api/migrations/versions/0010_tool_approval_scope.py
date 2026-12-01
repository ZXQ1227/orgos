"""Bind tool approvals to an immutable authorization scope.

Revision ID: 0010_tool_approval_scope
Revises: 0009_tool_lease_fencing
"""
import sqlalchemy as sa
from alembic import op

revision = "0010_tool_approval_scope"
down_revision = "0009_tool_lease_fencing"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "agent_tool_calls",
        sa.Column("approval_scope_hash", sa.String(64), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("agent_tool_calls", "approval_scope_hash")
