"""remove per-task and per-run token cost metering

Revision ID: 0050_remove_runtime_cost_metering
Revises: 0049_governance_acceptance_fixes
Create Date: 2026-12-09
"""

import sqlalchemy as sa
from alembic import op

revision = "0050_remove_runtime_cost_metering"
down_revision = "0049_governance_acceptance_fixes"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_table("agent_usage_records")
    op.drop_column("organization_runtime_policies", "monthly_budget_micros")
    op.drop_column("organization_runtime_policies", "max_run_cost_micros")
    op.drop_column("agent_runs", "input_tokens")
    op.drop_column("agent_runs", "output_tokens")
    op.drop_column("agent_runs", "total_cost_micros")
    op.drop_column("agent_runs", "cost_status")
    op.drop_column("tasks", "budget_limit")


def downgrade() -> None:
    op.add_column("tasks", sa.Column("budget_limit", sa.Integer(), nullable=True))
    op.add_column(
        "agent_runs",
        sa.Column("cost_status", sa.String(length=24), nullable=False, server_default="unpriced"),
    )
    op.add_column("agent_runs", sa.Column("total_cost_micros", sa.BigInteger(), nullable=True))
    op.add_column(
        "agent_runs",
        sa.Column("output_tokens", sa.Integer(), nullable=False, server_default="0"),
    )
    op.add_column(
        "agent_runs",
        sa.Column("input_tokens", sa.Integer(), nullable=False, server_default="0"),
    )
    op.add_column(
        "organization_runtime_policies",
        sa.Column("max_run_cost_micros", sa.BigInteger(), nullable=True),
    )
    op.add_column(
        "organization_runtime_policies",
        sa.Column("monthly_budget_micros", sa.BigInteger(), nullable=True),
    )
    op.create_table(
        "agent_usage_records",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("run_id", sa.Uuid(), nullable=False),
        sa.Column("agent_id", sa.Uuid(), nullable=False),
        sa.Column("attempt_number", sa.Integer(), nullable=False),
        sa.Column("provider", sa.String(length=80), nullable=False),
        sa.Column("model", sa.String(length=120), nullable=True),
        sa.Column("input_tokens", sa.Integer(), nullable=True),
        sa.Column("output_tokens", sa.Integer(), nullable=True),
        sa.Column("cost_micros", sa.BigInteger(), nullable=True),
        sa.Column("currency", sa.String(length=3), nullable=False, server_default="USD"),
        sa.Column(
            "recorded_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["agent_id"], ["agent_instances.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["run_id"], ["agent_runs.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("run_id", "attempt_number"),
    )
    op.create_index("ix_agent_usage_records_organization_id", "agent_usage_records", ["organization_id"])
    op.create_index("ix_agent_usage_records_run_id", "agent_usage_records", ["run_id"])
    op.create_index("ix_agent_usage_org_recorded", "agent_usage_records", ["organization_id", "recorded_at"])
