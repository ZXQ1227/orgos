"""Add immutable Candidate Evaluation reports and final human decisions.

Revision ID: 0040_candidate_evaluation_review
Revises: 0039_candidate_evaluation
"""
import sqlalchemy as sa
from alembic import op

revision = "0040_candidate_evaluation_review"
down_revision = "0039_candidate_evaluation"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "skill_candidate_evaluation_reports",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("evaluation_id", sa.Uuid(), nullable=False),
        sa.Column("candidate_id", sa.Uuid(), nullable=False),
        sa.Column("revision_id", sa.Uuid(), nullable=False),
        sa.Column("candidate_revision", sa.Integer(), nullable=False),
        sa.Column("candidate_content_hash", sa.String(64), nullable=False),
        sa.Column("evaluation_result_hash", sa.String(64), nullable=False),
        sa.Column("report_schema_version", sa.Integer(), nullable=False),
        sa.Column("report_json", sa.JSON(), nullable=False),
        sa.Column("report_hash", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint(
            "report_schema_version > 0 AND length(report_hash) = 64 "
            "AND length(candidate_content_hash) = 64 AND length(evaluation_result_hash) = 64",
            name="ck_candidate_evaluation_reports_version_hash",
        ),
        sa.ForeignKeyConstraint(
            ["evaluation_id", "organization_id"],
            ["skill_candidate_evaluations.id", "skill_candidate_evaluations.organization_id"],
            ondelete="CASCADE",
            name="fk_candidate_evaluation_reports_evaluation",
        ),
        sa.ForeignKeyConstraint(
            ["candidate_id", "organization_id"],
            ["skill_candidates.id", "skill_candidates.organization_id"],
            ondelete="CASCADE",
            name="fk_candidate_evaluation_reports_candidate",
        ),
        sa.ForeignKeyConstraint(
            ["revision_id", "organization_id", "candidate_id", "candidate_revision"],
            [
                "skill_candidate_revisions.id", "skill_candidate_revisions.organization_id",
                "skill_candidate_revisions.candidate_id", "skill_candidate_revisions.revision",
            ],
            ondelete="CASCADE",
            name="fk_candidate_evaluation_reports_revision",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("evaluation_id", name="uq_candidate_evaluation_reports_evaluation"),
        sa.UniqueConstraint(
            "id", "organization_id", "evaluation_id",
            name="uq_candidate_evaluation_reports_id_org_evaluation",
        ),
    )
    op.create_index(
        "ix_candidate_evaluation_reports_org_created",
        "skill_candidate_evaluation_reports", ["organization_id", "created_at"],
    )

    op.create_table(
        "skill_candidate_evaluation_reviews",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("evaluation_id", sa.Uuid(), nullable=False),
        sa.Column("report_id", sa.Uuid(), nullable=False),
        sa.Column("candidate_id", sa.Uuid(), nullable=False),
        sa.Column("revision_id", sa.Uuid(), nullable=False),
        sa.Column("candidate_revision", sa.Integer(), nullable=False),
        sa.Column("candidate_content_hash", sa.String(64), nullable=False),
        sa.Column("report_hash", sa.String(64), nullable=False),
        sa.Column("decision", sa.String(32), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("owner_issuer", sa.String(120), nullable=False),
        sa.Column("owner_subject_id", sa.String(200), nullable=False),
        sa.Column("reviewer_issuer", sa.String(120), nullable=False),
        sa.Column("reviewer_subject_id", sa.String(200), nullable=False),
        sa.Column("idempotency_key", sa.String(160), nullable=False),
        sa.Column("request_hash", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint(
            "decision IN ('approved_for_release', 'changes_requested', 'rejected')",
            name="ck_candidate_evaluation_reviews_decision",
        ),
        sa.CheckConstraint(
            "length(trim(reviewer_issuer)) > 0 AND length(trim(reviewer_subject_id)) > 0 "
            "AND length(trim(owner_issuer)) > 0 AND length(trim(owner_subject_id)) > 0 "
            "AND (reviewer_issuer <> owner_issuer OR reviewer_subject_id <> owner_subject_id)",
            name="ck_candidate_evaluation_reviews_distinct_humans",
        ),
        sa.CheckConstraint(
            "decision = 'approved_for_release' OR length(trim(coalesce(reason, ''))) > 0",
            name="ck_candidate_evaluation_reviews_reason",
        ),
        sa.CheckConstraint(
            "length(idempotency_key) BETWEEN 8 AND 160 "
            "AND idempotency_key = btrim(idempotency_key) "
            "AND length(request_hash) = 64 AND length(report_hash) = 64 "
            "AND length(candidate_content_hash) = 64",
            name="ck_candidate_evaluation_reviews_hashes_idempotency",
        ),
        sa.ForeignKeyConstraint(
            ["evaluation_id", "organization_id"],
            ["skill_candidate_evaluations.id", "skill_candidate_evaluations.organization_id"],
            ondelete="CASCADE",
            name="fk_candidate_evaluation_reviews_evaluation",
        ),
        sa.ForeignKeyConstraint(
            ["report_id", "organization_id", "evaluation_id"],
            [
                "skill_candidate_evaluation_reports.id",
                "skill_candidate_evaluation_reports.organization_id",
                "skill_candidate_evaluation_reports.evaluation_id",
            ],
            ondelete="CASCADE",
            name="fk_candidate_evaluation_reviews_report",
        ),
        sa.ForeignKeyConstraint(
            ["candidate_id", "organization_id"],
            ["skill_candidates.id", "skill_candidates.organization_id"],
            ondelete="CASCADE",
            name="fk_candidate_evaluation_reviews_candidate",
        ),
        sa.ForeignKeyConstraint(
            ["revision_id", "organization_id", "candidate_id", "candidate_revision"],
            [
                "skill_candidate_revisions.id", "skill_candidate_revisions.organization_id",
                "skill_candidate_revisions.candidate_id", "skill_candidate_revisions.revision",
            ],
            ondelete="CASCADE",
            name="fk_candidate_evaluation_reviews_revision",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("evaluation_id", name="uq_candidate_evaluation_reviews_evaluation"),
        sa.UniqueConstraint(
            "organization_id", "evaluation_id", "idempotency_key",
            name="uq_candidate_evaluation_reviews_idempotency",
        ),
    )
    op.create_index(
        "ix_candidate_evaluation_reviews_candidate_history",
        "skill_candidate_evaluation_reviews",
        ["organization_id", "candidate_id", "created_at"],
    )

    op.execute(
        """
        CREATE FUNCTION prevent_candidate_evaluation_review_update()
        RETURNS trigger AS $candidate_review$
        BEGIN
            RAISE EXCEPTION 'Candidate Evaluation report and review records are immutable';
        END;
        $candidate_review$ LANGUAGE plpgsql
        """
    )
    for table, trigger in (
        ("skill_candidate_evaluation_reports", "trg_candidate_evaluation_reports_immutable"),
        ("skill_candidate_evaluation_reviews", "trg_candidate_evaluation_reviews_immutable"),
    ):
        op.execute(
            f"CREATE TRIGGER {trigger} BEFORE UPDATE ON {table} "
            "FOR EACH ROW EXECUTE FUNCTION prevent_candidate_evaluation_review_update()"
        )


def downgrade() -> None:
    bind = op.get_bind()
    has_history = bind.execute(sa.text(
        "SELECT EXISTS (SELECT 1 FROM skill_candidate_evaluation_reports) "
        "OR EXISTS (SELECT 1 FROM skill_candidate_evaluation_reviews)"
    )).scalar_one()
    if has_history:
        raise RuntimeError(
            "Cannot downgrade Candidate Evaluation review while immutable review history exists."
        )
    op.execute(
        "DROP TRIGGER IF EXISTS trg_candidate_evaluation_reviews_immutable "
        "ON skill_candidate_evaluation_reviews"
    )
    op.execute(
        "DROP TRIGGER IF EXISTS trg_candidate_evaluation_reports_immutable "
        "ON skill_candidate_evaluation_reports"
    )
    op.execute("DROP FUNCTION IF EXISTS prevent_candidate_evaluation_review_update()")
    op.drop_index(
        "ix_candidate_evaluation_reviews_candidate_history",
        table_name="skill_candidate_evaluation_reviews",
    )
    op.drop_table("skill_candidate_evaluation_reviews")
    op.drop_index(
        "ix_candidate_evaluation_reports_org_created",
        table_name="skill_candidate_evaluation_reports",
    )
    op.drop_table("skill_candidate_evaluation_reports")
