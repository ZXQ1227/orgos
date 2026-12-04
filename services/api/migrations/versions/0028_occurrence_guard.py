"""Enforce immutable Experience occurrence observations.

Revision ID: 0028_occurrence_guard
Revises: 0027_obs_schema_v1
"""
import sqlalchemy as sa
from alembic import op

revision = "0028_occurrence_guard"
down_revision = "0027_obs_schema_v1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_check_constraint(
        "ck_experience_occurrence_observation_version_hash",
        "experience_occurrences",
        "observation_schema_version >= 0 AND "
        "((observation_schema_version = 0 AND observation_hash IS NULL) OR "
        "(observation_schema_version > 0 AND observation_hash IS NOT NULL "
        "AND length(observation_hash) = 64))",
    )
    op.execute(
        sa.text(
            """
            CREATE OR REPLACE FUNCTION public.orgos_reject_experience_occurrence_update()
            RETURNS trigger
            LANGUAGE plpgsql
            AS 'BEGIN
                RAISE EXCEPTION ''ExperienceOccurrence rows are append-only''
                    USING ERRCODE = ''55000'';
            END;'
            """
        )
    )
    op.execute(
        sa.text(
            """
            CREATE TRIGGER trg_experience_occurrences_append_only
            BEFORE UPDATE ON public.experience_occurrences
            FOR EACH ROW
            EXECUTE FUNCTION public.orgos_reject_experience_occurrence_update()
            """
        )
    )
    installed = op.get_bind().scalar(
        sa.text(
            """
            SELECT EXISTS (
                SELECT 1
                FROM pg_trigger
                WHERE tgname = 'trg_experience_occurrences_append_only'
                  AND tgrelid = 'public.experience_occurrences'::regclass
                  AND NOT tgisinternal
            )
            """
        )
    )
    if not installed:
        raise RuntimeError("Experience occurrence append-only trigger was not installed")


def downgrade() -> None:
    op.execute(
        sa.text(
            "DROP TRIGGER IF EXISTS trg_experience_occurrences_append_only "
            "ON public.experience_occurrences"
        )
    )
    op.execute(
        sa.text(
            "DROP FUNCTION IF EXISTS public.orgos_reject_experience_occurrence_update()"
        )
    )
    op.drop_constraint(
        "ck_experience_occurrence_observation_version_hash",
        "experience_occurrences",
        type_="check",
    )
