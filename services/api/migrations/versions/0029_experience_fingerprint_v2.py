"""Add explicit fingerprint versions and the isolated v2 identity namespace.

Revision ID: 0029_experience_fingerprint_v2
Revises: 0028_occurrence_guard
"""
import sqlalchemy as sa
from alembic import op

revision = "0029_experience_fingerprint_v2"
down_revision = "0028_occurrence_guard"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "experiences",
        sa.Column(
            "fingerprint_version",
            sa.Integer(),
            server_default="1",
            nullable=False,
        ),
    )
    op.add_column(
        "experience_occurrences",
        sa.Column(
            "fingerprint_version",
            sa.Integer(),
            server_default="1",
            nullable=False,
        ),
    )
    op.create_check_constraint(
        "ck_experiences_fingerprint_version",
        "experiences",
        "fingerprint_version IN (1, 2)",
    )
    op.create_check_constraint(
        "ck_experience_occurrences_fingerprint_version",
        "experience_occurrences",
        "fingerprint_version IN (1, 2)",
    )

    # Historical rows remain in the v1 namespace. They are intentionally
    # excluded from canonical cross-Run uniqueness to avoid guessing whether
    # independently-created legacy rows should be merged.
    op.create_index(
        "uq_experiences_canonical_identity_v2",
        "experiences",
        [
            "organization_id",
            "owner_issuer",
            "owner_subject_id",
            "owner_actor_type",
            "source_agent_id",
            "experience_type",
            "fingerprint_version",
            "fingerprint",
        ],
        unique=True,
        postgresql_where=sa.text("fingerprint_version = 2"),
    )

    # A job may produce a given versioned fingerprint only once. This is the
    # database idempotency boundary for occurrence replay, across both versions.
    op.drop_index(
        "ix_experience_occurrences_job_fingerprint",
        table_name="experience_occurrences",
    )
    op.create_index(
        "uq_experience_occurrences_job_fingerprint",
        "experience_occurrences",
        ["extraction_job_id", "fingerprint_version", "fingerprint"],
        unique=True,
    )


def downgrade() -> None:
    op.drop_index(
        "uq_experience_occurrences_job_fingerprint",
        table_name="experience_occurrences",
    )
    op.create_index(
        "ix_experience_occurrences_job_fingerprint",
        "experience_occurrences",
        ["extraction_job_id", "fingerprint"],
    )
    op.drop_index(
        "uq_experiences_canonical_identity_v2",
        table_name="experiences",
    )
    op.drop_constraint(
        "ck_experience_occurrences_fingerprint_version",
        "experience_occurrences",
        type_="check",
    )
    op.drop_constraint(
        "ck_experiences_fingerprint_version",
        "experiences",
        type_="check",
    )
    op.drop_column("experience_occurrences", "fingerprint_version")
    op.drop_column("experiences", "fingerprint_version")
