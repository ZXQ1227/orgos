"""Add operator-managed tool recovery cases and append-only evidence events.

Revision ID: 0013_tool_recovery_cases
Revises: 0012_tool_grant_revision
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0013_tool_recovery_cases"
down_revision = "0012_tool_grant_revision"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "tool_recovery_cases",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("tool_call_id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("opened_reason", sa.String(length=100), nullable=False),
        sa.Column("opened_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("resolved_outcome", sa.String(length=32), nullable=True),
        sa.Column("resolution_action", sa.String(length=32), nullable=True),
        sa.Column("resolution_reason", sa.Text(), nullable=True),
        sa.Column("resolved_by", sa.String(length=160), nullable=True),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["tool_call_id"], ["agent_tool_calls.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tool_call_id"),
    )
    op.create_index(
        "ix_tool_recovery_cases_org_status",
        "tool_recovery_cases",
        ["organization_id", "status"],
    )
    op.create_index(
        "ix_tool_recovery_cases_organization_id",
        "tool_recovery_cases",
        ["organization_id"],
    )
    op.create_table(
        "tool_recovery_events",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("case_id", sa.Uuid(), nullable=False),
        sa.Column("event_type", sa.String(length=40), nullable=False),
        sa.Column("actor_id", sa.String(length=160), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["case_id"], ["tool_recovery_cases.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_tool_recovery_events_case_time",
        "tool_recovery_events",
        ["case_id", "occurred_at"],
    )
    op.create_index(
        "ix_tool_recovery_events_organization_id",
        "tool_recovery_events",
        ["organization_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_tool_recovery_events_organization_id", table_name="tool_recovery_events")
    op.drop_index("ix_tool_recovery_events_case_time", table_name="tool_recovery_events")
    op.drop_table("tool_recovery_events")
    op.drop_index("ix_tool_recovery_cases_organization_id", table_name="tool_recovery_cases")
    op.drop_index("ix_tool_recovery_cases_org_status", table_name="tool_recovery_cases")
    op.drop_table("tool_recovery_cases")
