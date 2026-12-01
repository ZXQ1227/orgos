"""Record tool side-effect semantics for safe recovery.

Revision ID: 0011_tool_side_effect_mode
Revises: 0010_tool_approval_scope
"""
import sqlalchemy as sa
from alembic import op

revision = "0011_tool_side_effect_mode"
down_revision = "0010_tool_approval_scope"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "tool_definitions",
        sa.Column(
            "side_effect_mode",
            sa.String(24),
            nullable=False,
            server_default="non_idempotent",
        ),
    )
    op.add_column(
        "agent_tool_calls",
        sa.Column(
            "side_effect_mode",
            sa.String(24),
            nullable=False,
            server_default="non_idempotent",
        ),
    )
    op.execute(
        sa.text(
            "UPDATE tool_definitions SET side_effect_mode = 'pure' "
            "WHERE code = 'calculator'"
        )
    )
    op.execute(
        sa.text(
            "UPDATE agent_tool_calls SET side_effect_mode = "
            "(SELECT side_effect_mode FROM tool_definitions "
            "WHERE tool_definitions.code = agent_tool_calls.tool_code)"
        )
    )
    op.alter_column("tool_definitions", "side_effect_mode", server_default=None)
    op.alter_column("agent_tool_calls", "side_effect_mode", server_default=None)


def downgrade() -> None:
    op.drop_column("agent_tool_calls", "side_effect_mode")
    op.drop_column("tool_definitions", "side_effect_mode")
