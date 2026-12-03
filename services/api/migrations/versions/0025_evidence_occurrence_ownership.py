"""Attach Evidence references to their specific Run occurrence.

Revision ID: 0025_evidence_occurrence_ownership
Revises: 0024_experience_occurrences
"""
import sqlalchemy as sa
from alembic import op

revision = "0025_evidence_occurrence_ownership"
down_revision = "0024_experience_occurrences"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "experience_evidence_refs",
        sa.Column("occurrence_id", sa.Uuid(), nullable=True),
    )

    # Each Experience has exactly one initial occurrence at this migration
    # boundary. Backfill preserves the original Experience/Evidence pairing.
    op.execute(
        sa.text(
            """
            UPDATE experience_evidence_refs AS evidence
            SET occurrence_id = occurrence.id
            FROM experience_occurrences AS occurrence
            WHERE occurrence.experience_id = evidence.experience_id
              AND occurrence.organization_id = evidence.organization_id
            """
        )
    )
    op.execute(
        sa.text(
            """
            DO $$
            BEGIN
                IF EXISTS (
                    SELECT 1
                    FROM experience_evidence_refs
                    WHERE occurrence_id IS NULL
                ) THEN
                    RAISE EXCEPTION
                        'Evidence occurrence backfill incomplete; refusing NOT NULL';
                END IF;
            END
            $$;
            """
        )
    )

    op.alter_column(
        "experience_evidence_refs",
        "occurrence_id",
        existing_type=sa.Uuid(),
        nullable=False,
    )
    op.drop_constraint(
        "experience_evidence_refs_experience_id_source_type_source_id_key",
        "experience_evidence_refs",
        type_="unique",
    )
    op.create_foreign_key(
        "fk_experience_evidence_refs_occurrence_owner",
        "experience_evidence_refs",
        "experience_occurrences",
        ["occurrence_id", "organization_id", "experience_id"],
        ["id", "organization_id", "experience_id"],
        ondelete="CASCADE",
    )
    op.create_unique_constraint(
        "uq_experience_evidence_occurrence_source",
        "experience_evidence_refs",
        ["occurrence_id", "source_type", "source_id"],
    )


def downgrade() -> None:
    op.drop_constraint(
        "uq_experience_evidence_occurrence_source",
        "experience_evidence_refs",
        type_="unique",
    )
    op.drop_constraint(
        "fk_experience_evidence_refs_occurrence_owner",
        "experience_evidence_refs",
        type_="foreignkey",
    )
    op.create_unique_constraint(
        "experience_evidence_refs_experience_id_source_type_source_id_key",
        "experience_evidence_refs",
        ["experience_id", "source_type", "source_id"],
    )
    op.drop_column("experience_evidence_refs", "occurrence_id")
