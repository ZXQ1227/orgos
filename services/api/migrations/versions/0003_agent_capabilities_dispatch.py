"""Add Agent capability registry and explainable task dispatch.

Revision ID: 0003_agent_capabilities_dispatch
Revises: 0002_goal_planning_approval
"""
import sqlalchemy as sa
from alembic import op

revision = "0003_agent_capabilities_dispatch"
down_revision = "0002_goal_planning_approval"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "agent_instances",
        sa.Column("max_concurrency", sa.Integer(), nullable=False, server_default="1"),
    )
    op.add_column(
        "agent_instances",
        sa.Column("dispatch_enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
    )
    op.add_column("tasks", sa.Column("risk_level", sa.String(24), nullable=False, server_default="low"))
    op.add_column(
        "tasks",
        sa.Column("required_capabilities", sa.JSON(), nullable=False, server_default=sa.text("'[]'")),
    )

    op.create_table(
        "agent_capabilities",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("agent_id", sa.Uuid(), nullable=False),
        sa.Column("code", sa.String(100), nullable=False),
        sa.Column("proficiency", sa.Integer(), nullable=False),
        sa.Column("verified", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("status", sa.String(24), nullable=False, server_default="active"),
        sa.Column("evidence", sa.Text()),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["agent_id"], ["agent_instances.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("agent_id", "code"),
    )
    op.create_index("ix_agent_capabilities_organization_id", "agent_capabilities", ["organization_id"])
    op.create_index("ix_agent_capabilities_agent_id", "agent_capabilities", ["agent_id"])

    op.create_table(
        "assignment_proposals",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("task_id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.String(24), nullable=False),
        sa.Column("strategy_version", sa.String(40), nullable=False),
        sa.Column("candidate_snapshot", sa.JSON(), nullable=False),
        sa.Column("selected_agent_id", sa.Uuid()),
        sa.Column("decision_reason", sa.Text()),
        sa.Column("decided_by", sa.String(160)),
        sa.Column("decided_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["task_id"], ["tasks.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["selected_agent_id"], ["agent_instances.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_assignment_proposals_organization_id", "assignment_proposals", ["organization_id"])
    op.create_index("ix_assignment_proposals_task_id", "assignment_proposals", ["task_id"])
    op.create_index("ix_assignment_proposals_task_status", "assignment_proposals", ["task_id", "status"])


def downgrade() -> None:
    op.drop_index("ix_assignment_proposals_task_status", table_name="assignment_proposals")
    op.drop_index("ix_assignment_proposals_task_id", table_name="assignment_proposals")
    op.drop_index("ix_assignment_proposals_organization_id", table_name="assignment_proposals")
    op.drop_table("assignment_proposals")
    op.drop_index("ix_agent_capabilities_agent_id", table_name="agent_capabilities")
    op.drop_index("ix_agent_capabilities_organization_id", table_name="agent_capabilities")
    op.drop_table("agent_capabilities")
    op.drop_column("tasks", "required_capabilities")
    op.drop_column("tasks", "risk_level")
    op.drop_column("agent_instances", "dispatch_enabled")
    op.drop_column("agent_instances", "max_concurrency")
