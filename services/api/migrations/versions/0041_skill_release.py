"""Add immutable provenance-pinned Skill Release artifacts.

Revision ID: 0041_skill_release
Revises: 0040_candidate_evaluation_review
"""

import sqlalchemy as sa
from alembic import op

revision = "0041_skill_release"
down_revision = "0040_candidate_evaluation_review"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_unique_constraint(
        "uq_candidate_evaluation_reviews_id_org_evaluation",
        "skill_candidate_evaluation_reviews",
        ["id", "organization_id", "evaluation_id"],
    )
    op.create_table(
        "skill_releases",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("candidate_id", sa.Uuid(), nullable=False),
        sa.Column("revision_id", sa.Uuid(), nullable=False),
        sa.Column("candidate_revision", sa.Integer(), nullable=False),
        sa.Column("evaluation_id", sa.Uuid(), nullable=False),
        sa.Column("report_id", sa.Uuid(), nullable=False),
        sa.Column("review_id", sa.Uuid(), nullable=False),
        sa.Column("source_agent_id", sa.Uuid(), nullable=False),
        sa.Column("skill_code", sa.String(100), nullable=False),
        sa.Column("release_version", sa.Integer(), nullable=False),
        sa.Column("candidate_content_hash", sa.String(64), nullable=False),
        sa.Column("evaluation_result_hash", sa.String(64), nullable=False),
        sa.Column("report_hash", sa.String(64), nullable=False),
        sa.Column("release_schema_version", sa.Integer(), nullable=False),
        sa.Column("release_payload", sa.JSON(), nullable=False),
        sa.Column("release_hash", sa.String(64), nullable=False),
        sa.Column("release_notes", sa.Text(), nullable=True),
        sa.Column("idempotency_key", sa.String(160), nullable=False),
        sa.Column("request_hash", sa.String(64), nullable=False),
        sa.Column("created_by_issuer", sa.String(120), nullable=False),
        sa.Column("created_by_subject_id", sa.String(200), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint(
            "release_version > 0 AND release_schema_version > 0 "
            "AND length(candidate_content_hash) = 64 "
            "AND length(evaluation_result_hash) = 64 "
            "AND length(report_hash) = 64 AND length(release_hash) = 64",
            name="ck_skill_releases_version_hashes",
        ),
        sa.CheckConstraint(
            "length(idempotency_key) BETWEEN 8 AND 160 "
            "AND idempotency_key = btrim(idempotency_key) "
            "AND length(request_hash) = 64",
            name="ck_skill_releases_idempotency",
        ),
        sa.CheckConstraint(
            "length(trim(skill_code)) BETWEEN 1 AND 100 "
            "AND length(trim(created_by_issuer)) > 0 "
            "AND length(trim(created_by_subject_id)) > 0",
            name="ck_skill_releases_identity",
        ),
        sa.ForeignKeyConstraint(
            ["candidate_id", "organization_id"],
            ["skill_candidates.id", "skill_candidates.organization_id"],
            ondelete="RESTRICT",
            name="fk_skill_releases_candidate",
        ),
        sa.ForeignKeyConstraint(
            ["revision_id", "organization_id", "candidate_id", "candidate_revision"],
            [
                "skill_candidate_revisions.id",
                "skill_candidate_revisions.organization_id",
                "skill_candidate_revisions.candidate_id",
                "skill_candidate_revisions.revision",
            ],
            ondelete="RESTRICT",
            name="fk_skill_releases_revision",
        ),
        sa.ForeignKeyConstraint(
            ["evaluation_id", "organization_id"],
            ["skill_candidate_evaluations.id", "skill_candidate_evaluations.organization_id"],
            ondelete="RESTRICT",
            name="fk_skill_releases_evaluation",
        ),
        sa.ForeignKeyConstraint(
            ["report_id", "organization_id", "evaluation_id"],
            [
                "skill_candidate_evaluation_reports.id",
                "skill_candidate_evaluation_reports.organization_id",
                "skill_candidate_evaluation_reports.evaluation_id",
            ],
            ondelete="RESTRICT",
            name="fk_skill_releases_report",
        ),
        sa.ForeignKeyConstraint(
            ["review_id", "organization_id", "evaluation_id"],
            [
                "skill_candidate_evaluation_reviews.id",
                "skill_candidate_evaluation_reviews.organization_id",
                "skill_candidate_evaluation_reviews.evaluation_id",
            ],
            ondelete="RESTRICT",
            name="fk_skill_releases_review",
        ),
        sa.ForeignKeyConstraint(
            ["source_agent_id", "organization_id"],
            ["agent_instances.id", "agent_instances.organization_id"],
            ondelete="RESTRICT",
            name="fk_skill_releases_source_agent",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "organization_id", "candidate_id", "release_version",
            name="uq_skill_releases_candidate_version",
        ),
        sa.UniqueConstraint("evaluation_id", name="uq_skill_releases_evaluation"),
        sa.UniqueConstraint(
            "organization_id", "idempotency_key",
            name="uq_skill_releases_org_idempotency",
        ),
        sa.UniqueConstraint("id", "organization_id", name="uq_skill_releases_id_org"),
    )
    op.create_index(
        "ix_skill_releases_candidate_history",
        "skill_releases",
        ["organization_id", "candidate_id", "created_at"],
    )
    op.create_index(
        "ix_skill_releases_agent_created",
        "skill_releases",
        ["organization_id", "source_agent_id", "created_at"],
    )
    op.execute(
        """
        CREATE FUNCTION prevent_skill_release_mutation()
        RETURNS trigger AS $skill_release$
        BEGIN
            RAISE EXCEPTION 'Skill Release artifacts are immutable';
        END;
        $skill_release$ LANGUAGE plpgsql
        """
    )
    op.execute(
        "CREATE TRIGGER trg_skill_releases_immutable "
        "BEFORE UPDATE OR DELETE ON skill_releases "
        "FOR EACH ROW EXECUTE FUNCTION prevent_skill_release_mutation()"
    )


def downgrade() -> None:
    bind = op.get_bind()
    has_history = bind.execute(
        sa.text("SELECT EXISTS (SELECT 1 FROM skill_releases)")
    ).scalar_one()
    if has_history:
        raise RuntimeError(
            "Cannot downgrade Skill Release while immutable Release history exists."
        )
    op.execute(
        "DROP TRIGGER IF EXISTS trg_skill_releases_immutable ON skill_releases"
    )
    op.execute("DROP FUNCTION IF EXISTS prevent_skill_release_mutation()")
    op.drop_index("ix_skill_releases_agent_created", table_name="skill_releases")
    op.drop_index("ix_skill_releases_candidate_history", table_name="skill_releases")
    op.drop_table("skill_releases")
    op.drop_constraint(
        "uq_candidate_evaluation_reviews_id_org_evaluation",
        "skill_candidate_evaluation_reviews",
        type_="unique",
    )
