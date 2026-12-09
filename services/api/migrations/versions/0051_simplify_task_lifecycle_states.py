"""simplify task lifecycle to 4 active states and add auto-loop metadata

Revision ID: 0051_simplify_task_lifecycle_states
Revises: 0050_remove_runtime_cost_metering
Create Date: 2026-12-09
"""

from alembic import op
import sqlalchemy as sa

revision = "0051_simplify_task_lifecycle_states"
down_revision = "0050_remove_runtime_cost_metering"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("tasks", sa.Column("attention_reason", sa.Text(), nullable=True))
    op.add_column(
        "tasks",
        sa.Column(
            "auto_provisioned_agent",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
    )
    op.add_column("tasks", sa.Column("draft_skill_json", sa.JSON(), nullable=True))
    op.add_column("tasks", sa.Column("last_review_feedback", sa.Text(), nullable=True))

    # Map legacy unstarted / blocked / failed tasks into needs_attention so upgrades
    # never silently trigger runs for historical unstarted tasks.
    op.execute(
        """
        UPDATE tasks
        SET status = 'needs_attention',
            attention_reason = COALESCE(attention_reason, 'legacy_unstarted')
        WHERE status IN ('backlog', 'ready')
        """
    )
    op.execute(
        """
        UPDATE tasks
        SET status = 'needs_attention',
            attention_reason = COALESCE(attention_reason, status)
        WHERE status IN ('blocked', 'failed')
        """
    )


def downgrade() -> None:
    op.execute(
        """
        UPDATE tasks
        SET status = CASE
            WHEN attention_reason = 'legacy_unstarted' THEN 'backlog'
            WHEN attention_reason IN ('failed', 'execution_failed') THEN 'failed'
            ELSE 'blocked'
        END
        WHERE status = 'needs_attention'
        """
    )
    op.drop_column("tasks", "last_review_feedback")
    op.drop_column("tasks", "draft_skill_json")
    op.drop_column("tasks", "auto_provisioned_agent")
    op.drop_column("tasks", "attention_reason")
