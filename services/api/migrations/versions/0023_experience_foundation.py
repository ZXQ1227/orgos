"""Create the first personal experience and extraction-job foundation.

Revision ID: 0023_experience_foundation
Revises: 0022_sandbox_output_contract
"""
import sqlalchemy as sa
from alembic import op

revision = "0023_experience_foundation"
down_revision = "0022_sandbox_output_contract"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "experience_extraction_jobs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("source_run_id", sa.Uuid(), nullable=False),
        sa.Column("source_agent_id", sa.Uuid(), nullable=False),
        sa.Column("owner_issuer", sa.String(120), nullable=False),
        sa.Column("owner_subject_id", sa.String(200), nullable=False),
        sa.Column("owner_actor_type", sa.String(24), nullable=False),
        sa.Column("requested_by", sa.String(200), nullable=False),
        sa.Column("extractor_version", sa.String(40), nullable=False),
        sa.Column("status", sa.String(24), server_default="queued", nullable=False),
        sa.Column("idempotency_key", sa.String(160), nullable=False),
        sa.Column("attempt_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("max_attempts", sa.Integer(), server_default="3", nullable=False),
        sa.Column("lease_owner", sa.String(200), nullable=True),
        sa.Column("lease_generation", sa.BigInteger(), server_default="0", nullable=False),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("next_attempt_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("error_code", sa.String(100), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("status IN ('queued', 'running', 'completed', 'failed', 'cancelled')"),
        sa.CheckConstraint("attempt_count >= 0 AND max_attempts > 0"),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["source_run_id"], ["agent_runs.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["source_agent_id"], ["agent_instances.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("organization_id", "idempotency_key"),
        sa.UniqueConstraint("organization_id", "source_run_id", "extractor_version"),
    )
    op.create_index(
        "ix_experience_jobs_claim", "experience_extraction_jobs",
        ["status", "next_attempt_at", "created_at"],
    )
    op.create_index(
        "ix_experience_jobs_lease", "experience_extraction_jobs",
        ["status", "lease_expires_at"],
    )

    op.create_table(
        "experiences",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("extraction_job_id", sa.Uuid(), nullable=False),
        sa.Column("source_run_id", sa.Uuid(), nullable=False),
        sa.Column("source_agent_id", sa.Uuid(), nullable=False),
        sa.Column("owner_issuer", sa.String(120), nullable=False),
        sa.Column("owner_subject_id", sa.String(200), nullable=False),
        sa.Column("owner_actor_type", sa.String(24), nullable=False),
        sa.Column("experience_type", sa.String(40), nullable=False),
        sa.Column("title", sa.String(240), nullable=False),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("details_json", sa.JSON(), server_default=sa.text("'{}'"), nullable=False),
        sa.Column("confidence", sa.Float(), nullable=False),
        sa.Column("status", sa.String(24), server_default="pending_review", nullable=False),
        sa.Column("fingerprint", sa.String(64), nullable=False),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("extractor_version", sa.String(40), nullable=False),
        sa.Column("version", sa.Integer(), server_default="1", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint(
            "experience_type IN ('execution_pattern', 'tool_usage_pattern', 'failure_pattern', 'decision_pattern')"
        ),
        sa.CheckConstraint("status IN ('pending_review', 'accepted', 'rejected', 'archived')"),
        sa.CheckConstraint("confidence >= 0 AND confidence <= 1"),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["extraction_job_id"], ["experience_extraction_jobs.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["source_run_id"], ["agent_runs.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["source_agent_id"], ["agent_instances.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("extraction_job_id", "fingerprint"),
    )
    op.create_index(
        "ix_experiences_owner_created", "experiences",
        ["organization_id", "owner_issuer", "owner_subject_id", "created_at"],
    )
    op.create_index(
        "ix_experiences_agent_status", "experiences",
        ["organization_id", "source_agent_id", "status"],
    )

    op.create_table(
        "experience_evidence_refs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("experience_id", sa.Uuid(), nullable=False),
        sa.Column("source_type", sa.String(40), nullable=False),
        sa.Column("source_id", sa.Uuid(), nullable=False),
        sa.Column("source_event_type", sa.String(100), nullable=True),
        sa.Column("source_hash", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint(
            "source_type IN ('agent_run', 'agent_run_event', 'agent_run_deliverable', 'agent_tool_call')"
        ),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["experience_id"], ["experiences.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("experience_id", "source_type", "source_id"),
    )
    op.create_index(
        "ix_experience_evidence_org_source", "experience_evidence_refs",
        ["organization_id", "source_type", "source_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_experience_evidence_org_source", table_name="experience_evidence_refs")
    op.drop_table("experience_evidence_refs")
    op.drop_index("ix_experiences_agent_status", table_name="experiences")
    op.drop_index("ix_experiences_owner_created", table_name="experiences")
    op.drop_table("experiences")
    op.drop_index("ix_experience_jobs_lease", table_name="experience_extraction_jobs")
    op.drop_index("ix_experience_jobs_claim", table_name="experience_extraction_jobs")
    op.drop_table("experience_extraction_jobs")
