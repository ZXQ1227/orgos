"""Add goal synthesis fields and task auto-QA metadata for autopilot orchestration.

Revision ID: 0052_autopilot_goal_and_auto_qa
Revises: 0051_simplify_task_lifecycle_states
Create Date: 2026-12-09
"""

import sqlalchemy as sa
from alembic import op

revision = "0052_autopilot_goal_and_auto_qa"
down_revision = "0051_simplify_task_lifecycle_states"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("goals", sa.Column("final_summary_markdown", sa.Text(), nullable=True))
    op.add_column("goals", sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True))

    op.add_column(
        "tasks",
        sa.Column(
            "requires_human_review",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
    )
    op.add_column(
        "tasks",
        sa.Column(
            "auto_qa_attempts",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("0"),
        ),
    )
    op.add_column("tasks", sa.Column("auto_qa_report_json", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("tasks", "auto_qa_report_json")
    op.drop_column("tasks", "auto_qa_attempts")
    op.drop_column("tasks", "requires_human_review")
    op.drop_column("goals", "completed_at")
    op.drop_column("goals", "final_summary_markdown")
