"""Snapshot tool output contracts for verifiable recovery.

Revision ID: 0016_recovery_verification
Revises: 0015_tool_recovery_episode
"""
import sqlalchemy as sa
from alembic import op

revision = "0016_recovery_verification"
down_revision = "0015_tool_recovery_episode"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "tool_definitions",
        sa.Column("output_schema", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
    )
    op.add_column(
        "agent_tool_calls",
        sa.Column("output_schema_snapshot", sa.JSON(), nullable=True),
    )
    connection = op.get_bind()
    connection.execute(sa.text(
        "UPDATE agent_tool_calls AS calls "
        "SET output_schema_snapshot = tools.output_schema "
        "FROM tool_definitions AS tools "
        "WHERE calls.tool_code = tools.code AND calls.tool_version = tools.version"
    ))
    op.alter_column("tool_definitions", "output_schema", server_default=None)


def downgrade() -> None:
    op.drop_column("agent_tool_calls", "output_schema_snapshot")
    op.drop_column("tool_definitions", "output_schema")
