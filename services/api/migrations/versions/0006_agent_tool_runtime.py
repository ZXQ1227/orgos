"""Add governed Agent tool registry, grants and calls.

Revision ID: 0006_agent_tool_runtime
Revises: 0005_runtime_governance
"""
import sqlalchemy as sa
from alembic import op

revision = "0006_agent_tool_runtime"
down_revision = "0005_runtime_governance"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "tool_definitions",
        sa.Column("code", sa.String(100), primary_key=True),
        sa.Column("name", sa.String(160), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("version", sa.String(40), nullable=False),
        sa.Column("risk_level", sa.String(24), nullable=False),
        sa.Column("requires_approval", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("execution_mode", sa.String(40), nullable=False),
        sa.Column("input_schema", sa.JSON(), nullable=False),
        sa.Column("timeout_seconds", sa.Integer(), nullable=False, server_default="5"),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
    )
    op.create_table(
        "agent_tool_grants",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "organization_id",
            sa.Uuid(),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "agent_id",
            sa.Uuid(),
            sa.ForeignKey("agent_instances.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "tool_code",
            sa.String(100),
            sa.ForeignKey("tool_definitions.code", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("granted_by", sa.String(160), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("organization_id", "agent_id", "tool_code"),
    )
    op.create_index("ix_agent_tool_grants_organization_id", "agent_tool_grants", ["organization_id"])
    op.create_index("ix_agent_tool_grants_agent_id", "agent_tool_grants", ["agent_id"])
    op.create_table(
        "agent_tool_calls",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "organization_id",
            sa.Uuid(),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "run_id",
            sa.Uuid(),
            sa.ForeignKey("agent_runs.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "agent_id",
            sa.Uuid(),
            sa.ForeignKey("agent_instances.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "tool_code",
            sa.String(100),
            sa.ForeignKey("tool_definitions.code", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("idempotency_key", sa.String(160), nullable=False),
        sa.Column("input_json", sa.JSON(), nullable=False),
        sa.Column("input_hash", sa.String(64), nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("risk_level", sa.String(24), nullable=False),
        sa.Column("requires_approval", sa.Boolean(), nullable=False),
        sa.Column("result_json", sa.JSON()),
        sa.Column("output_hash", sa.String(64)),
        sa.Column("error_code", sa.String(100)),
        sa.Column("error_message", sa.Text()),
        sa.Column("approved_by", sa.String(160)),
        sa.Column("approved_at", sa.DateTime(timezone=True)),
        sa.Column("approval_reason", sa.Text()),
        sa.Column("started_at", sa.DateTime(timezone=True)),
        sa.Column("completed_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("organization_id", "idempotency_key"),
    )
    op.create_index("ix_agent_tool_calls_organization_id", "agent_tool_calls", ["organization_id"])
    op.create_index("ix_agent_tool_calls_run_id", "agent_tool_calls", ["run_id"])
    op.create_index("ix_agent_tool_calls_agent_id", "agent_tool_calls", ["agent_id"])
    op.create_index("ix_agent_tool_calls_queue", "agent_tool_calls", ["status", "created_at"])
    op.create_index("ix_agent_tool_calls_run", "agent_tool_calls", ["run_id", "created_at"])

    tools = sa.table(
        "tool_definitions",
        sa.column("code", sa.String), sa.column("name", sa.String),
        sa.column("description", sa.Text), sa.column("version", sa.String),
        sa.column("risk_level", sa.String), sa.column("requires_approval", sa.Boolean),
        sa.column("execution_mode", sa.String), sa.column("input_schema", sa.JSON),
        sa.column("timeout_seconds", sa.Integer), sa.column("enabled", sa.Boolean),
    )
    op.bulk_insert(tools, [
        {
            "code": "calculator", "name": "Calculator",
            "description": "Evaluate bounded numeric arithmetic without Python or external side effects.",
            "version": "1.0.0", "risk_level": "low", "requires_approval": False,
            "execution_mode": "in_process",
            "input_schema": {
                "type": "object",
                "required": ["expression"],
                "properties": {"expression": {"type": "string", "maxLength": 500}},
                "additionalProperties": False,
            },
            "timeout_seconds": 2, "enabled": True,
        },
        {
            "code": "python_sandbox", "name": "Python Sandbox",
            "description": (
                "Run short-lived Python code in an isolated container. Experimental; "
                "not a hostile-code security boundary."
            ),
            "version": "1.0.0", "risk_level": "high", "requires_approval": True,
            "execution_mode": "isolated_container",
            "input_schema": {
                "type": "object",
                "required": ["code"],
                "properties": {"code": {"type": "string", "maxLength": 20000}},
                "additionalProperties": False,
            },
            "timeout_seconds": 8, "enabled": False,
        },
    ])


def downgrade() -> None:
    op.drop_index("ix_agent_tool_calls_run", table_name="agent_tool_calls")
    op.drop_index("ix_agent_tool_calls_queue", table_name="agent_tool_calls")
    op.drop_index("ix_agent_tool_calls_agent_id", table_name="agent_tool_calls")
    op.drop_index("ix_agent_tool_calls_run_id", table_name="agent_tool_calls")
    op.drop_index("ix_agent_tool_calls_organization_id", table_name="agent_tool_calls")
    op.drop_table("agent_tool_calls")
    op.drop_index("ix_agent_tool_grants_agent_id", table_name="agent_tool_grants")
    op.drop_index("ix_agent_tool_grants_organization_id", table_name="agent_tool_grants")
    op.drop_table("agent_tool_grants")
    op.drop_table("tool_definitions")
