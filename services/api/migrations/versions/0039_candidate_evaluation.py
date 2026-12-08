"""Add isolated, version-pinned Skill Candidate Evaluation aggregates.

Revision ID: 0039_candidate_evaluation
Revises: 0038_candidate_lifecycle
"""
import sqlalchemy as sa
from alembic import op

revision = "0039_candidate_evaluation"
down_revision = "0038_candidate_lifecycle"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "skill_candidate_evaluations",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("candidate_id", sa.Uuid(), nullable=False),
        sa.Column("revision_id", sa.Uuid(), nullable=False),
        sa.Column("candidate_revision", sa.Integer(), nullable=False),
        sa.Column("candidate_content_hash", sa.String(64), nullable=False),
        sa.Column("suite_version", sa.String(80), nullable=False),
        sa.Column("suite_hash", sa.String(64), nullable=False),
        sa.Column("fixture_set_hash", sa.String(64), nullable=False),
        sa.Column("status", sa.String(24), nullable=False, server_default="queued"),
        sa.Column("idempotency_key", sa.String(160), nullable=False),
        sa.Column("request_hash", sa.String(64), nullable=False),
        sa.Column("attempt_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("max_attempts", sa.Integer(), nullable=False, server_default="3"),
        sa.Column("lease_owner", sa.String(200), nullable=True),
        sa.Column("lease_generation", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("next_attempt_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("result_json", sa.JSON(), nullable=True),
        sa.Column("result_hash", sa.String(64), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint(
            "status IN ('queued', 'running', 'retry_wait', 'passed', 'failed', "
            "'inconclusive', 'invalidated')",
            name="ck_skill_candidate_evaluations_status",
        ),
        sa.CheckConstraint(
            "attempt_count >= 0 AND max_attempts BETWEEN 1 AND 5 AND lease_generation >= 0",
            name="ck_skill_candidate_evaluations_attempts",
        ),
        sa.CheckConstraint(
            "length(idempotency_key) BETWEEN 8 AND 160 "
            "AND idempotency_key = btrim(idempotency_key) AND length(request_hash) = 64",
            name="ck_skill_candidate_evaluations_idempotency",
        ),
        sa.CheckConstraint(
            "length(candidate_content_hash) = 64 AND length(suite_hash) = 64 "
            "AND length(fixture_set_hash) = 64",
            name="ck_skill_candidate_evaluations_hashes",
        ),
        sa.CheckConstraint(
            "(status = 'running' AND lease_owner IS NOT NULL AND lease_expires_at IS NOT NULL) "
            "OR (status <> 'running' AND lease_owner IS NULL AND lease_expires_at IS NULL)",
            name="ck_skill_candidate_evaluations_lease",
        ),
        sa.CheckConstraint(
            "(status IN ('passed', 'failed', 'inconclusive', 'invalidated') "
            "AND result_json IS NOT NULL AND result_hash IS NOT NULL AND completed_at IS NOT NULL) "
            "OR (status IN ('queued', 'running', 'retry_wait') "
            "AND result_json IS NULL AND result_hash IS NULL AND completed_at IS NULL)",
            name="ck_skill_candidate_evaluations_terminal_result",
        ),
        sa.ForeignKeyConstraint(
            ["candidate_id", "organization_id"],
            ["skill_candidates.id", "skill_candidates.organization_id"],
            ondelete="CASCADE",
            name="fk_skill_candidate_evaluations_candidate",
        ),
        sa.ForeignKeyConstraint(
            ["revision_id", "organization_id", "candidate_id", "candidate_revision"],
            [
                "skill_candidate_revisions.id",
                "skill_candidate_revisions.organization_id",
                "skill_candidate_revisions.candidate_id",
                "skill_candidate_revisions.revision",
            ],
            ondelete="CASCADE",
            name="fk_skill_candidate_evaluations_revision",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "id", "organization_id",
            name="uq_skill_candidate_evaluations_id_org",
        ),
        sa.UniqueConstraint(
            "organization_id", "candidate_id", "idempotency_key",
            name="uq_skill_candidate_evaluations_idempotency",
        ),
    )
    op.create_index(
        "ix_skill_candidate_evaluations_queue",
        "skill_candidate_evaluations",
        ["status", "next_attempt_at", "created_at"],
    )
    op.create_index(
        "ix_skill_candidate_evaluations_candidate_history",
        "skill_candidate_evaluations",
        ["organization_id", "candidate_id", "created_at"],
    )

    op.create_table(
        "skill_candidate_evaluation_checks",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("evaluation_id", sa.Uuid(), nullable=False),
        sa.Column("check_key", sa.String(120), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("diagnostic_code", sa.String(120), nullable=False),
        sa.Column("input_hash", sa.String(64), nullable=False),
        sa.Column("output_hash", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint(
            "status IN ('passed', 'failed')",
            name="ck_skill_candidate_evaluation_checks_status",
        ),
        sa.CheckConstraint(
            "length(check_key) BETWEEN 1 AND 120 AND "
            "length(diagnostic_code) BETWEEN 1 AND 120",
            name="ck_skill_candidate_evaluation_checks_key",
        ),
        sa.ForeignKeyConstraint(
            ["evaluation_id", "organization_id"],
            [
                "skill_candidate_evaluations.id",
                "skill_candidate_evaluations.organization_id",
            ],
            ondelete="CASCADE",
            name="fk_skill_candidate_evaluation_checks_evaluation",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "evaluation_id", "check_key",
            name="uq_skill_candidate_evaluation_checks_key",
        ),
    )
    op.create_index(
        "ix_skill_candidate_evaluation_checks_org",
        "skill_candidate_evaluation_checks",
        ["organization_id", "evaluation_id"],
    )

    op.execute(
        """
        CREATE FUNCTION prevent_candidate_evaluation_check_update()
        RETURNS trigger AS $$
        BEGIN
            RAISE EXCEPTION 'Candidate Evaluation check records are immutable';
        END;
        $$ LANGUAGE plpgsql
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_candidate_evaluation_checks_immutable
        BEFORE UPDATE ON skill_candidate_evaluation_checks
        FOR EACH ROW EXECUTE FUNCTION prevent_candidate_evaluation_check_update()
        """
    )
    op.execute(
        """
        CREATE FUNCTION prevent_terminal_candidate_evaluation_update()
        RETURNS trigger AS $$
        BEGIN
            IF OLD.status IN ('passed', 'failed', 'inconclusive', 'invalidated') THEN
                RAISE EXCEPTION 'Terminal Candidate Evaluation records are immutable';
            END IF;
            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_candidate_evaluation_terminal_immutable
        BEFORE UPDATE ON skill_candidate_evaluations
        FOR EACH ROW EXECUTE FUNCTION prevent_terminal_candidate_evaluation_update()
        """
    )


def downgrade() -> None:
    bind = op.get_bind()
    has_evaluation_history = bind.execute(
        sa.text("SELECT EXISTS (SELECT 1 FROM skill_candidate_evaluations)")
    ).scalar_one()
    if has_evaluation_history:
        raise RuntimeError(
            "Cannot downgrade Candidate Evaluation while immutable evaluation history exists."
        )

    op.execute(
        "DROP TRIGGER IF EXISTS trg_candidate_evaluation_terminal_immutable "
        "ON skill_candidate_evaluations"
    )
    op.execute("DROP FUNCTION IF EXISTS prevent_terminal_candidate_evaluation_update()")
    op.execute(
        "DROP TRIGGER IF EXISTS trg_candidate_evaluation_checks_immutable "
        "ON skill_candidate_evaluation_checks"
    )
    op.execute("DROP FUNCTION IF EXISTS prevent_candidate_evaluation_check_update()")
    op.drop_index(
        "ix_skill_candidate_evaluation_checks_org",
        table_name="skill_candidate_evaluation_checks",
    )
    op.drop_table("skill_candidate_evaluation_checks")
    op.drop_index(
        "ix_skill_candidate_evaluations_candidate_history",
        table_name="skill_candidate_evaluations",
    )
    op.drop_index(
        "ix_skill_candidate_evaluations_queue",
        table_name="skill_candidate_evaluations",
    )
    op.drop_table("skill_candidate_evaluations")
