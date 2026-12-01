"""Add runtime governance policies, usage ledger and cancellation controls.

Revision ID: 0005_runtime_governance
Revises: 0004_agent_execution_runtime
"""
import sqlalchemy as sa
from alembic import op

revision = "0005_runtime_governance"
down_revision = "0004_agent_execution_runtime"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("agent_runs", sa.Column("input_tokens", sa.Integer(), server_default="0", nullable=False))
    op.add_column("agent_runs", sa.Column("output_tokens", sa.Integer(), server_default="0", nullable=False))
    op.add_column("agent_runs", sa.Column("total_cost_micros", sa.BigInteger(), nullable=True))
    op.add_column(
        "agent_runs",
        sa.Column("cost_status", sa.String(24), server_default="unpriced", nullable=False),
    )
    op.add_column("agent_runs", sa.Column("cancel_requested_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("agent_runs", sa.Column("cancel_requested_by", sa.String(160), nullable=True))
    op.add_column("agent_runs", sa.Column("cancel_reason", sa.Text(), nullable=True))

    op.create_table(
        "organization_runtime_policies",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("monthly_budget_micros", sa.BigInteger(), nullable=True),
        sa.Column("max_run_cost_micros", sa.BigInteger(), nullable=True),
        sa.Column("max_active_runs", sa.Integer(), server_default="5", nullable=False),
        sa.Column("paused", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("pause_reason", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("organization_id"),
    )
    op.create_table(
        "agent_usage_records",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("run_id", sa.Uuid(), nullable=False),
        sa.Column("agent_id", sa.Uuid(), nullable=False),
        sa.Column("attempt_number", sa.Integer(), nullable=False),
        sa.Column("provider", sa.String(80), nullable=False),
        sa.Column("model", sa.String(120), nullable=True),
        sa.Column("input_tokens", sa.Integer(), nullable=True),
        sa.Column("output_tokens", sa.Integer(), nullable=True),
        sa.Column("cost_micros", sa.BigInteger(), nullable=True),
        sa.Column("currency", sa.String(3), server_default="USD", nullable=False),
        sa.Column("recorded_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["run_id"], ["agent_runs.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["agent_id"], ["agent_instances.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("run_id", "attempt_number"),
    )
    op.create_index("ix_agent_usage_records_organization_id", "agent_usage_records", ["organization_id"])
    op.create_index("ix_agent_usage_records_run_id", "agent_usage_records", ["run_id"])
    op.create_index("ix_agent_usage_org_recorded", "agent_usage_records", ["organization_id", "recorded_at"])


def downgrade() -> None:
    op.drop_index("ix_agent_usage_org_recorded", table_name="agent_usage_records")
    op.drop_index("ix_agent_usage_records_run_id", table_name="agent_usage_records")
    op.drop_index("ix_agent_usage_records_organization_id", table_name="agent_usage_records")
    op.drop_table("agent_usage_records")
    op.drop_table("organization_runtime_policies")
    op.drop_column("agent_runs", "cancel_reason")
    op.drop_column("agent_runs", "cancel_requested_by")
    op.drop_column("agent_runs", "cancel_requested_at")
    op.drop_column("agent_runs", "cost_status")
    op.drop_column("agent_runs", "total_cost_micros")
    op.drop_column("agent_runs", "output_tokens")
    op.drop_column("agent_runs", "input_tokens")
