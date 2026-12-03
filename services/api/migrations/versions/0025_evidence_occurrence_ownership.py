"""Attach Evidence references to their specific Run occurrence.

Revision ID: 0025_evidence_occurrence
Revises: 0024_experience_occurrences
"""
import sqlalchemy as sa
from alembic import op

revision = "0025_evidence_occurrence"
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
    # Resolve the original unnamed PostgreSQL constraint through schema
    # inspection instead of depending on PostgreSQL's truncated auto-name.
    legacy_constraint = next(
        (
            constraint["name"]
            for constraint in sa.inspect(op.get_bind()).get_unique_constraints(
                "experience_evidence_refs"
            )
            if constraint["column_names"]
            == ["experience_id", "source_type", "source_id"]
        ),
        None,
    )
    if legacy_constraint is None:
        raise RuntimeError(
            "Expected legacy Experience-scoped Evidence uniqueness constraint not found"
        )
    op.drop_constraint(
        legacy_constraint,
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
    # Resolve the live database name by its constrained columns. This mirrors
    # the upgrade path and avoids assuming how the active naming convention
    # materialized the explicitly requested constraint name.
    occurrence_constraint = next(
        (
            constraint["name"]
            for constraint in sa.inspect(op.get_bind()).get_unique_constraints(
                "experience_evidence_refs"
            )
            if constraint["column_names"]
            == ["occurrence_id", "source_type", "source_id"]
        ),
        None,
    )
    if occurrence_constraint is None:
        raise RuntimeError(
            "Expected occurrence-scoped Evidence uniqueness constraint not found"
        )
    op.drop_constraint(
        occurrence_constraint,
        "experience_evidence_refs",
        type_="unique",
    )
    occurrence_fk = next(
        (
            constraint["name"]
            for constraint in sa.inspect(op.get_bind()).get_foreign_keys(
                "experience_evidence_refs"
            )
            if constraint["constrained_columns"]
            == ["occurrence_id", "organization_id", "experience_id"]
            and constraint["referred_table"] == "experience_occurrences"
            and constraint["referred_columns"]
            == ["id", "organization_id", "experience_id"]
        ),
        None,
    )
    if occurrence_fk is None:
        raise RuntimeError(
            "Expected Evidence-to-Occurrence ownership foreign key not found"
        )
    op.drop_constraint(
        occurrence_fk,
        "experience_evidence_refs",
        type_="foreignkey",
    )
    op.create_unique_constraint(
        "uq_experience_evidence_legacy_source",
        "experience_evidence_refs",
        ["experience_id", "source_type", "source_id"],
    )
    op.drop_column("experience_evidence_refs", "occurrence_id")
