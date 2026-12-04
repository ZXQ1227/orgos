"""Enforce exact Skill Candidate revision references.

Revision ID: 0032_skill_candidate_revision_integrity
Revises: 0031_skill_candidate_governance
"""

import sqlalchemy as sa
from alembic import op

revision = "0032_skill_candidate_revision_integrity"
down_revision = "0031_skill_candidate_governance"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # A Decision's revision ID and revision number must identify the same row.
    op.create_unique_constraint(
        "uq_skill_candidate_revisions_id_owner_number",
        "skill_candidate_revisions",
        ["id", "organization_id", "candidate_id", "revision"],
    )
    op.drop_constraint(
        "fk_skill_candidate_decisions_revision_owner",
        "skill_candidate_decisions",
        type_="foreignkey",
    )
    op.create_foreign_key(
        "fk_skill_candidate_decisions_revision_owner",
        "skill_candidate_decisions",
        "skill_candidate_revisions",
        ["revision_id", "organization_id", "candidate_id", "expected_revision"],
        ["id", "organization_id", "candidate_id", "revision"],
        ondelete="CASCADE",
    )

    # Candidate.current_revision must resolve to a revision of that Candidate.
    # Deferred checking allows Candidate + initial Revision in one transaction.
    op.create_foreign_key(
        "fk_skill_candidates_current_revision",
        "skill_candidates",
        "skill_candidate_revisions",
        ["id", "organization_id", "current_revision"],
        ["candidate_id", "organization_id", "revision"],
        deferrable=True,
        initially="DEFERRED",
    )


def downgrade() -> None:
    op.drop_constraint(
        "fk_skill_candidates_current_revision",
        "skill_candidates",
        type_="foreignkey",
    )
    op.drop_constraint(
        "fk_skill_candidate_decisions_revision_owner",
        "skill_candidate_decisions",
        type_="foreignkey",
    )
    op.create_foreign_key(
        "fk_skill_candidate_decisions_revision_owner",
        "skill_candidate_decisions",
        "skill_candidate_revisions",
        ["revision_id", "organization_id", "candidate_id"],
        ["id", "organization_id", "candidate_id"],
        ondelete="CASCADE",
    )
    op.drop_constraint(
        "uq_skill_candidate_revisions_id_owner_number",
        "skill_candidate_revisions",
        type_="unique",
    )
