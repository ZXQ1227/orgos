"""Version Agent tool grants so re-grants invalidate old approvals.

Revision ID: 0012_tool_grant_revision
Revises: 0011_tool_side_effect_mode
"""
import sqlalchemy as sa
from alembic import op

revision = "0012_tool_grant_revision"
down_revision = "0011_tool_side_effect_mode"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "agent_tool_grants",
        sa.Column("revision", sa.Integer(), nullable=False, server_default="1"),
    )
    op.alter_column("agent_tool_grants", "revision", server_default=None)


def downgrade() -> None:
    op.drop_column("agent_tool_grants", "revision")
