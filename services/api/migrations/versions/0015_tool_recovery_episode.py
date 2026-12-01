"""Track repeated recovery episodes for a single tool call.

Revision ID: 0015_tool_recovery_episode
Revises: 0014_tool_recovery_event_hash_chain
"""
import sqlalchemy as sa
from alembic import op

revision = "0015_tool_recovery_episode"
down_revision = "0014_tool_recovery_event_hash_chain"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "tool_recovery_cases",
        sa.Column("episode", sa.Integer(), nullable=False, server_default="1"),
    )
    op.alter_column("tool_recovery_cases", "episode", server_default=None)


def downgrade() -> None:
    op.drop_column("tool_recovery_cases", "episode")
