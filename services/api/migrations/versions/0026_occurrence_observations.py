"""Add bounded observation payloads to Experience occurrences.

Revision ID: 0026_occurrence_observations
Revises: 0025_evidence_occurrence
"""
import sqlalchemy as sa
from alembic import op

revision = "0026_occurrence_observations"
down_revision = "0025_evidence_occurrence"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "experience_occurrences",
        sa.Column("observation_json", sa.JSON(), nullable=True),
    )
    op.add_column(
        "experience_occurrences",
        sa.Column("observation_hash", sa.String(length=64), nullable=True),
    )

    # Historical Experience details were emitted by the deterministic extractor,
    # whose payload is already restricted to the CE-1 allowlisted metadata.
    # Preserve the exact historical observation; do not invent a hash algorithm
    # or silently rewrite legacy Experience content during this migration.
    op.execute(
        sa.text(
            """
            UPDATE experience_occurrences AS occurrence
            SET observation_json = experience.details_json
            FROM experiences AS experience
            WHERE experience.id = occurrence.experience_id
              AND occurrence.observation_json IS NULL
            """
        )
    )
    op.alter_column(
        "experience_occurrences",
        "observation_json",
        existing_type=sa.JSON(),
        nullable=False,
    )


def downgrade() -> None:
    op.drop_column("experience_occurrences", "observation_hash")
    op.drop_column("experience_occurrences", "observation_json")
