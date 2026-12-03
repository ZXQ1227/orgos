"""Version the Experience occurrence observation schema.

Revision ID: 0027_occurrence_observation_version
Revises: 0026_occurrence_observations
"""
import sqlalchemy as sa
from alembic import op

revision = "0027_occurrence_observation_version"
down_revision = "0026_occurrence_observations"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "experience_occurrences",
        sa.Column(
            "observation_schema_version",
            sa.Integer(),
            server_default="0",
            nullable=False,
        ),
    )
    # Version 0 identifies historical payloads copied verbatim from Experience.details_json.
    # New runtime writes explicitly use schema version 1 and a version-bound hash.


def downgrade() -> None:
    op.drop_column("experience_occurrences", "observation_schema_version")
