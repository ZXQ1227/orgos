"""Add immutable, version-bound Experience assessment persistence.

Revision ID: 0030_experience_assessments
Revises: 0029_experience_fingerprint_v2
"""
import sqlalchemy as sa
from alembic import op

revision = "0030_experience_assessments"
down_revision = "0029_experience_fingerprint_v2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # A composite owner FK below requires a matching unique key. The ID is
    # already a primary key; this additionally makes tenant binding explicit.
    op.create_unique_constraint(
        "uq_experiences_id_organization",
        "experiences",
        ["id", "organization_id"],
    )
    op.create_table(
        "experience_assessments",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("experience_id", sa.Uuid(), nullable=False),
        sa.Column("experience_version", sa.Integer(), nullable=False),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("occurrence_set_hash", sa.String(64), nullable=False),
        sa.Column("assessment_schema_version", sa.Integer(), nullable=False),
        sa.Column("scoring_policy_version", sa.String(80), nullable=False),
        sa.Column("assessment_type", sa.String(24), nullable=False),
        sa.Column("assessment_hash", sa.String(64), nullable=False),
        sa.Column("score", sa.Integer(), nullable=False),
        sa.Column("dimension_scores_json", sa.JSON(), nullable=False),
        sa.Column("signals_json", sa.JSON(), nullable=False),
        sa.Column("evidence_snapshot_json", sa.JSON(), nullable=False),
        sa.Column("integrity_status", sa.String(16), nullable=False),
        sa.Column("assessed_by_type", sa.String(16), nullable=False),
        sa.Column("assessed_by_id", sa.String(200), nullable=False),
        sa.Column(
            "assessed_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint(
            "experience_version > 0 AND assessment_schema_version > 0",
            name="ck_experience_assessments_positive_versions",
        ),
        sa.CheckConstraint(
            "length(content_hash) = 64 AND length(occurrence_set_hash) = 64 "
            "AND length(assessment_hash) = 64",
            name="ck_experience_assessments_hash_lengths",
        ),
        sa.CheckConstraint(
            "score >= 0 AND score <= 100",
            name="ck_experience_assessments_score_range",
        ),
        sa.CheckConstraint(
            "integrity_status IN ('verified', 'incomplete', 'failed')",
            name="ck_experience_assessments_integrity_status",
        ),
        sa.CheckConstraint(
            "assessment_type IN ('deterministic')",
            name="ck_experience_assessments_type",
        ),
        sa.CheckConstraint(
            "assessed_by_type IN ('system', 'human')",
            name="ck_experience_assessments_assessor_type",
        ),
        sa.CheckConstraint(
            "length(trim(scoring_policy_version)) > 0 AND length(trim(assessed_by_id)) > 0",
            name="ck_experience_assessments_provenance_nonempty",
        ),
        sa.ForeignKeyConstraint(
            ["experience_id", "organization_id"],
            ["experiences.id", "experiences.organization_id"],
            ondelete="CASCADE",
            name="fk_experience_assessments_experience_owner",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "organization_id",
            "experience_id",
            "experience_version",
            "content_hash",
            "occurrence_set_hash",
            "assessment_schema_version",
            "scoring_policy_version",
            name="uq_experience_assessments_target_policy",
        ),
    )
    op.create_index(
        "ix_experience_assessments_owner_history",
        "experience_assessments",
        ["organization_id", "experience_id", "assessed_at"],
    )

    # Assessments may be removed only through the owning Experience's
    # retention/cascade path. Direct updates are rejected at the DB boundary.
    op.execute(
        sa.text(
            """
            CREATE OR REPLACE FUNCTION public.orgos_reject_experience_assessment_update()
            RETURNS trigger
            LANGUAGE plpgsql
            AS 'BEGIN
                RAISE EXCEPTION ''ExperienceAssessment rows are immutable''
                    USING ERRCODE = ''55000'';
            END;'
            """
        )
    )
    op.execute(
        sa.text(
            """
            CREATE TRIGGER trg_experience_assessments_immutable
            BEFORE UPDATE ON public.experience_assessments
            FOR EACH ROW
            EXECUTE FUNCTION public.orgos_reject_experience_assessment_update()
            """
        )
    )
    installed = op.get_bind().scalar(
        sa.text(
            """
            SELECT EXISTS (
                SELECT 1
                FROM pg_trigger
                WHERE tgname = 'trg_experience_assessments_immutable'
                  AND tgrelid = 'public.experience_assessments'::regclass
                  AND NOT tgisinternal
            )
            """
        )
    )
    if not installed:
        raise RuntimeError("Experience assessment immutability trigger was not installed")


def downgrade() -> None:
    op.execute(
        sa.text(
            "DROP TRIGGER IF EXISTS trg_experience_assessments_immutable "
            "ON public.experience_assessments"
        )
    )
    op.execute(
        sa.text(
            "DROP FUNCTION IF EXISTS public.orgos_reject_experience_assessment_update()"
        )
    )
    op.drop_index(
        "ix_experience_assessments_owner_history",
        table_name="experience_assessments",
    )
    op.drop_table("experience_assessments")
    op.drop_constraint(
        "uq_experiences_id_organization",
        "experiences",
        type_="unique",
    )
