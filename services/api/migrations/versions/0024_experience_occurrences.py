"""Add immutable per-Run observations for canonical Experiences.

Revision ID: 0024_experience_occurrences
Revises: 0023_experience_foundation
"""
import sqlalchemy as sa
from alembic import op

revision = "0024_experience_occurrences"
down_revision = "0023_experience_foundation"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "experience_occurrences",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("experience_id", sa.Uuid(), nullable=False),
        sa.Column("extraction_job_id", sa.Uuid(), nullable=False),
        sa.Column("source_run_id", sa.Uuid(), nullable=False),
        sa.Column("source_agent_id", sa.Uuid(), nullable=False),
        sa.Column("fingerprint", sa.String(64), nullable=False),
        sa.Column("observed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"], ["organizations.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["experience_id"], ["experiences.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["extraction_job_id"],
            ["experience_extraction_jobs.id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["source_run_id"], ["agent_runs.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["source_agent_id"], ["agent_instances.id"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("experience_id", "source_run_id"),
        sa.UniqueConstraint("id", "organization_id", "experience_id"),
    )
    op.create_index(
        "ix_experience_occurrences_org_run",
        "experience_occurrences",
        ["organization_id", "source_run_id"],
    )
    op.create_index(
        "ix_experience_occurrences_job_fingerprint",
        "experience_occurrences",
        ["extraction_job_id", "fingerprint"],
    )

    # Preserve each existing Experience as its first observed occurrence.
    # gen_random_uuid() is built into supported PostgreSQL versions.
    op.execute(
        sa.text(
            """
            INSERT INTO experience_occurrences (
                id,
                organization_id,
                experience_id,
                extraction_job_id,
                source_run_id,
                source_agent_id,
                fingerprint,
                observed_at,
                created_at
            )
            SELECT
                gen_random_uuid(),
                organization_id,
                id,
                extraction_job_id,
                source_run_id,
                source_agent_id,
                fingerprint,
                created_at,
                created_at
            FROM experiences
            """
        )
    )


def downgrade() -> None:
    op.drop_index(
        "ix_experience_occurrences_job_fingerprint",
        table_name="experience_occurrences",
    )
    op.drop_index(
        "ix_experience_occurrences_org_run",
        table_name="experience_occurrences",
    )
    op.drop_table("experience_occurrences")
