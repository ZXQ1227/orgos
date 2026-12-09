"""Allow single-founder human principals to complete final evaluation reviews.

Revision ID: 0053_relax_single_founder_evaluation_review_check
Revises: 0052_autopilot_goal_and_auto_qa
Create Date: 2026-12-09
"""

from alembic import op

revision = "0053_relax_single_founder_evaluation_review_check"
down_revision = "0052_autopilot_goal_and_auto_qa"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_constraint(
        "ck_candidate_evaluation_reviews_distinct_humans",
        "skill_candidate_evaluation_reviews",
        type_="check",
    )
    op.create_check_constraint(
        "ck_candidate_evaluation_reviews_identities",
        "skill_candidate_evaluation_reviews",
        "length(trim(reviewer_issuer)) > 0 AND length(trim(reviewer_subject_id)) > 0 "
        "AND length(trim(owner_issuer)) > 0 AND length(trim(owner_subject_id)) > 0",
    )


def downgrade() -> None:
    op.drop_constraint(
        "ck_candidate_evaluation_reviews_identities",
        "skill_candidate_evaluation_reviews",
        type_="check",
    )
    op.create_check_constraint(
        "ck_candidate_evaluation_reviews_distinct_humans",
        "skill_candidate_evaluation_reviews",
        "length(trim(reviewer_issuer)) > 0 AND length(trim(reviewer_subject_id)) > 0 "
        "AND length(trim(owner_issuer)) > 0 AND length(trim(owner_subject_id)) > 0 "
        "AND (reviewer_issuer <> owner_issuer OR reviewer_subject_id <> owner_subject_id)",
    )
