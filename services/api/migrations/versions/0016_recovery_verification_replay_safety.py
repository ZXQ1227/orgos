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
        "tool_definitions",
        sa.Column("replay_policy", sa.String(length=32), nullable=False, server_default="manual_only"),
    )
    op.add_column(
        "agent_tool_calls",
        sa.Column("output_schema_snapshot", sa.JSON(), nullable=True),
    )
    op.add_column(
        "agent_tool_calls",
        sa.Column(
            "replay_policy_snapshot", sa.String(length=32),
            nullable=False, server_default="manual_only",
        ),
    )
    connection = op.get_bind()
    tool_definitions = sa.table(
        "tool_definitions",
        sa.column("code", sa.String()),
        sa.column("output_schema", sa.JSON()),
    )
    connection.execute(
        tool_definitions.update().where(tool_definitions.c.code == "calculator").values(
            output_schema={
                "type": "object",
                "required": ["value"],
                "properties": {"value": {"type": "number"}},
                "additionalProperties": False,
            }
        )
    )
    connection.execute(
        tool_definitions.update().where(tool_definitions.c.code == "python_sandbox").values(
            output_schema={
                "type": "object",
                "properties": {
                    "stdout": {"type": "string"},
                    "stderr": {"type": "string"},
                    "exit_code": {"type": "integer"},
                },
                "required": ["stdout", "stderr", "exit_code"],
                "additionalProperties": False,
            }
        )
    )
    connection.execute(sa.text(
        "UPDATE agent_tool_calls AS calls "
        "SET output_schema_snapshot = tools.output_schema, "
        "replay_policy_snapshot = tools.replay_policy "
        "FROM tool_definitions AS tools "
        "WHERE calls.tool_code = tools.code AND calls.tool_version = tools.version"
    ))
    op.alter_column("tool_definitions", "output_schema", server_default=None)
    op.alter_column("tool_definitions", "replay_policy", server_default=None)
    op.alter_column("agent_tool_calls", "replay_policy_snapshot", server_default=None)


def downgrade() -> None:
    op.drop_column("agent_tool_calls", "replay_policy_snapshot")
    op.drop_column("agent_tool_calls", "output_schema_snapshot")
    op.drop_column("tool_definitions", "replay_policy")
    op.drop_column("tool_definitions", "output_schema")
